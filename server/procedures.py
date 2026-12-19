"""What to do for each kind of discrepancy: titles and steps, shown on the result page and used by the chat.

The steps below are short GENERIC ones, because this code is public. The company's own procedure (SOP) is
internal: an admin imports it as a JSON file, or edits it, on the Procedures page. It is stored in the
database only (table `procedures`) and then replaces the generic steps.

JSON file: {"reference": "SOP name", "procedures": {"damaged": {"title": "...", "example": "...", "steps": ["..."]}}}
"""
import json

from flask import Blueprint, jsonify, request

from .auth import admin_required, login_required
from .db import get_db

procedures = Blueprint("procedures", __name__)

# key: (title, example, steps). The keys are the `types` the check engine puts on a result.
DEFAULTS = {
    "damaged": ("Damaged items", "Crushed box, broken product, leaking or wet package", [
        "Record the damage, the affected items and the quantity; take photos.",
        "If a package is leaking or wet, stop and follow the safety procedure before touching it.",
        "Keep damaged items apart from good stock, in the holding area.",
        "Notify Purchasing and wait for instructions."]),
    "over_shipment": ("Over-shipment", "100 ordered, 120 received", [
        "Count again and compare with the packing slip and the PO.",
        "Separate the extra quantity and put it in quarantine.",
        "Write the difference on the packing slip.",
        "Notify Purchasing and wait for a decision."]),
    "short_shipment": ("Short-shipment", "100 ordered, 80 received", [
        "Count again to confirm the shortage.",
        "Write the quantity received on the packing slip.",
        "Notify Purchasing about the missing quantity.",
        "Process the quantity received, unless Purchasing says otherwise."]),
    "wrong_item": ("Wrong item / miss-shipment", "Another product was sent", [
        "Compare the description and manufacturer part # with the PO.",
        "Separate the wrong item and put it in quarantine.",
        "Write the problem on the packing slip.",
        "Notify Purchasing and wait for a decision before returning or releasing it."]),
    "part_mismatch": ("Manufacturer part number mismatch", "The certificate shows only a part of the number", [
        "Compare the complete part # on the label, the specification and the certificate.",
        "Hold the material apart from good stock.",
        "Record the mismatch.",
        "Ask Purchasing for clarification or a corrected document."]),
    "certificate": ("Missing or incorrect certificate", "No certificate, no signature, or required information missing", [
        "Check on the specification what the certificate must show.",
        "Request the certificate, or a corrected one, from the vendor.",
        "Hold the item until it arrives.",
        "Upload the certificate here: the app checks it again."]),
    "lot": ("Lot number discrepancy", "The certificate is for another lot", [
        "Read the lot # on the product again and compare it with the packing slip and certificate.",
        "Hold the material apart from good stock.",
        "Ask Purchasing for the correct document.",
        "Continue only after it is resolved."]),
    "expiration": ("Expiration date discrepancy", "The label and the certificate show different dates", [
        "Compare the date on the label with the certificate and the specification.",
        "Month/year only: use the day on the certificate, or else the last day of the month.",
        "Hold the material and record the difference.",
        "Ask Purchasing for clarification."]),
    "spec_failure": ("Specification failure / non-conforming material", "A result outside the limit, wrong dimension or appearance", [
        "Note exactly which requirement failed and the result.",
        "Put the material in quarantine.",
        "Open a non-conformance in the QA system and enter its number here when required.",
        "Wait for the approved decision."]),
    "labeling_packaging": ("Labeling or packaging discrepancy", "Information missing on the label, or wrong packaging", [
        "Compare the label and packaging with the specification and note what failed.",
        "Separate the material and put it in quarantine.",
        "Complete the non-conformance documents.",
        "Notify Purchasing, and Quality when needed."]),
    "temperature": ("Temperature / storage condition issue", "A refrigerated item arrived warm", [
        "Put refrigerated or frozen items in cold holding right away.",
        "Record what you saw (warm, melted ice, no cold pack).",
        "Notify Purchasing and Quality.",
        "Hold the material until its suitability is confirmed."]),
    "documents": ("Missing receiving documentation", "No packing slip in the shipment", [
        "Look for the document in the shipment, the PO and the electronic records.",
        "Ask Purchasing for it.",
        "Keep the material in holding if it can't be verified.",
        "Finish the inspection when the document arrives."]),
    "general": ("Rules for every discrepancy", "", [
        "Keep questionable material apart from accepted stock.",
        "Don't decide on your own that a discrepancy is acceptable.",
        "Record the problem and keep the documents.",
        "Follow up until it is resolved."]),
}
# How a discrepancy can end (recorded on the inspection)
DISPOSITIONS = {
    "accept": "Accept",
    "accept_changes": "Accept with changes",
    "return": "Return to vendor",
    "pending": "Pending investigation",
}
FINAL_DISPOSITIONS = ("accept", "accept_changes", "return")


def all_procedures():
    """{key: {title, example, steps, reference}} - the company's own text where there is one."""
    out = {k: {"title": t, "example": e, "steps": s, "reference": None, "custom": False}
           for k, (t, e, s) in DEFAULTS.items()}
    for r in get_db().execute("SELECT * FROM procedures"):
        if r["key"] in out:
            out[r["key"]] = {"title": r["title"], "example": r["example"] or "", "steps": json.loads(r["steps"]),
                             "reference": r["reference"], "custom": True}
    return out


def clean(data, reference=None):
    if not isinstance(data, dict):
        raise ValueError("Each procedure needs a title and steps")
    title = str(data.get("title") or "").strip()
    steps = data.get("steps")
    steps = [str(s).strip() for s in steps if str(s).strip()] if isinstance(steps, list) else []
    if not title or not steps:
        raise ValueError("Each procedure needs a title and at least one step")
    ref = str(data.get("reference") or reference or "").strip() or None
    return title, str(data.get("example") or "").strip(), json.dumps(steps), ref


def save(key, values):
    get_db().execute("INSERT OR REPLACE INTO procedures (key, title, example, steps, reference) VALUES (?, ?, ?, ?, ?)",
                     (key, *values))


@procedures.get("")
@login_required
def list_procedures():
    return jsonify([{"key": k, **v} for k, v in all_procedures().items()])


@procedures.put("/<key>")
@admin_required
def update(key):
    if key not in DEFAULTS:
        return jsonify(error="Unknown procedure"), 404
    try:
        save(key, clean(request.get_json(silent=True)))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    get_db().commit()
    return jsonify(ok=True)


@procedures.delete("/<key>")
@admin_required
def reset(key):
    get_db().execute("DELETE FROM procedures WHERE key = ?", (key,))
    get_db().commit()
    return jsonify(ok=True)


@procedures.post("/import")
@admin_required
def import_file():
    """All or nothing: one bad entry and nothing is changed."""
    data = request.get_json(silent=True)
    items = data.get("procedures") if isinstance(data, dict) else None
    if not isinstance(items, dict) or not items:
        return jsonify(error='The file must look like {"reference": "...", "procedures": {...}}'), 400
    unknown = [k for k in items if k not in DEFAULTS]
    if unknown:
        return jsonify(error=f"Unknown names: {', '.join(unknown)}. Use: {', '.join(DEFAULTS)}"), 400
    try:
        cleaned = {k: clean(v, data.get("reference")) for k, v in items.items()}
    except ValueError as e:
        return jsonify(error=str(e)), 400
    for k, values in cleaned.items():
        save(k, values)
    get_db().commit()
    return jsonify(imported=len(cleaned))
