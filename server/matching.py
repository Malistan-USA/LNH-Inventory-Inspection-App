"""Finding the right specification, certificate and packing-slip line for an item.

Everything is compared on "keys": the number without spaces, dashes or case, so
"91-234-AB", "91 234 AB" and "91234ab" are the same part.

Specification:  by the manufacturer's part # (the approved parts on the sheet) or the LNH item #
                (e.g. 90-0001-01, printed on our labels). Best match wins:
                  exact     part # = an approved part #
                  item      part # = the spec's LNH item #
                  prefix    part # = approved part # + up to 4 extra characters (production code) -> confirm
                If two different specs match equally well, the inspector picks one.
Certificate:    by lot # AND part # (the entered part #, the approved part # or the LNH item #).
                A certificate for the same lot number but a different part is never used.
"""
import json
import re

from .db import get_db, rows_to_dicts
from .extract import fuzzy
from .pdftext import norm


def load_spec(spec_id):
    if not spec_id:
        return None
    row = get_db().execute("SELECT * FROM specifications WHERE id = ?", (spec_id,)).fetchone()
    return spec_dict(row) if row else None


def spec_dict(row):
    spec = dict(row)
    spec["item_types"] = json.loads(spec.get("item_types") or "[]")
    spec["revision_log"] = json.loads(spec.get("revision_log") or "[]")
    spec["approved_parts"] = rows_to_dicts(get_db().execute(
        "SELECT manufacturer, package_size, mfr_part_number, revision_level FROM spec_approved_parts "
        "WHERE spec_id = ? ORDER BY id", (spec["id"],)))
    return spec


def known_parts():
    """Every part # and LNH item # in the current specs (used to spot them on slips, labels, certs)."""
    db = get_db()
    parts = [r[0] for r in db.execute(
        """SELECT p.mfr_part_number FROM spec_approved_parts p JOIN specifications s ON s.id = p.spec_id
           WHERE s.status = 'current'""")]
    items = [r[0] for r in db.execute("SELECT item_number FROM specifications WHERE status = 'current'")]
    return parts + items


def find_specs(part):
    """All current specs this part # could belong to, best first: [{spec, match}]."""
    key = fuzzy(part)
    if not key:
        return []
    db = get_db()
    found = {}

    def add(spec_id, level, rank, mfr=None, manufacturer=None, extra=""):
        if spec_id not in found or rank < found[spec_id]["rank"]:
            found[spec_id] = {"rank": rank, "match": {"by": level, "mfr_part_number": mfr,
                                                      "manufacturer": manufacturer, "extra": extra,
                                                      "exact": level == "exact"}}

    for r in db.execute("""SELECT s.id, p.mfr_part_number, p.manufacturer FROM spec_approved_parts p
                           JOIN specifications s ON s.id = p.spec_id WHERE s.status = 'current'"""):
        approved = fuzzy(r["mfr_part_number"])
        if key == approved:
            add(r["id"], "exact", 0, r["mfr_part_number"], r["manufacturer"])
        elif approved and key.startswith(approved) and 0 < len(key) - len(approved) <= 4:
            add(r["id"], "prefix", 2, r["mfr_part_number"], r["manufacturer"], extra=norm(part)[len(norm(r["mfr_part_number"])):])
    for r in db.execute("SELECT id, item_number FROM specifications WHERE status = 'current'"):
        if key == fuzzy(r["item_number"]):
            add(r["id"], "item", 1)

    out = sorted(found.items(), key=lambda kv: kv[1]["rank"])
    return [{"spec": load_spec(sid), "match": v["match"]} for sid, v in out]


def find_spec(part, chosen_item_number=None):
    """(spec, match, candidates). With several equally good matches, the inspector's choice wins;
    without one, the first is used and match['ambiguous'] lists the others."""
    candidates = find_specs(part)
    if not candidates:
        return None, None, []
    if chosen_item_number:
        for c in candidates:
            if norm(c["spec"]["item_number"]) == norm(chosen_item_number):
                return c["spec"], c["match"], candidates
    best = candidates[0]
    same_level = [c for c in candidates if c["match"]["by"] == best["match"]["by"]]
    match = dict(best["match"])
    if len(same_level) > 1:
        match["ambiguous"] = [c["spec"]["item_number"] for c in same_level[1:]]
    return best["spec"], match, candidates


def cert_on_file(lot, part_numbers):
    """The library certificate for this lot and one of these part numbers, or None."""
    lot_key = norm(lot)
    keys = [norm(p) for p in part_numbers if p]
    if not lot_key or not keys:
        return None
    rows = get_db().execute("SELECT * FROM certificates WHERE lot_key = ?", (lot_key,)).fetchall()
    for r in rows:
        if r["part_key"] in keys:
            c = dict(r)
            c["fields"] = json.loads(c["fields"] or "{}")
            return c
    return None


def certs_for_lot_other_part(lot, part_numbers):
    """Certificates with this lot number but for a DIFFERENT part (shown as a warning, never used)."""
    keys = {norm(p) for p in part_numbers if p}
    rows = get_db().execute("SELECT part_number, lot_number, part_key FROM certificates WHERE lot_key = ?", (norm(lot),))
    return [{"part_number": r["part_number"], "lot_number": r["lot_number"]} for r in rows if r["part_key"] not in keys] if lot else []


def slip_line(slip_fields, part_numbers):
    """The packing-slip line for this item (by any of its part numbers), or None."""
    keys = {fuzzy(p) for p in part_numbers if p}
    for line in (slip_fields or {}).get("lines", []):
        nums = [line.get("part_number")] + (line.get("other_numbers") or [])
        if keys & {fuzzy(n) for n in nums if n}:
            return line
    return None


# ------------------------------------------------------------------ label (photo) vs specification

def label_findings(spec, label, label_text):
    """What the photo shows against the spec's label requirements:
    {"description": {ok, detail}, "other": {ok, detail}} (ok = None when it can't be told)."""
    out = {}
    text = label_text or ""
    if len(fuzzy(text)) < 10:
        text = ""                     # nothing readable on the photo: can't tell
    if spec.get("label_desc_general") and spec.get("item_description"):
        pieces = [p.strip() for p in re.split(r"[,;]", spec["item_description"]) if sum(c.isalpha() for c in p) >= 3]
        seen = [p for p in pieces if fuzzy(p) in fuzzy(text)]
        ok = bool(pieces) and len(seen) / len(pieces) >= 0.5
        out["description"] = {"ok": ok if text else None,
                              "detail": (f"Photo shows {', '.join(seen)}" if seen else "Description not found on the photo")
                              if text else "No photo text"}
    if spec.get("label_other") and spec.get("label_other_text"):
        need = re.findall(r'["“”]([^"“”]{3,})["“”]', spec["label_other_text"])
        missing = [p for p in need if fuzzy(p) not in fuzzy(text)]
        if re.search(r"storage", spec["label_other_text"], re.I) and not (
                (label or {}).get("temperatures") or re.search(r"°|℃|STORE", text, re.I)):
            missing.append("storage requirements")
        found = [p for p in need if p not in missing]
        parts = (["Photo shows " + ", ".join(f'"{p}"' for p in found)] if found else []) + \
                (["not found on the photo: " + ", ".join(missing)] if missing else [])
        out["other"] = {"ok": (not missing) if text else None,
                        "detail": "; ".join(parts) if text else "No photo text"}
    return out
