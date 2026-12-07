"""Turns a document into form fields: specification sheet, packing slip, certificate, item photo.

    read(path, kind)  ->  dict of fields + "text" (everything readable) + "engine" + "warnings"

Two engines give the SAME result shape, so the rest of the app doesn't care which one ran:
  - local  (default)  OCR on this computer (ocr.py) + the parse_* rules below. Offline, free.
  - claude (optional) Claude reads the document (vision.py). Turned on with DOC_READER=claude.
                      If Claude fails (no internet, no key), the local engine is used instead.

The parse_* rules look for labels printed on the document ("Lot #:", "Customer PO:", the column
under "Shipped" ...). They read whatever they can; anything they can't find is left empty (None),
and the inspector fills it in.
"""
import hashlib
import json
import re
from datetime import date

from . import ocr, vision
from .pdftext import norm

KINDS = ("spec", "slip", "cert", "label")


# ------------------------------------------------------------------ the entry point

def read(path, kind, known_parts=(), cache=None):
    """Read a file. known_parts = part numbers from the spec library (helps find them on slips/labels).
    cache = object with get(key)/put(key, value) (the database cache in reading.py), or None."""
    if kind not in KINDS:
        raise ValueError(f"Unknown document kind {kind}")
    data = open(path, "rb").read()
    digest = hashlib.sha256(data).hexdigest()
    warnings = []

    if vision.enabled():
        key = f"claude:{kind}:{digest}"
        result = cache and cache.get(key)
        if result is None:
            try:
                result = vision.extract(path, kind)
                if cache:
                    cache.put(key, result)
            except Exception as e:                       # no internet, no key, refused ... -> read locally
                warnings.append(f"Claude could not read the document ({e}); the local reader was used.")
        if result is not None:
            result = dict(result, engine="claude", warnings=warnings)
            return _finish(result, kind, known_parts)

    key = f"ocr:{digest}"
    doc = cache and cache.get(key)
    if doc is None:
        doc = ocr.read_file(path, checkboxes=kind == "spec")
        if cache and not doc.get("no_ocr"):            # read again once OCR is installed
            cache.put(key, doc)
    parser = {"spec": parse_spec, "slip": parse_slip, "cert": parse_cert, "label": parse_label}[kind]
    result = parser(doc, known_parts) if kind in ("slip", "label", "cert") else parser(doc)
    result["text"] = ocr.document_text(doc)
    result["ocr"] = doc["ocr"]
    result["engine"] = "local"
    if doc.get("no_ocr"):
        warnings.append("This is a scan, and scan reading (OCR) is not installed on this server - "
                        "type the details by hand. See README: Reading documents."
                        + (f" (Reason: {ocr.missing_reason})" if ocr.missing_reason else ""))
    elif doc["ocr"] and len(result["text"].strip()) < 20:
        warnings.append("No text could be read - is the scan blank or very blurry?")
    result["warnings"] = warnings
    return _finish(result, kind, known_parts)


def _finish(result, kind, known_parts):
    """Things both engines need: a known part # found in the text wins over a guessed one."""
    result.setdefault("text", "")
    if kind in ("label", "cert"):
        known = find_known_part(result["text"], known_parts)
        if known and not _same(known, result.get("part_number")):
            result["part_number_read"] = result.get("part_number")
            result["part_number"] = known
    return result


# ------------------------------------------------------------------ small helpers

MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
# Tried in this order; an earlier (longer) pattern wins where two overlap.
DATE_PATTERNS = [
    ("ymd", r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"),                          # 2027-03-20
    ("dmy", r"\b(\d{1,2})[-\s.…]+([A-Z0]{3})[A-Z]*[-\s.,]+(\d{4}|\d{2})\b"),  # 20-MAR-2027, 31-0CT-2027
    ("mdy", r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b"),                     # 12/01/2026 (US order)
    ("my", r"\b(\d{1,2})[/-](\d{4})\b"),                                    # 08/2030
    ("my", r"\b(\d{1,2})/(\d{2})\b"),                                       # 08/30 (labels: month/year)
]


def _to_date(kind, m, end_of_month):
    if kind == "ymd":
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    elif kind == "dmy":
        d, mo, y = int(m[1]), MONTHS.get(m[2].replace("0", "O")[:3]), int(m[3])
    elif kind == "mdy":
        mo, d, y = int(m[1]), int(m[2]), int(m[3])
    else:
        mo, y, d = int(m[1]), int(m[2]), 0
    if not mo:
        return None
    if y < 100:
        y += 2000
    if d == 0:
        d = _last_day(y, mo) if end_of_month else 1
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def all_dates(text, end_of_month=False):
    """Every date in the text, left to right: [(as printed, 'YYYY-MM-DD')].
    Month/year dates become the 1st of the month, or the last day when end_of_month=True
    (an expiration of 08/30 means 'good until the end of August 2030')."""
    t, taken, found = (text or "").upper(), [], []
    for kind, pat in DATE_PATTERNS:
        rx, pos = re.compile(pat), 0
        while (m := rx.search(t, pos)):
            d = None if any(a < m.end() and m.start() < b for a, b in taken) else _to_date(kind, m, end_of_month)
            if d:
                taken.append((m.start(), m.end()))
                found.append((m.start(), m.group(), d))
                pos = m.end()
            else:
                pos = m.start() + 1          # not a real date ("00 HBSS 30"): try again one character later
    return [(raw, d) for _, raw, d in sorted(found)]


def parse_date(text, end_of_month=False):
    """First date in the text as 'YYYY-MM-DD', or None."""
    found = all_dates(text, end_of_month)
    return found[0][1] if found else None


def _last_day(y, m):
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - date.resolution).day


def tidy(text):
    """OCR often drops spaces: 'Chemical,SampleBuffer' -> 'Chemical, Sample Buffer'."""
    if not text:
        return text
    t = re.sub(r",(?=\S)", ", ", text)
    t = re.sub(r"(?<=[a-z]{2})(?=[A-Z][a-z]{2})", " ", t)
    t = t.replace("Life Net", "LifeNet")
    return re.sub(r"\s{2,}", " ", t).strip()


def _same(a, b):
    return bool(a) and bool(b) and fuzzy(a) == fuzzy(b)


CONFUSABLE = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})


def fuzzy(value):
    """Like norm(), but letters OCR mixes up with digits count as the same (O/0, I/1, S/5, B/8 ...)."""
    return norm(value).translate(CONFUSABLE)


def ocr_contains(text, needle):
    """Is the number in OCR text? Short numbers (under 6 characters) must be a whole word,
    otherwise "L1" would be "found" inside a date like 2026-11-01."""
    n = fuzzy(needle)
    if not n:
        return False
    if len(n) < 6:
        return any(fuzzy(w) == n for w in re.split(r"[\s:;,#()]+", text or ""))
    return n in fuzzy(text)


def find_known_part(text, known_parts):
    """The longest library part number that appears in the text (fuzzy, so OCR mix-ups still match)."""
    t = fuzzy(text)
    hits = [p for p in known_parts if p and len(norm(p)) >= 4 and fuzzy(p) in t]
    return max(hits, key=lambda p: len(norm(p))) if hits else None


PART_RE = re.compile(r"^[A-Z0-9]{1,8}(?:-[A-Z0-9]{1,8}){1,3}$")
LNH_ITEM_RE = re.compile(r"\b\d{2}-\d{4}(?:-\d{2})?\b")


def looks_like_part(token):
    """Part-number shape: groups joined by dashes with a digit in them, e.g. 91-234-AB, 90-0001-01.
    Not: line numbers (3-1), dates (20-MAR-2027), phone numbers (1-800-492-1110)."""
    t = token.upper().strip(".,;:()")
    if len(t) < 6 or not PART_RE.match(t) or not any(c.isdigit() for c in t):
        return False
    digits = t.replace("-", "")
    if re.fullmatch(r"\d{1,2}-\d{1,2}", t) or parse_date(t) or (digits.isdigit() and len(digits) >= 10):
        return False
    return True


def tokens(row):
    """Words of a row, each with an estimated x position (a cell's width is shared out by characters)."""
    out = []
    for text, _, x0, y0, x1, y1 in row:
        n = max(len(text), 1)
        pos = 0
        for m in re.finditer(r"\S+", text):
            a = x0 + (x1 - x0) * m.start() / n
            b = x0 + (x1 - x0) * m.end() / n
            out.append({"t": m.group(), "x": (a + b) / 2, "x0": a, "x1": b, "y": (y0 + y1) / 2, "cell": text})
            pos = m.end()
    return out


def row_text(row):
    return "  ".join(l[0] for l in row)


# ------------------------------------------------------------------ SPECIFICATION SHEET (form FQS-0024)

SPEC_TEXT = ["item_number", "revision", "total_pages", "user_department", "item_description", "uom",
             "composition", "composition_note", "item_type_other",
             "storage_temperature", "storage_humidity", "storage_light", "storage_duration", "storage_misc",
             "shipping_temperature", "shipping_humidity", "shipping_light", "shipping_duration", "shipping_misc",
             "cert_must_include", "cert_additional_info", "label_other_text", "att_other_text", "att_total_pages",
             "graphics_req", "dimensional_req", "special_packaging",
             "party1_name", "party1_instructions", "party2_name", "party2_instructions",
             "party3_name", "party3_instructions"]
SPEC_BOOL = ["confidential", "handling_none",
             "label_expiration", "label_sterile", "label_mfr_lot", "label_other", "label_na",
             "label_mfr_part", "label_manufacture_date", "label_desc_general",
             "att_drawings", "att_artwork", "att_picture", "att_other", "att_none",
             "special_packaging_na", "party1_required", "party2_required", "party3_required", "parties_na"]
ITEM_TYPES = ["product_box", "product_label_stock", "product_pouch", "product_trays", "chemical", "equipment", "other"]
HANDLING = ["temperature", "humidity", "light", "duration", "misc"]


def empty_spec():
    s = {k: None for k in SPEC_TEXT}
    s.update({k: False for k in SPEC_BOOL})
    s.update(item_types=[], cert_required=None, aql=None, approved_parts=[], revision_log=[])
    return s


class Page:
    """Helpers to find things on one OCR'd page."""
    def __init__(self, page):
        self.p = page
        self.rows = ocr.rows(page)
        self.lines = page["lines"]
        self.boxes = page.get("checkboxes", [])

    def find(self, pattern, after_y=-1, before_y=1e9, min_x=-1, max_x=1e9):
        """First line (top to bottom) whose text matches the pattern (spaces ignored, case ignored)."""
        rx = re.compile(pattern, re.I)
        for line in sorted(self.lines, key=lambda l: (l[3], l[2])):
            if after_y < line[3] < before_y and min_x <= line[2] < max_x and rx.search(line[0].replace(" ", "")):
                return line
        return None

    def box(self, pattern, y0=-1, y1=1e9, x0=-1, x1=1e9):
        rx = re.compile(pattern, re.I)
        for b in self.boxes:
            if y0 < b["y"] < y1 and x0 <= b["x"] < x1 and rx.search(b["label"].replace(" ", "")):
                return b
        return None

    def ticked(self, pattern, y0=-1, y1=1e9, x0=-1, x1=1e9):
        b = self.box(pattern, y0, y1, x0, x1)
        return bool(b and b["checked"])

    def lines_in(self, y0, y1, x0=-1, x1=1e9):
        return sorted([l for l in self.lines if y0 < (l[3] + l[5]) / 2 < y1 and x0 <= l[2] < x1],
                      key=lambda l: (l[3], l[2]))

    def row_of(self, line):
        for r in self.rows:
            if line in r:
                return r
        return [line]

    def text(self):
        return ocr.page_text(self.p)


def _y(line, default):
    return line[3] if line else default


def _find_page(doc, pattern, default, skip=()):
    """Index of the page whose title matches (searched in its first rows), else `default` if it exists."""
    for i, p in enumerate(doc["pages"]):
        top = "".join(row_text(r) for r in ocr.rows(p)[:4]).replace(" ", "")
        if i not in skip and re.search(pattern, top, re.I):
            return i
    return default if default < len(doc["pages"]) and default not in skip else None


def parse_spec(doc):
    s = empty_spec()
    i1 = _find_page(doc, r"SPECIFICATIONSHEET", 0)
    if i1 is None:
        return s
    pg = Page(doc["pages"][i1])
    H = pg.height = pg.p["height"]

    # --- header: item number, revision, department, description, pages
    for r in pg.rows:
        t = row_text(r)
        compact = re.sub(r"\s+", "", t)
        m = re.search(r"ItemNo\.?:?(\d{2})-?(\d{4})-?(\d{2})?", compact, re.I)
        if m and not s["item_number"]:
            s["item_number"] = "-".join(x for x in m.groups() if x)
        m = re.search(r"Rev\.?\s*No\.?\s*:?\s*([0-9A-Z]{1,4})\b", t, re.I)
        if m and not s["revision"]:
            s["revision"] = m[1]
        m = re.search(r"User\s*Department\s*:?\s*(.+)$", t, re.I)
        if m:
            s["user_department"] = tidy(m[1].strip())
        m = re.search(r"Item\s*Description\s*:?\s*(.+)$", t, re.I)
        if m and not s["item_description"]:
            s["item_description"] = tidy(m[1].strip())
        m = re.search(r"InspectionLog:?(\d+)", compact, re.I)
        if m:
            s["total_pages"] = m[1]

    # --- section headings (their y positions split the page into areas)
    h_comp = pg.find(r"Composition:")
    h_hand = pg.find(r"MaterialHandling")
    h_type = pg.find(r"TypeofItem")
    h_cert = pg.find(r"MaterialCertification")
    h_label = pg.find(r"MaterialLabel")
    h_attach = pg.find(r"ListAttachments")
    h_graph = pg.find(r"GraphicsRequirements")
    h_dim = pg.find(r"DimensionalRequirements")
    h_index = pg.find(r"IndexValue")
    h_special = pg.find(r"SpecialPackaging")
    h_tech = pg.find(r"Technical/?Special")
    h_appr = pg.find(r"ApprovedManufacturer")
    y_comp, y_hand, y_cert = _y(h_comp, 0), _y(h_hand, H * .13), _y(h_cert, H * .24)
    y_label, y_graph = _y(h_label, H * .37), _y(h_graph, H * .51)
    y_special, y_tech, y_appr = _y(h_special, H * .56), _y(h_tech, H * .63), _y(h_appr, H * .73)
    x_type = h_type[2] - 30 if h_type else pg.p["width"] * .55
    x_attach = h_attach[2] - 40 if h_attach else pg.p["width"] * .72

    # --- composition + note + confidential
    s["confidential"] = pg.ticked(r"CONFIDENTIAL", y1=y_hand)
    note = pg.find(r"^Note:?", after_y=y_comp - 5, before_y=y_hand)
    x_note = note[2] if note else 1e9
    comp = [l[0] for l in pg.lines_in(y_comp + 15, y_hand, x1=x_note - 5)]
    s["composition"] = tidy(" ".join(comp)) or None
    if note:
        s["composition_note"] = tidy(" ".join(l[0] for l in pg.lines_in(y_comp + 15, y_hand, x0=note[4] + 5)
                                              if not re.match(r"Note", l[0]))) or None

    # --- material handling table: rows Temperature..Miscellaneous, columns Storage / Shipping
    st, sh = pg.find(r"Storage", y_hand, y_cert, max_x=x_type), pg.find(r"Shipping", y_hand, y_cert, max_x=x_type)
    if st and sh:
        cx = {"storage": (st[2] + st[4]) / 2, "shipping": (sh[2] + sh[4]) / 2}
        for key, pat in zip(HANDLING, [r"^Temperature", r"^Humidity", r"^Light", r"^Duration", r"^Misc"]):
            label = pg.find(pat, y_hand, y_cert, max_x=st[2])
            if not label:
                continue
            for cell in pg.row_of(label):
                if cell is label or cell[2] < label[4] or cell[2] >= x_type:
                    continue
                col = min(cx, key=lambda c: abs((cell[2] + cell[4]) / 2 - cx[c]))
                field = f"{col}_{key}"
                s[field] = tidy(f"{s[field]} {cell[0]}" if s[field] else cell[0])
    s["handling_none"] = pg.ticked(r"NOMaterialHandling", y_hand, y_cert)

    # --- type of item
    type_area = dict(y0=y_hand - 5, y1=y_cert, x0=x_type - 10)
    for key, pat in zip(ITEM_TYPES, [r"ProductBox", r"LabelStock", r"Pouch", r"Tray", r"Chemical",
                                     r"Equipment", r"Other"]):
        if pg.ticked(pat, **type_area):
            s["item_types"].append(key)
    other = pg.box(r"Other", **type_area)
    if other:
        s["item_type_other"] = tidy(" ".join(
            l[0] for l in pg.lines_in(other["y"] + other["size"] + 2, y_cert, x0=other["x"] - 5)
            if not pg.box(re.escape(l[0].replace(" ", "")[:12]), **type_area))) or None

    # --- certification
    yes, no = pg.box(r"^Certification", y_cert, y_label), pg.box(r"^NOCertification", y_cert, y_label)
    if yes and yes["checked"]:
        s["cert_required"] = True
    elif no and no["checked"]:
        s["cert_required"] = False
    must = [l[0].lstrip("-•· ").strip() for l in pg.lines_in(y_cert + 20, y_label)
            if re.match(r"^\s*[-•·]", l[0])]
    s["cert_must_include"] = "\n".join(tidy(m) for m in must) or None
    add = pg.find(r"^Additional", y_cert, y_label)
    info = pg.find(r"^Information", y_cert, y_label) or add
    if add:
        x_from = max(add[4], info[4]) + 10
        extra = pg.lines_in(add[3] - 25, y_label, x0=x_from)
        s["cert_additional_info"] = "\n".join(tidy(l[0]) for l in extra if not re.match(r"Required", l[0])) or None

    # --- label & labeling (left part) and attachments (right column)
    lab = dict(y0=y_label, y1=y_graph, x1=x_attach)
    for key, pat in [("label_expiration", r"Expiration"), ("label_sterile", r"Sterile"),
                     ("label_mfr_lot", r"LotNo"), ("label_mfr_part", r"PartNo"),
                     ("label_manufacture_date", r"DateofManufacture"), ("label_desc_general", r"ItemDescription"),
                     ("label_other", r"OtherInformation"), ("label_na", r"^N/?[A1I]")]:
        s[key] = pg.ticked(pat, **lab)
    oth, na = pg.box(r"OtherInformation", **lab), pg.box(r"^N/?[A1I]", **lab)
    if oth:
        s["label_other_text"] = tidy(" ".join(
            l[0] for l in pg.lines_in(oth["y"] + oth["size"], na["y"] if na else y_graph, x1=x_attach)
            if not re.search(r"OtherInformation", l[0].replace(" ", ""), re.I))) or None
    att = dict(y0=y_label - 5, y1=y_special, x0=x_attach)
    for key, pat in [("att_drawings", r"Drawing"), ("att_artwork", r"Art"), ("att_picture", r"Picture"),
                     ("att_other", r"^Other"), ("att_none", r"NOAttach")]:
        s[key] = pg.ticked(pat, **att)
    att_other = pg.box(r"^Other", **att)
    total = pg.find(r"Totalpages", y_label, y_special, min_x=x_attach)
    if att_other:
        s["att_other_text"] = tidy(" ".join(
            l[0] for l in pg.lines_in(att_other["y"] + att_other["size"] + 2, _y(total, y_graph), x0=x_attach)
            if not re.search(r"Other", l[0]))) or None
    if total:
        nums = [l[0] for l in pg.lines_in(total[3] - 10, total[5] + 40, x0=total[4] + 5)
                if re.fullmatch(r"\d{1,3}", l[0].strip())]
        s["att_total_pages"] = nums[0] if nums else None

    # --- graphics, dimensional, AQL (index value)
    x_dim = h_dim[2] - 15 if h_dim else pg.p["width"] * .3
    x_index = h_index[2] - 15 if h_index else pg.p["width"] * .52
    g = dict(y0=y_graph, y1=y_special, x1=x_dim)
    for value, pat in [("drawing", r"^Drawing"), ("approved_master", r"Approved"), ("na", r"^N/?[A1I]")]:
        if pg.ticked(pat, **g):
            s["graphics_req"] = value
            break
    d = dict(y0=y_graph, y1=y_special, x0=x_dim, x1=x_index)
    for value, pat in [("per_drawing", r"Drawing"), ("per_master", r"Approved"), ("na", r"^N/?[A1I]")]:
        if pg.ticked(pat, **d):
            s["dimensional_req"] = value
            break
    for l in pg.lines_in(y_graph + 15, y_special, x0=x_index, x1=x_attach):
        if re.fullmatch(r"\d{1,3}(\.\d{1,2})?", l[0].strip()):
            s["aql"] = float(l[0])
            break

    # --- special packaging
    sp_na = pg.box(r"^N/?[A1I]", y_special, y_tech)
    s["special_packaging_na"] = bool(sp_na and sp_na["checked"])
    s["special_packaging"] = tidy(" ".join(
        l[0] for l in pg.lines_in(y_special + 15, y_tech) if not re.fullmatch(r"N/?[A1I]", l[0].strip()))) or None

    # --- technical / special inspection (1st, 2nd, 3rd party)
    pn, ii = pg.find(r"PartyName", y_tech, y_appr), pg.find(r"InspectionInstructions", y_tech, y_appr)
    split_x = ((pn[4] + ii[2]) / 2) if pn and ii else pg.p["width"] * .45
    for n, pat in [(1, r"^1st"), (2, r"^2nd"), (3, r"^3rd")]:
        b = pg.box(pat, y_tech, y_appr)
        if not b:
            continue
        s[f"party{n}_required"] = b["checked"]
        cells = [l for l in pg.lines_in(b["y"] - 10, b["y"] + 35) if l[2] > b["x"] + 80]
        s[f"party{n}_name"] = tidy(" ".join(l[0] for l in cells if l[2] < split_x)) or None
        s[f"party{n}_instructions"] = tidy(" ".join(l[0] for l in cells if l[2] >= split_x)) or None
    s["parties_na"] = pg.ticked(r"^N/?[A1I]", y_tech, y_appr)

    # --- approved manufacturer table
    hm = pg.find(r"^Manufacturer$", y_appr, 1e9)
    if hm:
        cols = {"manufacturer": hm, "package_size": pg.find(r"PackageSize", y_appr),
                "mfr_part_number": pg.find(r"Manufacturer'?sPart", y_appr),
                "revision_level": pg.find(r"REVISION", y_appr)}
        centers = {k: (v[2] + v[4]) / 2 for k, v in cols.items() if v}
        footer = pg.find(r"FQS-", hm[3]) or [0, 0, 0, pg.p["height"]]
        for r in ocr.rows({"lines": pg.lines_in(hm[5] + 25, footer[3])}):
            row = {}
            for cell in r:
                if re.search(r"if available|change management", cell[0], re.I):
                    continue
                col = min(centers, key=lambda c: abs((cell[2] + cell[4]) / 2 - centers[c]))
                row[col] = (row.get(col, "") + " " + cell[0]).strip()
            if row.get("mfr_part_number") or row.get("manufacturer"):
                s["approved_parts"].append({k: row.get(k) for k in
                                            ("manufacturer", "package_size", "mfr_part_number", "revision_level")})

    # --- page 2: revision log
    i2 = _find_page(doc, r"REVISIONLOG", 1, skip={i1})
    if i2 is not None:
        s["revision_log"] = parse_revision_log(Page(doc["pages"][i2]))
        if not s["item_number"]:
            m = re.search(r"SheetNo\.?:?(\d{2}-?\d{4}-?\d{0,2})", Page(doc["pages"][i2]).text().replace(" ", ""))
            s["item_number"] = m and m[1]

    # --- page 3: receiving inspection log (only the unit of measure is new there)
    i3 = _find_page(doc, r"RECEIVINGINSPECTIONLOG", 2, skip={i1, i2})
    if i3 is not None:
        m = re.search(r"UOM\s*:?\s*([A-Za-z]{1,5})\.?", ocr.page_text(doc["pages"][i3]))
        s["uom"] = m and m[1].upper()
    return s


def parse_revision_log(pg):
    """Rows of: Revised By | Effective Date | CCO No. | Rev. No. | Summary of Changes.
    Columns are recognised by what they contain (a date, a CCO/# number, a short revision number);
    a summary that wraps onto a second line is joined to its row."""
    head = pg.find(r"RevisedBy")
    entries = []
    for r in ocr.rows({"lines": pg.lines_in(_y(head, 0) + 20, 1e9)}):
        cells = sorted(r, key=lambda l: l[2])
        texts = [c[0] for c in cells]
        di = next((i for i, t in enumerate(texts) if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", t.strip())), None)
        if di is None:
            if entries and not re.search(r"FQS-", " ".join(texts)):
                entries[-1]["_extra"] += cells            # wrapped summary line
            continue
        e = {"revised_by": tidy(" ".join(texts[:di])) or None,
             "effective_date": parse_date(texts[di]), "cco_number": None, "rev": None, "_extra": []}
        rest = cells[di + 1:]
        if rest and re.search(r"\d", rest[0][0]) and len(rest[0][0]) <= 14:
            e["cco_number"] = rest.pop(0)[0].strip()
        if rest and re.fullmatch(r"[0-9A-Z]{1,4}", rest[0][0].strip()):
            e["rev"] = rest.pop(0)[0].strip()
        e["_extra"] = rest
        entries.append(e)
    for e in entries:
        e["summary"] = tidy(" ".join(c[0] for c in sorted(e.pop("_extra"), key=lambda c: (c[3], c[2])))) or None
    return entries


# ------------------------------------------------------------------ PACKING SLIP

HEADER_WORDS = re.compile(r"^(DESCRIPTION|QTY|QUANTITY|UOM|U/M|ORDERED|ORD|SHIPPED|SHIP|ITEM|PRODUCT|LOT|"
                          r"BACKORDER|B/O|BATCH|EXPIRY|EXP|PART|CATALOG)\W*$", re.I)
UOMS = {"EA", "BX", "CS", "PK", "CA", "BG", "KT", "PC", "RL", "BT", "DZ", "PR", "ST", "CT", "PKG", "BOX", "EACH"}


def parse_slip(doc, known_parts=()):
    """{po_number, vendor, lines: [{part_number, other_numbers, description, qty_ordered, qty_shipped,
    uom, lots: [{lot_number, qty, expiration_date}]}]} - whatever could be read."""
    text = ocr.document_text(doc)
    out = {"po_number": find_po(text), "lines": []}
    known = {fuzzy(p): p for p in known_parts if p}

    # The ship/run date is printed on every line; the expiry is the OTHER date.
    date_counts = {}
    for _, d in all_dates(text):
        date_counts[d] = date_counts.get(d, 0) + 1
    common = max(date_counts, key=date_counts.get) if len(date_counts) > 1 else None

    for page in doc["pages"]:
        rows = ocr.rows(page)
        header = {}            # column name -> x position of its header word
        current = None
        for r in rows:
            toks = tokens(r)
            words = [t["t"] for t in toks]
            if sum(bool(HEADER_WORDS.match(w)) for w in words) >= 2:
                for t in toks:
                    w = t["t"].upper().rstrip(".:")
                    if w in ("ORDERED", "ORD", "ORDER"):
                        header["ordered"] = t["x"]
                    elif w in ("SHIPPED", "SHIP'D", "SHP") or (w == "SHIP" and "DATE" not in t["cell"].upper()):
                        header["shipped"] = t["x"]
                    elif w in ("BACKORDER", "B/O"):
                        header["backorder"] = t["x"]
                    elif w in ("LOT", "LOT#", "BATCH") and "QTY" not in t["cell"].upper():
                        header["lot"] = t["x"]
                continue

            parts = [t for t in toks if fuzzy(t["t"]) in known or looks_like_part(t["t"])]
            if parts:
                part = parts[0]["t"].strip(".,;:")
                current = {"part_number": known.get(fuzzy(part), part.upper()),
                           "other_numbers": [known.get(fuzzy(p["t"]), p["t"].upper().strip(".,;:")) for p in parts[1:]],
                           "description": None, "qty_ordered": None, "qty_shipped": None, "uom": None,
                           "lots": [], "_rows": []}
                out["lines"].append(current)
                _slip_numbers(current, toks, header, skip_first=not header)
            elif current is None:
                continue
            current["_rows"].append(r)
            lot = _slip_lot(toks, header, parts)
            if lot:
                current["lots"].append({"lot_number": lot, "qty": None, "expiration_date": None})

    for line in out["lines"]:
        rows = line.pop("_rows")
        block_text = "\n".join(row_text(r) for r in rows)
        line["description"] = _slip_description(rows[:3], line, known)
        dates = sorted({d for _, d in all_dates(block_text) if d != common})
        if dates:
            exp = dates[-1]
            for lot in line["lots"]:
                lot["expiration_date"] = exp
            if len(line["lots"]) > 1 and len(dates) >= len(line["lots"]):
                for lot, d in zip(line["lots"], dates):
                    lot["expiration_date"] = d
        line["lot_number"] = line["lots"][0]["lot_number"] if line["lots"] else None
        line["expiration_date"] = line["lots"][0]["expiration_date"] if line["lots"] else (dates[-1] if dates else None)
    return out


BOILERPLATE = re.compile(r"TEMP|STORAGE|^USA$|CERTIFICATE|HAZARD|DOCUMENT|\*\*", re.I)


def _slip_description(rows, line, known):
    """The item's name: the wordiest text on its row or the two rows below (not codes, units, notes)."""
    numbers = {fuzzy(n) for n in [line["part_number"], *line["other_numbers"]] if n}
    cands = []
    for r in rows:
        for c in r:
            text = c[0]
            if BOILERPLATE.search(text) or parse_date(text):
                continue
            if numbers & {fuzzy(w) for w in text.split()}:
                # a whole printed line in one piece: keep only its longest run of words
                runs = re.findall(r"[A-Za-z][A-Za-z ,()&-]*[A-Za-z]", text)
                text = max(runs, key=len) if runs else ""
            if (sum(ch.isalpha() for ch in text) >= 3 and not looks_like_part(text)
                    and fuzzy(text) not in known and text.strip(" .").upper() not in UOMS):
                cands.append(text)
    return tidy(max(cands, key=lambda t: sum(ch.isalpha() for ch in t))) if cands else None


def _slip_numbers(line, toks, header, skip_first):
    """Ordered / shipped quantities from the line's row, using the column headers when there are any."""
    nums = [t for t in toks if re.fullmatch(r"\d{1,6}(\.\d{1,3})?", t["t"].strip(","))]
    if skip_first and toks and nums and nums[0] is toks[0]:
        nums = nums[1:]                                 # first number on the row = line number
    for t in toks:
        if t["t"].upper().strip(".") in UOMS:
            line["uom"] = t["t"].upper().strip(".")
    cols = {k: v for k, v in header.items() if k in ("ordered", "shipped", "backorder")}
    if cols:
        for n in nums:
            col = min(cols, key=lambda c: abs(cols[c] - n["x"]))
            if abs(cols[col] - n["x"]) < 150 and col != "backorder":
                key = f"qty_{col}"
                if line[key] is None:
                    line[key] = int(float(n["t"].strip(",")))
    if line["qty_shipped"] is None and line["qty_ordered"] is None:
        vals = [int(float(n["t"].strip(","))) for n in nums]
        if len(vals) >= 2:
            line["qty_ordered"], line["qty_shipped"] = vals[0], vals[1]
        elif len(vals) == 1:
            line["qty_shipped"] = vals[0]


def _slip_lot(toks, header, parts):
    """A lot number on this row: after the word LOT, or under the Lot column."""
    for i, t in enumerate(toks[:-1]):
        if re.fullmatch(r"(LOT|BATCH)[#:]?", t["t"], re.I):
            nxt = toks[i + 1]["t"].strip(".,:#")
            if re.search(r"\d", nxt):
                return nxt.upper()
    if "lot" not in header:
        return None
    cands = [t for t in toks if 5 <= len(t["t"].strip(".,")) <= 15 and sum(c.isdigit() for c in t["t"]) >= 4
             and "." not in t["t"].strip(".") and not parse_date(t["t"]) and t not in parts
             and abs(t["x"] - header["lot"]) < 160 and not re.fullmatch(r"45\d{8}", t["t"])]
    return cands[0]["t"].strip(".,").upper() if cands else None


def find_po(text):
    """PO number: after 'Customer PO', 'P.O. Number', 'PO #' ...; else an SAP-style 45xxxxxxxx number."""
    m = re.search(r"(?:CUST(?:OMER)?\.?\s*P\.?\s*O\.?|P\.?\s*O\.?\s*(?:NUMBER|NO\.?|#))\s*(?:NUMBER|NO\.?|#)?\s*[:#]?\s*"
                  r"([A-Z0-9][A-Z0-9-]{4,})", text or "", re.I)
    if m and re.search(r"\d", m[1]):
        return m[1].upper()
    m = re.search(r"\b45\d{8}\b", text or "")
    return m[0] if m else None


# ------------------------------------------------------------------ CERTIFICATE (CoA / CoC)

def parse_cert(doc, known_parts=()):
    text = ocr.document_text(doc)
    rows_txt = text.splitlines()
    out = {"part_number": None, "lot_number": None, "description": None, "manufacture_date": None,
           "expiration_date": None, "cert_type": None, "signed": None, "signature_line": False, "tests": []}
    for t in rows_txt:
        m = re.search(r"(?:CATALOG|CAT\.?|PART|PRODUCT|ITEM|REF(?:ERENCE)?|P/N)\s*(?:#|NO\.?|NUMBER|CODE)?\s*[:#.]\s*"
                      r"([A-Z0-9][A-Z0-9-./]{2,})", t, re.I)
        if m and not out["part_number"]:
            out["part_number"] = m[1].upper()
        m = re.search(r"\b(?:LOT|BATCH)\s*(?:#|NO\.?|NUMBER|ID)?\s*[:#.]?\s*([A-Z0-9][A-Z0-9-]{2,})", t, re.I)
        if m and not out["lot_number"] and re.search(r"\d", m[1]):
            out["lot_number"] = m[1].upper()
        m = re.search(r"(?:MANUFACTUR\w*|MFG\.?|PRODUCTION)\s*DATE\s*[:.]?\s*(.{4,20})", t, re.I)
        if m and not out["manufacture_date"]:
            out["manufacture_date"] = parse_date(m[1])
        m = re.search(r"(?:EXPIRATION|EXPIRY|EXP\.?|USE\s*BY)\s*(?:DATE)?\s*[:.]?\s*(.{4,20})", t, re.I)
        if m and not out["expiration_date"]:
            out["expiration_date"] = parse_date(m[1], end_of_month=True)
        m = re.search(r"DESCRIPTION\s*[:.]?\s*(.+?)(?:\s{2,}|$)", t, re.I)
        if m and not out["description"]:
            out["description"] = tidy(m[1])
    up = text.upper()
    if "ANALYSIS" in up:
        out["cert_type"] = "CoA"
    elif re.search(r"COMPLIANCE|CONFORMANCE|CONFORMITY", up):
        out["cert_type"] = "CoC"
    sig = r"(?:SIGNATURE|SIGNED\s*BY|REVIEWED\s*BY|APPROVED\s*BY|RELEASED\s*BY|WRITTEN\s*BY)(?:\s*/\s*DATE)?\s*:?"
    out["signature_line"] = bool(re.search(sig, up))
    # Something written after a signature label (handwriting reads as letters/digits) = signed.
    # Empty or "____" after every label = can't tell (None): the inspector looks.
    after = [m.group(1) for m in re.finditer(sig + r"([^\n]*?)(?=" + sig + r"|$)", up, re.M)]
    if after and all(sum(ch.isalnum() for ch in a) >= 3 for a in after):
        out["signed"] = True

    # Test table: a row with SPECIFICATION and RESULT, then one test per row
    for page in doc["pages"]:
        rows = ocr.rows(page)
        for i, r in enumerate(rows):
            t = row_text(r).upper().replace(" ", "")
            if "RESULT" in t and ("SPECIFICATION" in t or "LIMIT" in t or "ACCEPTANCE" in t):
                head = {k: None for k in ("parameter", "specification", "result")}
                for c in r:
                    u = c[0].upper().replace(" ", "")
                    key = "result" if "RESULT" in u else "specification" if re.search("SPEC|LIMIT|ACCEPT", u) else "parameter"
                    head[key] = head[key] or (c[2] + c[4]) / 2
                head = {k: v for k, v in head.items() if v is not None}
                if "parameter" not in head and r:
                    head["parameter"] = (r[0][2] + r[0][4]) / 2
                for r2 in rows[i + 1:]:
                    if len(r2) < 2:
                        break
                    test = {}
                    for c in r2:
                        col = min(head, key=lambda k: abs(head[k] - (c[2] + c[4]) / 2))
                        test[col] = (test.get(col, "") + " " + c[0]).strip()
                    out["tests"].append({"parameter": test.get("parameter"), "specification": test.get("specification"),
                                         "result": test.get("result")})
                break
    return out


# ------------------------------------------------------------------ ITEM PHOTO (the label)

def parse_label(doc, known_parts=()):
    text = ocr.document_text(doc)
    out = {"part_number": None, "lnh_item_number": None, "lot_number": None, "description": None,
           "expiration_date": None, "manufacture_date": None, "sterile": False, "temperatures": []}
    for t in text.splitlines():
        m = re.search(r"\b(?:REF|CAT(?:ALOG)?|PART|P/N|PRODUCT)\s*(?:#|NO\.?)?\s*[:#.]?\s*([A-Z0-9][A-Z0-9-./]{2,})", t, re.I)
        if m and not out["part_number"] and re.search(r"\d", m[1]):
            out["part_number"] = m[1].upper()
        m = re.search(r"\b(?:LOT|BATCH)\s*(?:#|NO\.?)?\s*[:#.]?\s*([A-Z0-9][A-Z0-9-]{2,})", t, re.I)
        if m and not out["lot_number"] and re.search(r"\d", m[1]):
            out["lot_number"] = m[1].upper()
        m = re.search(r"(?:EXP\w*|USE\s*BY)\s*(?:DATE)?\s*[:.]?\s*(.{4,20})", t, re.I)
        if m and not out["expiration_date"]:
            out["expiration_date"] = parse_date(m[1], end_of_month=True)
        m = re.search(r"(?:MFG|MANUFACTUR\w*|MFD|PROD\w*)\s*(?:DATE)?\s*[:.]?\s*(.{4,20})", t, re.I)
        if m and not out["manufacture_date"]:
            out["manufacture_date"] = parse_date(m[1])
    m = LNH_ITEM_RE.search(text)
    out["lnh_item_number"] = m[0] if m else None
    if not out["part_number"]:
        for t in re.findall(r"\S+", text):
            if looks_like_part(t) and not LNH_ITEM_RE.fullmatch(t.strip(".,")):
                out["part_number"] = t.strip(".,").upper()
                break
    out["sterile"] = bool(re.search(r"\bSTERIL|\bSTER\b", text, re.I))
    out["temperatures"] = [f"{t}°C" for t in re.findall(r"(-?\d{1,3})\s*°?\s*[C℃](?![A-Za-z])", text)]

    # Dates without a word next to them (labels use symbols): earliest = made, latest = expires
    if not (out["expiration_date"] and out["manufacture_date"]):
        found = [d for d in all_dates(text)]
        if found:
            raw_first, first = min(found, key=lambda x: x[1])
            raw_last, _ = max(found, key=lambda x: x[1])
            if not out["expiration_date"]:
                out["expiration_date"] = parse_date(raw_last, end_of_month=True)
            if not out["manufacture_date"] and len({d for _, d in found}) > 1:
                out["manufacture_date"] = first

    # Lot number without the word LOT: a number printed twice (text + under its barcode) is usually the lot
    if not out["lot_number"]:
        nums = re.findall(r"\b[A-Z0-9]{6,12}\b", text)
        twice = [n for n in nums if nums.count(n) > 1 and sum(c.isdigit() for c in n) >= 5]
        out["lot_number"] = twice[0] if twice else None

    # Description: the biggest printed words (tallest text) that aren't codes or boilerplate
    # near the part # / lot # (photos often show other papers or a screen in the background)
    lines = [l for p in doc["pages"] for l in p["lines"]]
    anchors = [l for l in lines if any(v and fuzzy(v) in fuzzy(l[0]) for v in (out["part_number"], out["lot_number"]))]
    cands = [l for l in lines if sum(c.isalpha() for c in l[0]) >= 6 and l[1] > 0.9
             and not re.search(r"LOT|REF|USE ONLY|IVD|MADE IN|PRODUCED FOR|STERIL|REVISION|EXP", l[0], re.I)]

    def score(l):
        height = l[5] - l[3]
        if not anchors:
            return height
        dist = min(abs((l[3] + l[5]) / 2 - (a[3] + a[5]) / 2) + abs(l[2] - a[2]) for a in anchors)
        return height / (1 + dist / 150)
    if cands:
        out["description"] = tidy(max(cands, key=score)[0])
    return out
