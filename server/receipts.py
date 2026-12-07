"""Inspections (receipts) API.

GET  /api/receipts                    search/list (?q=PO, part or lot  &status=  &part=  &limit=)
GET  /api/receipts/summary            dashboard numbers and hold lists
GET  /api/receipts/prefill            what the app already knows (?part= &lot= &po=)
POST /api/receipts                    new inspection (multipart: data JSON + packing_slip, photo, certificate)
GET  /api/receipts/<id>               one inspection with check results and reports
POST /api/receipts/<id>/confirm       answer a "Needs confirmation" check {key, accept}
POST /api/receipts/<id>/capa          record the CAPA number {capa_number}
POST /api/receipts/<id>/second-party  record the 2nd-party result {result: pass|fail, notes}
POST /api/receipts/<id>/rerun         run all checks again (e.g. after an admin added the spec)
GET  /api/receipts/<id>/file/<kind>   slip | photo | cert | previous-photo
GET  /api/receipts/<id>/email.eml     Outlook draft for a discrepancy
"""
import json
from datetime import date

from flask import Blueprint, Response, jsonify, request, send_file

from .auth import current_user, login_required
from .checks import run_checks
from .db import get_db, rows_to_dicts
from .files import absolute, save_pdf
from .matching import cert_on_file, certs_for_lot_other_part, find_spec, label_findings, load_spec, slip_line
from .pdftext import norm
from .photos import save_photo
from .reading import read_saved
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


def save_slip(upload, po):
    """Save a packing slip PDF, read it (OCR for scans) and return its id."""
    path = save_pdf(upload, "packing_slips", po)
    result = read_saved(path, "slip")
    text = result.get("text") or ""
    return get_db().execute(
        """INSERT INTO packing_slips (po_number, pdf_path, raw_text, has_text, ocr, fields, uploaded_by)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (po, path, text, int(len(text.strip()) >= 20), int(bool(result.get("ocr") or result.get("engine") == "claude")),
         json.dumps({"po_number": result.get("po_number"), "lines": result.get("lines", [])}),
         current_user()["id"])).lastrowid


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


def evaluate(receipt_id):
    """Load everything for a receipt, run the check engine, save the results."""
    db = get_db()
    rec = dict(db.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone())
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

    new_cert = None                    # {"text", "fields", "ocr"} of a certificate to check now
    if lib_cert:
        new_cert = {"text": lib_cert.get("raw_text") or "", "fields": lib_cert["fields"],
                    "ocr": bool(lib_cert["fields"].get("ocr"))}
    elif not cert and rec["cert_upload_path"]:
        r = read_saved(rec["cert_upload_path"], "cert")
        new_cert = {"text": r.get("text") or "", "fields": r, "ocr": bool(r.get("ocr") or r.get("engine") == "claude")}

    rec["spec_id"] = spec["id"] if spec else None
    prev = previous_receipt(rec)
    results, status, dtype = run_checks({
        "receipt": rec, "spec": spec, "match": match, "slip": slip,
        "cert_on_file": cert, "new_cert": new_cert,
        "other_part_same_lot": certs_for_lot_other_part(rec["lot_number"], names),
        "previous_photo_hash": prev and prev["photo_hash"],
        "label": label_findings(spec, rec["photo_fields"], rec.get("photo_text")) if spec else {},
        "confirmations": json.loads(rec["confirmations"] or "{}"),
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
           discrepancy_type = ?, updated_at = datetime('now', 'localtime') WHERE id = ?""",
        (rec["spec_id"], cert_id, json.dumps(results), status, dtype, receipt_id))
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
    prev = previous_receipt(rec)
    rec["previous_receipt"] = prev
    rec["has_slip"] = bool(rec["packing_slip_id"])
    cert = db.execute("SELECT id, lot_number, cert_type, source, uploaded_at FROM certificates WHERE id = ?",
                      (rec["certificate_id"],)).fetchone() if rec["certificate_id"] else None
    rec["certificate"] = dict(cert) if cert else None
    if rec["status"] == "passed":
        rec["report_kind"], rec["report"] = "final", final_report(rec, rec["check_results"], spec)
    elif rec["status"] in ("discrepancy", "hold_capa"):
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
                    r.status, r.discrepancy_type, r.capa_number, r.photo_path IS NOT NULL AS has_photo,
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
        hold_capa=lst("r.status = 'hold_capa'"),
        hold_second_party=lst("r.status = 'hold_second_party'"),
        hold_certificate=lst("r.status = 'hold_certificate'"),
        needs_attention=lst("r.status IN ('needs_confirmation', 'in_progress')"),
        discrepancies=lst("r.status = 'discrepancy'"),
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
           "slip": None, "last_receipt": None}
    spec = match = None

    if part:
        spec, match, candidates = find_spec(part, chosen)
        out["spec"], out["match"] = spec, match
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
        upload = files.get("packing_slip")
        if upload and upload.filename:
            slip_id = save_slip(upload, po)
        else:
            slip = latest_slip(po)
            if not slip:
                raise ValueError(f"Upload the packing slip - there is none on file for PO {po}")
            slip_id = slip["id"]

        cur = db.execute(
            """INSERT INTO receipts (user_id, po_number, part_number, lot_number, physical_qty, expiration_date,
                   manufacture_date, sterile, damaged, handling_ok, label_desc_ok, label_other_ok,
                   slip_qty_ordered, slip_qty_shipped, notes, packing_slip_id, vendor_id, buyer_id,
                   chosen_item_number)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (current_user()["id"], po, part, (data.get("lot_number") or "").strip().upper() or None, physical,
             exp, dom, sterile, int(bool(data.get("damaged"))),
             int(bool(data.get("handling_ok"))), int(bool(data.get("label_desc_ok"))),
             int(bool(data.get("label_other_ok"))),
             to_int(data.get("slip_qty_ordered")), to_int(data.get("slip_qty_shipped")),
             (data.get("notes") or "").strip() or None, slip_id,
             to_int(data.get("vendor_id")), to_int(data.get("buyer_id")),
             (data.get("chosen_item_number") or "").strip() or None))
        rid = cur.lastrowid

        photo_path, photo_hash = save_photo(files.get("photo"), "receipts", rid)
        photo = read_saved(photo_path, "label") if photo_path else None
        cert_path = save_pdf(files.get("certificate"), "receipts", str(rid))
        db.execute("""UPDATE receipts SET photo_path = ?, photo_hash = ?, photo_text = ?, photo_fields = ?,
                      cert_upload_path = ? WHERE id = ?""",
                   (photo_path, photo_hash, photo and photo.get("text"),
                    json.dumps({k: v for k, v in (photo or {}).items() if k != "text"}), cert_path, rid))
        db.commit()
    except ValueError as e:
        db.rollback()
        return jsonify(error=str(e)), 400

    evaluate(rid)
    return jsonify(receipt_payload(rid)), 201


def _update(receipt_id, sql, args):
    db = get_db()
    if not db.execute("SELECT 1 FROM receipts WHERE id = ?", (receipt_id,)).fetchone():
        return jsonify(error="Not found"), 404
    db.execute(sql, args)
    db.commit()
    evaluate(receipt_id)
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
    return _update(receipt_id, "UPDATE receipts SET confirmations = ? WHERE id = ?", (json.dumps(conf), receipt_id))


@receipts.post("/<int:receipt_id>/capa")
@login_required
def set_capa(receipt_id):
    capa = ((request.get_json(silent=True) or {}).get("capa_number") or "").strip()
    if not capa:
        return jsonify(error="Enter the CAPA number"), 400
    return _update(receipt_id, "UPDATE receipts SET capa_number = ? WHERE id = ?", (capa, receipt_id))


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
    return _update(receipt_id, "UPDATE receipts SET cert_upload_path = ?, confirmations = ? WHERE id = ?",
                   (path, json.dumps(conf), receipt_id))


def recheck_waiting_for_cert(part, lot):
    """After a certificate is added to the library, re-check inspections waiting for that lot."""
    rows = get_db().execute(
        """SELECT id, lot_number FROM receipts WHERE status IN ('hold_certificate', 'hold_capa', 'needs_confirmation')
           AND lot_number IS NOT NULL""").fetchall()
    ids = [r["id"] for r in rows if norm(r["lot_number"]) == norm(lot)]
    for rid in ids:
        evaluate(rid)
    return len(ids)


@receipts.post("/<int:receipt_id>/rerun")
@login_required
def rerun(receipt_id):
    return _update(receipt_id, "SELECT 1", ())
