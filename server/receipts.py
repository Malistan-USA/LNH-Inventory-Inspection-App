"""Inspections (receipts) API.

GET  /api/receipts                    search/list (?q=PO, part or lot  &status=  &part=  &limit=)
GET  /api/receipts/summary            dashboard numbers and hold lists
GET  /api/receipts/open               quarantine list: everything not resolved yet
POST /api/receipts/<id>/step          tick a handling step {type, step, done}
POST /api/receipts/<id>/disposition   how it ended {disposition, approved_by, reference, notes}
GET  /api/receipts/prefill            what the app already knows (?part= &lot= &po=)
POST /api/receipts                    new inspection (multipart: data JSON + packing_slip, photo, certificate)
GET  /api/receipts/<id>               one inspection with check results and reports
POST /api/receipts/<id>/confirm       answer a "Needs confirmation" check {key, accept}
POST /api/receipts/<id>/capa          record the CAPA number {capa_number}
POST /api/receipts/<id>/second-party  record the 2nd-party result {result: pass|fail, notes}
POST /api/receipts/<id>/rerun         run all checks again (e.g. after an admin added the spec)
GET  /api/receipts/<id>/file/<kind>   slip | photo | cert | previous-photo
GET  /api/receipts/<id>/photos/<n>    one of the extra photos (item / packaging)
GET  /api/receipts/<id>/email.eml     Outlook draft for a discrepancy
"""
import json
from datetime import date

from flask import Blueprint, Response, current_app, jsonify, request, send_file

from . import ai_review, vision
from .auth import current_user, login_required
from .checks import cold_storage, run_checks
from .db import get_db, rows_to_dicts
from .files import absolute, save_pdf
from .matching import cert_on_file, certs_for_lot_other_part, find_spec, label_findings, load_spec, slip_line
from .pdftext import norm
from .photos import save_photo
from .procedures import DISPOSITIONS, FINAL_DISPOSITIONS, all_procedures
from .reading import DbCache, read_saved
from .reports import certificate_request, discrepancy_report, email_draft, final_report

receipts = Blueprint("receipts", __name__)


# ------------------------------------------------------------------ helpers

def latest_slip(po):
    row = get_db().execute("SELECT * FROM packing_slips WHERE po_number = ? ORDER BY id DESC LIMIT 1",
                           (po,)).fetchone()
    if not row:
        return None
    slip = dict(row)
    slip["fields"] = json.loads(slip["fields"] or "{}")
    return slip


def slip_values(result):
    """What is stored of a packing slip that was read: (raw_text, has_text, ocr, fields)."""
    text = result.get("text") or ""
    return (text, int(len(text.strip()) >= 20), int(bool(result.get("ocr") or result.get("engine") == "claude")),
            json.dumps({"po_number": result.get("po_number"), "lines": result.get("lines", []),
                        "warnings": result.get("warnings", [])}))


def photo_values(photo):
    return (photo or {}).get("text"), json.dumps({k: v for k, v in (photo or {}).items() if k != "text"})


def read_again(rec):
    """Files that could not be read earlier (AI or OCR was off then) get another try."""
    db = get_db()
    slip = db.execute("SELECT * FROM packing_slips WHERE id = ?", (rec["packing_slip_id"],)).fetchone()
    if slip and not slip["has_text"] and slip["pdf_path"] and absolute(slip["pdf_path"]).is_file():
        db.execute("UPDATE packing_slips SET raw_text = ?, has_text = ?, ocr = ?, fields = ? WHERE id = ?",
                   (*slip_values(read_saved(slip["pdf_path"], "slip")), slip["id"]))
    if rec["photo_path"] and not (rec["photo_text"] or "").strip() and absolute(rec["photo_path"]).is_file():
        rec["photo_text"], rec["photo_fields"] = photo_values(read_saved(rec["photo_path"], "label"))
        db.execute("UPDATE receipts SET photo_text = ?, photo_fields = ? WHERE id = ?",
                   (rec["photo_text"], rec["photo_fields"], rec["id"]))
    db.commit()


def save_slip(upload, po):
    """Save a packing slip PDF, read it (OCR for scans) and return its id."""
    path = save_pdf(upload, "packing_slips", po)
    result = read_saved(path, "slip")
    return get_db().execute(
        """INSERT INTO packing_slips (po_number, pdf_path, raw_text, has_text, ocr, fields, uploaded_by)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (po, path, *slip_values(result), current_user()["id"])).lastrowid


def part_names(rec, spec, match):
    """Every number this item may be printed under: entered part #, approved part #, LNH item #."""
    return [n for n in (rec["part_number"], match and match.get("mfr_part_number"), spec and spec["item_number"]) if n]


def previous_receipt(rec):
    """Newest PASSED receipt of the same part with a photo (the comparison photo)."""
    row = get_db().execute(
        """SELECT id, photo_hash, created_at FROM receipts
           WHERE id != ? AND photo_hash IS NOT NULL AND status = 'passed'
             AND (part_number = ? COLLATE NOCASE OR (spec_id IS NOT NULL AND spec_id = ?))
           ORDER BY id DESC LIMIT 1""",
        (rec.get("id") or 0, rec["part_number"], rec.get("spec_id"))).fetchone()
    return dict(row) if row else None


MAX_EXTRA_PHOTOS = 8

# Not resolved: not passed, and Purchasing/Quality hasn't decided yet
OPEN = "(r.status != 'passed' AND (r.disposition IS NULL OR r.disposition = 'pending'))"


def log_event(receipt_id, detail):
    """Write down who did what. The caller commits."""
    get_db().execute("INSERT INTO receipt_events (receipt_id, user_id, detail) VALUES (?, ?, ?)",
                     (receipt_id, current_user()["id"], detail))


def guide(receipt_id, results):
    """The handling steps for the problems of one inspection, with the ones already done."""
    types = {}
    for x in results:
        if x["result"] in ("fail", "hold") or x.get("notice"):
            for t in x.get("types") or []:
                types[t] = types.get(t) or x["result"] != "pass"      # False = only a notice, nothing is held
    if not types:
        return []
    texts = all_procedures()
    done = {(d["type"], d["step"]): d for d in get_db().execute(
        """SELECT s.type, s.step, s.done_at, u.name FROM receipt_steps s LEFT JOIN users u ON u.id = s.user_id
           WHERE s.receipt_id = ?""", (receipt_id,))}
    out = []
    for t, hold in types.items():
        steps = []
        for text in texts[t]["steps"]:
            d = done.get((t, text))
            steps.append({"text": text, "done": bool(d), "by": d and d["name"], "at": d and d["done_at"]})
        out.append({"type": t, "title": texts[t]["title"], "reference": texts[t]["reference"], "hold": hold, "steps": steps})
    return out


def open_items():
    """The quarantine list: oldest first, because those need follow-up."""
    rows = get_db().execute(
        f"""SELECT r.id, r.created_at, r.po_number, r.part_number, r.lot_number, r.physical_qty, r.status,
                   r.discrepancy_type, r.capa_number, r.disposition, r.check_results, u.name AS inspector, s.item_number
            FROM receipts r LEFT JOIN users u ON u.id = r.user_id
            LEFT JOIN specifications s ON s.id = r.spec_id WHERE {OPEN} ORDER BY r.id""").fetchall()
    out = []
    for row in rows:
        item = dict(row)
        groups = guide(item["id"], json.loads(item.pop("check_results") or "[]"))
        item["problems"] = [g["title"] for g in groups]
        item["steps_total"] = sum(len(g["steps"]) for g in groups)
        item["steps_done"] = sum(s["done"] for g in groups for s in g["steps"])
        out.append(item)
    return out


def extra_photos(receipt_id):
    return rows_to_dicts(get_db().execute(
        "SELECT id, kind, path FROM receipt_photos WHERE receipt_id = ? ORDER BY id", (receipt_id,)))


def run_ai_review(rec, spec, slip, cert_path):
    """Claude compares everything with the spec sheet (only when DOC_READER=claude).
    Returns the review, {"error": ...} if it didn't work, or None when there is nothing to review."""
    if not vision.enabled() or not spec:
        return None
    photos = extra_photos(rec["id"])
    item_photos = [p["path"] for p in photos if p["kind"] == "item"]
    if rec["photo_path"]:
        item_photos.insert(0, rec["photo_path"])
    needs = ai_review.build_requirements(spec, rec, bool(item_photos), bool(cert_path))
    if not needs:
        return None
    files = [("specification sheet (PDF)", spec.get("pdf_path")), ("certificate", cert_path)]
    files += [(f"item photo {i}", p) for i, p in enumerate(item_photos, 1)]
    files += [(f"packaging photo {i}", p["path"])
              for i, p in enumerate((p for p in photos if p["kind"] == "packaging"), 1)]
    files = [(title, absolute(path)) for title, path in files if path and absolute(path).is_file()]
    line = (slip or {}).get("line") or {}
    try:
        return ai_review.review(spec, {**rec, "slip_description": line.get("description")}, needs, files, DbCache())
    except Exception as e:                     # no internet, no key, refused ...: the normal checks still run
        current_app.logger.exception("AI review of inspection %s failed", rec["id"])
        return {"error": f"The AI review did not work ({type(e).__name__}: {e})"[:300]}


def evaluate(receipt_id, retry_ai=True):
    """Load everything for a receipt, run the check engine, save the results.
    retry_ai=False: if the AI review failed last time, don't wait for it again (small updates)."""
    db = get_db()
    rec = dict(db.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone())
    if retry_ai:
        read_again(rec)
    rec["photo_fields"] = json.loads(rec.get("photo_fields") or "{}")
    spec, match, _ = find_spec(rec["part_number"], rec.get("chosen_item_number"))
    names = part_names(rec, spec, match)
    slip = None
    if rec["packing_slip_id"]:
        row = db.execute("SELECT * FROM packing_slips WHERE id = ?", (rec["packing_slip_id"],)).fetchone()
        if row:
            slip = dict(row)
            slip["fields"] = json.loads(slip["fields"] or "{}")
            slip["line"] = slip_line(slip["fields"], names)

    # Certificate: one already in the library for this part + lot is reused.
    # A cert that THIS inspection added to the library is re-checked from the upload each time.
    own_tag = f"inspection #{receipt_id}"
    cert, own_cert = None, None
    if rec["certificate_id"]:
        row = db.execute("SELECT * FROM certificates WHERE id = ?", (rec["certificate_id"],)).fetchone()
        if row and row["source"] == own_tag:
            own_cert = dict(row)
        elif row:
            cert = dict(row)
            cert["fields"] = json.loads(cert["fields"] or "{}")
    if not cert:
        found = cert_on_file(rec["lot_number"], names)
        if found and found.get("source") != own_tag:
            cert = found

    # A certificate someone uploaded straight into the library hasn't been checked against the spec yet:
    # check it like a new upload, and link it to this inspection only if it passes.
    lib_cert = None
    if cert and cert.get("source") == "library upload":
        lib_cert, cert = cert, None

    cert_path = None                   # the certificate to check now
    new_cert = None                    # {"text", "fields", "ocr"} of a certificate to check now
    if lib_cert:
        new_cert = {"text": lib_cert.get("raw_text") or "", "fields": lib_cert["fields"],
                    "ocr": bool(lib_cert["fields"].get("ocr"))}
        cert_path = lib_cert["pdf_path"]
    elif not cert and rec["cert_upload_path"]:
        r = read_saved(rec["cert_upload_path"], "cert")
        new_cert = {"text": r.get("text") or "", "fields": r, "ocr": bool(r.get("ocr") or r.get("engine") == "claude")}
        cert_path = rec["cert_upload_path"]

    last = json.loads(rec["ai_review"]) if rec["ai_review"] else {}
    review = last if last.get("error") and not retry_ai else run_ai_review(rec, spec, slip, cert_path)

    rec["spec_id"] = spec["id"] if spec else None
    prev = previous_receipt(rec)
    results, status, dtype = run_checks({
        "receipt": rec, "spec": spec, "match": match, "slip": slip,
        "cert_on_file": cert, "new_cert": new_cert,
        "other_part_same_lot": certs_for_lot_other_part(rec["lot_number"], names),
        "previous_photo_hash": prev and prev["photo_hash"],
        "label": label_findings(spec, rec["photo_fields"], rec.get("photo_text")) if spec else {},
        "confirmations": json.loads(rec["confirmations"] or "{}"),
        "ai": review,
    })

    # A new certificate that passed (or was accepted) goes into the library for this part + lot;
    # if it no longer passes (e.g. the inspector rejected it), it is taken out again.
    cert_check = next((x for x in results if x["key"] == "certificate"), None)
    cert_ok = bool(cert_check and cert_check["result"] == "pass")
    cert_id = cert["id"] if cert else None
    if lib_cert:
        cert_id = lib_cert["id"] if cert_ok else None
    elif not cert:
        if cert_ok and own_cert:
            cert_id = own_cert["id"]
        elif cert_ok and rec["cert_upload_path"] and rec["lot_number"]:
            part = (match and match.get("mfr_part_number")) or rec["part_number"]
            cert_id = db.execute(
                """INSERT INTO certificates (part_number, lot_number, part_key, lot_key, cert_type, spec_id,
                                             pdf_path, raw_text, fields, source, uploaded_by)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (part, rec["lot_number"], norm(part), norm(rec["lot_number"]), new_cert["fields"].get("cert_type"),
                 spec and spec["id"], rec["cert_upload_path"], new_cert["text"],
                 json.dumps({k: v for k, v in new_cert["fields"].items() if k != "text"}),
                 own_tag, rec["user_id"])).lastrowid
        elif own_cert:
            db.execute("UPDATE receipts SET certificate_id = NULL WHERE id = ?", (receipt_id,))
            db.execute("DELETE FROM certificates WHERE id = ?", (own_cert["id"],))

    db.execute(
        """UPDATE receipts SET spec_id = ?, certificate_id = ?, check_results = ?, status = ?,
           discrepancy_type = ?, ai_review = ?, updated_at = datetime('now', 'localtime') WHERE id = ?""",
        (rec["spec_id"], cert_id, json.dumps(results), status, dtype,
         json.dumps(review) if review else None, receipt_id))
    db.commit()


def receipt_payload(receipt_id):
    db = get_db()
    row = db.execute(
        """SELECT r.*, u.name AS inspector, v.name AS vendor_name, v.email AS vendor_email,
                  b.name AS buyer_name, b.email AS buyer_email
           FROM receipts r LEFT JOIN users u ON u.id = r.user_id
           LEFT JOIN vendors v ON v.id = r.vendor_id LEFT JOIN buyers b ON b.id = r.buyer_id
           WHERE r.id = ?""", (receipt_id,)).fetchone()
    if not row:
        return None
    rec = dict(row)
    rec["check_results"] = json.loads(rec["check_results"] or "[]")
    rec["confirmations"] = json.loads(rec["confirmations"] or "{}")
    spec = load_spec(rec["spec_id"])
    rec["spec"] = spec and {k: spec[k] for k in ("id", "item_number", "revision", "status", "cert_required",
                                                 "item_description", "aql", "uom", "special_packaging", "pdf_path")}
    rec["photo_fields"] = json.loads(rec.get("photo_fields") or "{}")
    rec["ai_review"] = json.loads(rec["ai_review"]) if rec["ai_review"] else None
    if rec["ai_review"] and rec["ai_review"].get("answers"):      # a list keeps the order of the requirements
        rec["ai_review"]["answers"] = list(rec["ai_review"]["answers"].values())
    rec["extra_photos"] = [{"id": p["id"], "kind": p["kind"]} for p in extra_photos(receipt_id)]
    rec["guide"] = guide(receipt_id, rec["check_results"])
    rec["cold"] = cold_storage(spec)
    rec["events"] = rows_to_dicts(db.execute(
        """SELECT e.at, e.detail, u.name FROM receipt_events e LEFT JOIN users u ON u.id = e.user_id
           WHERE e.receipt_id = ? ORDER BY e.id DESC""", (receipt_id,)))
    prev = previous_receipt(rec)
    rec["previous_receipt"] = prev
    rec["has_slip"] = bool(rec["packing_slip_id"])
    cert = db.execute("SELECT id, lot_number, cert_type, source, uploaded_at FROM certificates WHERE id = ?",
                      (rec["certificate_id"],)).fetchone() if rec["certificate_id"] else None
    rec["certificate"] = dict(cert) if cert else None
    if rec["status"] == "passed":
        rec["report_kind"], rec["report"] = "final", final_report(rec, rec["check_results"], spec)
    elif rec["status"] in ("discrepancy", "hold_capa") or rec["disposition"] in FINAL_DISPOSITIONS:
        rec["report_kind"], rec["report"] = "discrepancy", discrepancy_report(rec, rec["check_results"], spec)
    elif rec["status"] == "hold_certificate":
        rec["report_kind"], rec["report"] = "cert_request", certificate_request(rec, spec)
    else:
        rec["report_kind"], rec["report"] = None, None
    for k in ("photo_hash", "photo_text"):
        rec.pop(k, None)
    return rec


def to_int(v):
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError(f"'{v}' is not a whole number")


def to_date(v, label):
    if not v:
        return None
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        raise ValueError(f"{label} must be a date")


# ------------------------------------------------------------------ read

@receipts.get("")
def list_receipts():
    q = (request.args.get("q") or "").strip()
    status = request.args.get("status")
    part = request.args.get("part")
    limit = min(int(request.args.get("limit", 200)), 1000)
    sql = """SELECT r.id, r.created_at, r.po_number, r.part_number, r.lot_number, r.physical_qty,
                    r.status, r.discrepancy_type, r.capa_number, r.disposition, r.photo_path IS NOT NULL AS has_photo,
                    u.name AS inspector, s.item_number, s.revision
             FROM receipts r LEFT JOIN users u ON u.id = r.user_id
             LEFT JOIN specifications s ON s.id = r.spec_id WHERE 1 = 1"""
    args = []
    if q:
        sql += """ AND (r.po_number LIKE ? OR r.part_number LIKE ? OR r.lot_number LIKE ?
                   OR s.item_number LIKE ?)"""
        args += [f"%{q}%"] * 4
    if status:
        sql += " AND r.status = ?"
        args.append(status)
    if part:
        sql += " AND r.part_number = ? COLLATE NOCASE"
        args.append(part)
    sql += " ORDER BY r.id DESC LIMIT ?"
    args.append(limit)
    return jsonify(rows_to_dicts(get_db().execute(sql, args)))


@receipts.get("/open")
def list_open():
    return jsonify(open_items())


@receipts.get("/summary")
def summary():
    db = get_db()
    today = date.today().isoformat()
    counts = dict(db.execute("""SELECT status, COUNT(*) FROM receipts
                                WHERE substr(created_at, 1, 10) = ? GROUP BY status""", (today,)).fetchall())

    def lst(where):
        return rows_to_dicts(db.execute(
            f"""SELECT r.id, r.created_at, r.po_number, r.part_number, r.lot_number, r.status,
                       r.discrepancy_type, r.capa_number, u.name AS inspector, s.item_number
                FROM receipts r LEFT JOIN users u ON u.id = r.user_id
                LEFT JOIN specifications s ON s.id = r.spec_id
                WHERE {where} ORDER BY r.id DESC LIMIT 50"""))
    return jsonify(
        today=today,
        counts=counts,
        total_today=sum(counts.values()),
        hold_capa=lst(f"r.status = 'hold_capa' AND {OPEN}"),
        hold_second_party=lst(f"r.status = 'hold_second_party' AND {OPEN}"),
        hold_certificate=lst(f"r.status = 'hold_certificate' AND {OPEN}"),
        needs_attention=lst(f"r.status IN ('needs_confirmation', 'in_progress') AND {OPEN}"),
        discrepancies=lst(f"r.status = 'discrepancy' AND {OPEN}"),
        recent=lst(f"substr(r.created_at, 1, 10) = '{today}'"),
        library=dict(
            specs=db.execute("SELECT COUNT(*) FROM specifications WHERE status = 'current'").fetchone()[0],
            certs=db.execute("SELECT COUNT(*) FROM certificates").fetchone()[0],
            receipts=db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]),
    )


@receipts.get("/prefill")
def prefill():
    """Everything the app already knows, shown while the inspector types (?part= &lot= &po= &spec=)."""
    part = (request.args.get("part") or "").strip()
    lot = (request.args.get("lot") or "").strip()
    po = (request.args.get("po") or "").strip()
    chosen = (request.args.get("spec") or "").strip() or None
    out = {"spec": None, "match": None, "candidates": [], "certificate": None, "other_part_same_lot": [],
           "slip": None, "last_receipt": None, "packaging_required": None, "cold": None}
    spec = match = None

    if part:
        spec, match, candidates = find_spec(part, chosen)
        out["spec"], out["match"] = spec, match
        out["cold"] = cold_storage(spec)
        out["packaging_required"] = ai_review.packaging_required(spec) if spec else None
        out["candidates"] = [{"item_number": c["spec"]["item_number"], "revision": c["spec"]["revision"],
                              "item_description": c["spec"]["item_description"], "by": c["match"]["by"]}
                             for c in candidates]
        last = get_db().execute(
            """SELECT r.id, r.created_at, r.status, r.lot_number, r.vendor_id, r.buyer_id,
                      r.photo_path IS NOT NULL AS has_photo, v.name AS vendor_name, b.name AS buyer_name
               FROM receipts r LEFT JOIN vendors v ON v.id = r.vendor_id LEFT JOIN buyers b ON b.id = r.buyer_id
               WHERE r.part_number = ? COLLATE NOCASE OR (r.spec_id IS NOT NULL AND r.spec_id = ?)
               ORDER BY r.status = 'passed' AND r.photo_path IS NOT NULL DESC, r.id DESC LIMIT 1""",
            (part, spec and spec["id"])).fetchone()
        out["last_receipt"] = dict(last) if last else None
        if lot:
            names = part_names({"part_number": part}, spec, match)
            cert = cert_on_file(lot, names)
            if cert:
                cert.pop("raw_text", None)
                out["certificate"] = cert
            out["other_part_same_lot"] = certs_for_lot_other_part(lot, names)

    if po:
        slip = latest_slip(po)
        if slip:
            line = slip_line(slip["fields"], part_names({"part_number": part}, spec, match)) if part else None
            out["slip"] = {"id": slip["id"], "uploaded_at": slip["uploaded_at"], "has_text": bool(slip["has_text"]),
                           "lines": slip["fields"].get("lines", []), "line": line,
                           "qty_ordered": line and line.get("qty_ordered"),
                           "qty_shipped": line and line.get("qty_shipped")}
    return jsonify(out)


@receipts.get("/<int:receipt_id>")
def get_receipt(receipt_id):
    rec = receipt_payload(receipt_id)
    return jsonify(rec) if rec else (jsonify(error="Not found"), 404)


@receipts.get("/<int:receipt_id>/file/<kind>")
def get_file(receipt_id, kind):
    db = get_db()
    rec = db.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    if not rec:
        return jsonify(error="Not found"), 404
    path, mime = None, "application/pdf"
    if kind == "photo":
        path, mime = rec["photo_path"], "image/jpeg"
    elif kind == "previous-photo":
        prev = previous_receipt(dict(rec))
        if prev:
            path = db.execute("SELECT photo_path FROM receipts WHERE id = ?", (prev["id"],)).fetchone()[0]
        mime = "image/jpeg"
    elif kind == "slip" and rec["packing_slip_id"]:
        path = db.execute("SELECT pdf_path FROM packing_slips WHERE id = ?", (rec["packing_slip_id"],)).fetchone()[0]
    elif kind == "cert":
        if rec["certificate_id"]:
            path = db.execute("SELECT pdf_path FROM certificates WHERE id = ?", (rec["certificate_id"],)).fetchone()[0]
        path = path or rec["cert_upload_path"]
    if not path or not absolute(path).is_file():
        return jsonify(error="File not found"), 404
    return send_file(absolute(path), mimetype=mime)


@receipts.get("/<int:receipt_id>/photos/<int:photo_id>")
def get_extra_photo(receipt_id, photo_id):
    row = get_db().execute("SELECT path FROM receipt_photos WHERE id = ? AND receipt_id = ?",
                           (photo_id, receipt_id)).fetchone()
    if not row or not absolute(row["path"]).is_file():
        return jsonify(error="Photo not found"), 404
    return send_file(absolute(row["path"]), mimetype="image/jpeg")


@receipts.get("/<int:receipt_id>/email.eml")
def email(receipt_id):
    rec = receipt_payload(receipt_id)
    if not rec or rec["report_kind"] not in ("discrepancy", "cert_request"):
        return jsonify(error="Only discrepancies and certificate requests have an email draft"), 400
    db = get_db()
    attachments = []
    if rec["packing_slip_id"]:
        p = db.execute("SELECT pdf_path FROM packing_slips WHERE id = ?", (rec["packing_slip_id"],)).fetchone()[0]
        attachments.append((absolute(p), "application/pdf"))
    if rec["photo_path"]:
        attachments.append((absolute(rec["photo_path"]), "image/jpeg"))
    attachments += [(absolute(p["path"]), "image/jpeg") for p in extra_photos(receipt_id)]
    kind = rec["report_kind"]
    if kind == "cert_request":
        attachments = []                      # the vendor doesn't need our slip/photo to send a cert
    data = email_draft(rec, rec["report"], [rec["vendor_email"], rec["buyer_email"]], attachments, kind)
    name = "Certificate-request" if kind == "cert_request" else "Discrepancy"
    return Response(data, mimetype="message/rfc822", headers={
        "Content-Disposition": f'attachment; filename="{name}-PO{rec["po_number"]}-receipt{receipt_id}.eml"'})


# ------------------------------------------------------------------ write

@receipts.post("")
@login_required
def create_receipt():
    data = json.loads(request.form.get("data") or "{}")
    files = request.files
    db = get_db()
    try:
        po = (data.get("po_number") or "").strip()
        part = (data.get("part_number") or "").strip().upper()
        if not po or not part:
            raise ValueError("PO number and part number are required")
        physical = to_int(data.get("physical_qty"))
        if physical is None:
            raise ValueError("Physical quantity is required")
        sterile = data.get("sterile") if data.get("sterile") in ("yes", "no", "na") else None
        exp = to_date(data.get("expiration_date"), "Expiration date")
        dom = to_date(data.get("manufacture_date"), "Date of manufacture")

        # Packing slip: new upload (read now - instant if the form already read it), or the one on file
        # (or none at all: that is a discrepancy to record, not a reason to stop)
        upload = files.get("packing_slip")
        if data.get("no_slip"):
            slip_id = None
        elif upload and upload.filename:
            slip_id = save_slip(upload, po)
        else:
            slip = latest_slip(po)
            if not slip:
                raise ValueError(f"Upload the packing slip - there is none on file for PO {po} - "
                                 "or tick that the shipment came without one")
            slip_id = slip["id"]

        cur = db.execute(
            """INSERT INTO receipts (user_id, po_number, part_number, lot_number, physical_qty, expiration_date,
                   manufacture_date, sterile, damaged, handling_ok, label_desc_ok, label_other_ok,
                   slip_qty_ordered, slip_qty_shipped, notes, packing_slip_id, vendor_id, buyer_id,
                   chosen_item_number, packaging_ok, no_slip, leaking, damaged_qty, damage_notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (current_user()["id"], po, part, (data.get("lot_number") or "").strip().upper() or None, physical,
             exp, dom, sterile, int(bool(data.get("damaged"))),
             int(bool(data.get("handling_ok"))), int(bool(data.get("label_desc_ok"))),
             int(bool(data.get("label_other_ok"))),
             to_int(data.get("slip_qty_ordered")), to_int(data.get("slip_qty_shipped")),
             (data.get("notes") or "").strip() or None, slip_id,
             to_int(data.get("vendor_id")), to_int(data.get("buyer_id")),
             (data.get("chosen_item_number") or "").strip() or None, int(bool(data.get("packaging_ok"))),
             int(bool(data.get("no_slip"))), int(bool(data.get("leaking"))), to_int(data.get("damaged_qty")),
             (data.get("damage_notes") or "").strip() or None))
        rid = cur.lastrowid

        photo_path, photo_hash = save_photo(files.get("photo"), "receipts", rid)
        photo = read_saved(photo_path, "label") if photo_path else None
        extra = [(kind, f) for kind, name in (("item", "item_photos"), ("packaging", "packaging_photos"))
                 for f in files.getlist(name) if f.filename]
        if len(extra) > MAX_EXTRA_PHOTOS:
            raise ValueError(f"At most {MAX_EXTRA_PHOTOS} extra photos per inspection")
        for n, (kind, f) in enumerate(extra, 1):
            path, _ = save_photo(f, "receipts", rid, name=f"{kind}-{n}")
            db.execute("INSERT INTO receipt_photos (receipt_id, kind, path) VALUES (?, ?, ?)", (rid, kind, path))
        cert_path = save_pdf(files.get("certificate"), "receipts", str(rid))
        db.execute("""UPDATE receipts SET photo_path = ?, photo_hash = ?, photo_text = ?, photo_fields = ?,
                      cert_upload_path = ? WHERE id = ?""",
                   (photo_path, photo_hash, *photo_values(photo), cert_path, rid))
        db.commit()
    except ValueError as e:
        db.rollback()
        return jsonify(error=str(e)), 400

    evaluate(rid)
    return jsonify(receipt_payload(rid)), 201


def _update(receipt_id, sql, args, retry_ai=False):
    db = get_db()
    if not db.execute("SELECT 1 FROM receipts WHERE id = ?", (receipt_id,)).fetchone():
        return jsonify(error="Not found"), 404
    db.execute(sql, args)
    db.commit()
    evaluate(receipt_id, retry_ai)
    return jsonify(receipt_payload(receipt_id))


@receipts.post("/<int:receipt_id>/confirm")
@login_required
def confirm(receipt_id):
    data = request.get_json(silent=True) or {}
    row = get_db().execute("SELECT confirmations FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    if not row:
        return jsonify(error="Not found"), 404
    conf = json.loads(row[0] or "{}")
    conf[str(data.get("key"))] = bool(data.get("accept"))
    log_event(receipt_id, f"{'Accepted' if data.get('accept') else 'Rejected'}: {str(data.get('key')).replace('_', ' ')}")
    return _update(receipt_id, "UPDATE receipts SET confirmations = ? WHERE id = ?", (json.dumps(conf), receipt_id))


@receipts.post("/<int:receipt_id>/capa")
@login_required
def set_capa(receipt_id):
    capa = ((request.get_json(silent=True) or {}).get("capa_number") or "").strip()
    if not capa:
        return jsonify(error="Enter the CAPA number"), 400
    if get_db().execute("SELECT 1 FROM receipts WHERE id = ?", (receipt_id,)).fetchone():
        log_event(receipt_id, f"CAPA number: {capa}")
    return _update(receipt_id, "UPDATE receipts SET capa_number = ? WHERE id = ?", (capa, receipt_id))


@receipts.post("/<int:receipt_id>/step")
@login_required
def tick_step(receipt_id):
    data = request.get_json(silent=True) or {}
    db = get_db()
    row = db.execute("SELECT check_results FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    if not row:
        return jsonify(error="Not found"), 404
    step = (data.get("type"), data.get("step"))
    if step not in {(g["type"], s["text"]) for g in guide(receipt_id, json.loads(row[0])) for s in g["steps"]}:
        return jsonify(error="This step does not belong to the inspection any more - reload the page"), 400
    if data.get("done"):
        changed = db.execute("INSERT OR IGNORE INTO receipt_steps (receipt_id, type, step, user_id) VALUES (?, ?, ?, ?)",
                             (receipt_id, *step, current_user()["id"])).rowcount
    else:
        changed = db.execute("DELETE FROM receipt_steps WHERE receipt_id = ? AND type = ? AND step = ?",
                             (receipt_id, *step)).rowcount
    if changed:
        log_event(receipt_id, f"{'Done' if data.get('done') else 'Not done after all'}: {step[1]}")
    db.commit()
    return jsonify(receipt_payload(receipt_id))


@receipts.post("/<int:receipt_id>/disposition")
@login_required
def set_disposition(receipt_id):
    """Write down what Purchasing / Quality decided. The app and the inspector don't decide it themselves,
    so the name of the person who approved it is required."""
    data = request.get_json(silent=True) or {}
    db = get_db()
    rec = db.execute("SELECT status, disposition FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    if not rec:
        return jsonify(error="Not found"), 404
    choice = data.get("disposition")
    approved_by, reference, notes = ((str(data.get(k) or "")).strip() or None for k in ("approved_by", "reference", "notes"))
    if choice not in DISPOSITIONS:
        return jsonify(error="Choose a disposition"), 400
    if rec["status"] == "passed":
        return jsonify(error="This inspection passed - there is nothing to decide"), 400
    if rec["disposition"] in FINAL_DISPOSITIONS and current_user()["role"] != "admin":
        return jsonify(error="A final disposition is recorded already. Only an admin can change it"), 403
    if choice in FINAL_DISPOSITIONS:
        if rec["status"] in ("needs_confirmation", "in_progress"):
            return jsonify(error="First answer the open questions of the checks"), 400
        if not approved_by:
            return jsonify(error="Enter who approved it (Purchasing or Quality)"), 400
        if choice == "accept_changes" and not reference:
            return jsonify(error="Enter the approved change (document or specification revision)"), 400
    db.execute("""UPDATE receipts SET disposition = ?, disposition_approved_by = ?, disposition_reference = ?,
                  disposition_notes = ?, disposition_at = datetime('now', 'localtime'), disposition_user = ? WHERE id = ?""",
               (choice, approved_by, reference, notes, current_user()["id"], receipt_id))
    log_event(receipt_id, f"Disposition: {DISPOSITIONS[choice]}" + (f", approved by {approved_by}" if approved_by else "")
              + (f", reference {reference}" if reference else ""))
    db.commit()
    return jsonify(receipt_payload(receipt_id))


@receipts.post("/<int:receipt_id>/second-party")
@login_required
def second_party(receipt_id):
    data = request.get_json(silent=True) or {}
    if data.get("result") not in ("pass", "fail"):
        return jsonify(error="Result must be pass or fail"), 400
    return _update(receipt_id, "UPDATE receipts SET second_party_result = ?, second_party_notes = ? WHERE id = ?",
                   (data["result"], (data.get("notes") or "").strip() or None, receipt_id))


@receipts.post("/<int:receipt_id>/certificate")
@login_required
def upload_certificate(receipt_id):
    """The vendor emailed the missing certificate: attach it to this inspection and check it."""
    db = get_db()
    rec = db.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    if not rec:
        return jsonify(error="Not found"), 404
    if not rec["lot_number"]:
        return jsonify(error="This inspection has no lot number, so a certificate can't be matched to it"), 400
    try:
        path = save_pdf(request.files.get("pdf"), "receipts", str(receipt_id), "certificate")
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not path:
        return jsonify(error="Choose the certificate PDF"), 400
    # A previous answer about an older (scanned) upload doesn't apply to the new file
    conf = json.loads(rec["confirmations"] or "{}")
    conf.pop("certificate", None)
    conf.pop("ai_concerns", None)
    return _update(receipt_id, "UPDATE receipts SET cert_upload_path = ?, confirmations = ? WHERE id = ?",
                   (path, json.dumps(conf), receipt_id), retry_ai=True)


def recheck_waiting_for_cert(part, lot):
    """After a certificate is added to the library, re-check inspections waiting for that lot."""
    rows = get_db().execute(
        """SELECT id, lot_number FROM receipts WHERE status IN ('hold_certificate', 'hold_capa', 'needs_confirmation', 'discrepancy')
           AND lot_number IS NOT NULL""").fetchall()
    ids = [r["id"] for r in rows if norm(r["lot_number"]) == norm(lot)]
    for rid in ids:
        evaluate(rid)
    return len(ids)


@receipts.post("/<int:receipt_id>/rerun")
@login_required
def rerun(receipt_id):
    return _update(receipt_id, "SELECT 1", (), retry_ai=True)
