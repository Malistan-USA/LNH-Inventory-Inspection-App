"""OPTIONAL: Claude reads the documents instead of the local OCR (more accurate on checkboxes,
handwriting, crooked scans and photos).

It is OFF unless both are set (see DEPLOY.md):
    DOC_READER=claude
    ANTHROPIC_API_KEY=...        (or a profile from `ant auth login`)

When it is on, each document is SENT TO ANTHROPIC over the internet. Spec sheets are marked
"CONFIDENTIAL PROPERTY OF LNH", so turn it on only after IT / QA approve it.

Claude is asked to fill a JSON schema with exactly the same fields the local parsers in
extract.py produce, so the rest of the app works the same with either engine.
"""
import base64
import io
import json
import os

from PIL import Image, ImageOps

MODEL = os.environ.get("DOC_READER_MODEL", "claude-opus-5-5")


def enabled():
    return os.environ.get("DOC_READER", "local").strip().lower() == "claude"


# ------------------------------------------------------------------ schemas (same fields as extract.py)

def S(kind="string"):
    """A field that may be empty (null)."""
    return {"anyOf": [{"type": kind}, {"type": "null"}]}


def obj(props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


B = {"type": "boolean"}

SPEC_SCHEMA = obj({
    "item_number": S(), "revision": S(), "total_pages": S(), "user_department": S(), "item_description": S(),
    "uom": S(), "confidential": B, "composition": S(), "composition_note": S(),
    "handling_none": B,
    **{f"{w}_{k}": S() for w in ("storage", "shipping") for k in ("temperature", "humidity", "light", "duration", "misc")},
    "item_types": {"type": "array", "items": {"type": "string", "enum": [
        "product_box", "product_label_stock", "product_pouch", "product_trays", "chemical", "equipment", "other"]}},
    "item_type_other": S(),
    "cert_required": S("boolean"), "cert_must_include": S(), "cert_additional_info": S(),
    "label_expiration": B, "label_sterile": B, "label_mfr_lot": B, "label_other": B, "label_other_text": S(),
    "label_na": B, "label_mfr_part": B, "label_manufacture_date": B, "label_desc_general": B,
    "att_drawings": B, "att_artwork": B, "att_picture": B, "att_other": B, "att_other_text": S(),
    "att_total_pages": S(), "att_none": B,
    "graphics_req": {"anyOf": [{"type": "string", "enum": ["drawing", "approved_master", "na"]}, {"type": "null"}]},
    "dimensional_req": {"anyOf": [{"type": "string", "enum": ["per_drawing", "per_master", "na"]}, {"type": "null"}]},
    "aql": S("number"), "special_packaging": S(), "special_packaging_na": B,
    **{f"party{n}_{k}": (B if k == "required" else S()) for n in (1, 2, 3) for k in ("required", "name", "instructions")},
    "parties_na": B,
    "approved_parts": {"type": "array", "items": obj({
        "manufacturer": S(), "package_size": S(), "mfr_part_number": S(), "revision_level": S()})},
    "revision_log": {"type": "array", "items": obj({
        "revised_by": S(), "effective_date": S(), "cco_number": S(), "rev": S(), "summary": S()})},
    "text": {"type": "string"},
})

LOT = obj({"lot_number": S(), "qty": S("integer"), "expiration_date": S()})
SLIP_SCHEMA = obj({
    "po_number": S(),
    "lines": {"type": "array", "items": obj({
        "part_number": S(), "other_numbers": {"type": "array", "items": {"type": "string"}},
        "description": S(), "qty_ordered": S("integer"), "qty_shipped": S("integer"), "uom": S(),
        "lot_number": S(), "expiration_date": S(), "lots": {"type": "array", "items": LOT}})},
    "text": {"type": "string"},
})

CERT_SCHEMA = obj({
    "part_number": S(), "lot_number": S(), "description": S(), "manufacture_date": S(), "expiration_date": S(),
    "cert_type": {"anyOf": [{"type": "string", "enum": ["CoA", "CoC", "other"]}, {"type": "null"}]},
    "signed": S("boolean"), "signature_line": B,
    "tests": {"type": "array", "items": obj({"parameter": S(), "specification": S(), "result": S()})},
    "text": {"type": "string"},
})

LABEL_SCHEMA = obj({
    "part_number": S(), "lnh_item_number": S(), "lot_number": S(), "description": S(),
    "expiration_date": S(), "manufacture_date": S(), "sterile": B,
    "temperatures": {"type": "array", "items": {"type": "string"}},
    "text": {"type": "string"},
})

COMMON = ("Dates must be YYYY-MM-DD. A month/year expiration date (e.g. 08/30) means the LAST day of that "
          "month; a month/year manufacture date means the FIRST day. Use null for anything that is not "
          "printed or that you cannot read with confidence - never guess. Put every piece of text you can "
          "read, top to bottom, into `text`.")

PROMPTS = {
    "spec": ("This is a LifeNet Health Specification Sheet (form FQS-0024): page 1 the sheet, then usually a "
             "Revision Log page and a Receiving Inspection Log page. Fill every field exactly as printed. "
             "A checkbox field is true only if that box is visibly ticked/checked on the document. "
             "item_number is the three boxes joined with dashes, e.g. 90-0001-01. cert_required is true if "
             "'Certification/Documentation Required' is ticked, false if 'NO Certification/Documentation "
             "Required' is ticked, null if neither. cert_must_include = the '-' lines under 'If Certificate is "
             "required, it must include', one per line. cert_additional_info = the 'Additional Information "
             "Required' box, one item per line. aql = the Index Value number. uom = the UOM on the Receiving "
             "Inspection Log. revision_log = every filled row of the Revision Log. ") + COMMON,
    "slip": ("This is a vendor packing slip (it may be scanned sideways and have handwritten notes - ignore "
             "the handwriting). po_number = the customer/our PO number. One entry in `lines` per item line: "
             "part_number = the vendor/manufacturer product or part number; other_numbers = any other item "
             "numbers on the line (customer item #, LNH item #); qty_ordered / qty_shipped as printed; "
             "lots = each lot/batch printed for the line with its quantity and expiry date; lot_number and "
             "expiration_date = the first lot's. ") + COMMON,
    "cert": ("This is a supplier certificate (Certificate of Analysis or of Compliance/Conformance). "
             "part_number = catalog/part/product number; lot_number = lot or batch number. signed = true if a "
             "handwritten or electronic signature (or initials) with a date is present, false if the signature "
             "lines are empty, null if there is no signature area. signature_line = the document has a "
             "signature/reviewed-by/approved-by area. tests = each row of the test results table. ") + COMMON,
    "label": ("This is a photo of a received item. Read the product label (ignore papers or screens in the "
              "background). part_number = the REF / catalog / manufacturer part number; lnh_item_number = a "
              "LifeNet Health item number like 90-0001-01 if printed; lot_number = LOT; description = the "
              "product name as printed; expiration_date = the expiry (hourglass symbol); manufacture_date = "
              "the date of manufacture (factory symbol); sterile = the label says STERILE; temperatures = "
              "storage temperature limits printed (e.g. ['15°C', '40°C']). ") + COMMON,
}
SCHEMAS = {"spec": SPEC_SCHEMA, "slip": SLIP_SCHEMA, "cert": CERT_SCHEMA, "label": LABEL_SCHEMA}


# ------------------------------------------------------------------ the request

def _content_block(path):
    data = open(path, "rb").read()
    if data[:5] == b"%PDF-":
        return {"type": "document",
                "source": {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(data).decode()}}
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((2000, 2000))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return {"type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}


def extract(path, kind):
    """Ask Claude to read the file. Returns a dict shaped like the kind's schema. Raises on any failure."""
    return ask([_content_block(path), {"type": "text", "text": PROMPTS[kind]}], SCHEMAS[kind])


def ask(content, schema):
    """Send files + a question; Claude must answer with JSON that fits the schema."""
    import anthropic                       # imported here so the app runs without it when the feature is off

    client = anthropic.Anthropic(timeout=180, max_retries=2)
    # server-side fallback: if the model declines, the API retries on another model in the same call
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium",
                       "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": content}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("the request was declined")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("the answer was cut off")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if not text:
        raise RuntimeError("no answer")
    return json.loads(text)
