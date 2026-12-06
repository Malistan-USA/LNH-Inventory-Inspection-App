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
from .config import MIN_PDF_TEXT_CHARS
from .checks import run_checks
from .db import get_db, rows_to_dicts
from .files import absolute, save_pdf
from .pdftext import extract_text, find_quantities
from .photos import save_photo
from .reports import certificate_request, discrepancy_report, email_draft, final_report

receipts = Blueprint("receipts", __name__)


# ------------------------------------------------------------------ helpers

def find_spec_for_part(part):
    """Current spec whose approved part list matches this part # (exact, or prefix when allowed)."""
    part_u = (part or "").strip().upper()
    if not part_u:
        return None, None
    rows = get_db().execute(
        """SELECT s.id AS spec_id, p.mfr_part_number, p.match_prefix, p.manufacturer
           FROM spec_approved_parts p JOIN specifications s ON s.id = p.spec_id
           WHERE s.status = 'current'
           ORDER BY LENGTH(p.mfr_part_number) DESC""").fetchall()
    for r in rows:
        approved = r["mfr_part_number"].upper()
        if part_u == approved or (r["match_prefix"] and part_u.startswith(approved)):
            return load_spec(r["spec_id"]), {"mfr_part_number": r["mfr_part_number"],
                                             "manufacturer": r["manufacturer"],
                                             "exact": part_u == approved}
    return None, None


def load_spec(spec_id):
    if not spec_id:
        return None
    row = get_db().execute("SELECT * FROM specifications WHERE id = ?", (spec_id,)).fetchone()
    if not row:
        return None
    spec = dict(row)
    spec["cert_required_phrases"] = json.loads(spec["cert_required_phrases"] or "[]")
    return spec


def latest_slip(po):
    row = get_db().execute("SELECT * FROM packing_slips WHERE po_number = ? ORDER BY id DESC LIMIT 1",
                           (po,)).fetchone()
    return dict(row) if row else None


def cert_on_file(part, lot, approved_part=None):
    if not lot:
        return None
    parts = [p for p in {part, approved_part} if p]
    q = f"""SELECT * FROM certificates WHERE lot_number = ? COLLATE NOCASE
            AND part_number COLLATE NOCASE IN ({','.join('?' * len(parts))})"""
    row = get_db().execute(q, (lot, *parts)).fetchone()
    return dict(row) if row else None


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
    spec, match = find_spec_for_part(rec["part_number"])
    slip = db.execute("SELECT * FROM packing_slips WHERE id = ?", (rec["packing_slip_id"],)).fetchone() \
        if rec["packing_slip_id"] else None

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
    if not cert:
        found = cert_on_file(rec["part_number"], rec["lot_number"], match and match["mfr_part_number"])
        if found and found.get("source") != own_tag:
            cert = found

    # A certificate someone uploaded straight into the library hasn't been checked against the spec yet:
    # check its text like a new upload, and link it to this inspection only if it passes.
    lib_cert = None
    if cert and cert.get("source") == "library upload":
        lib_cert, cert = cert, None

    cert_text = cert_has_text = None
    if lib_cert:
        cert_text = lib_cert.get("raw_text") or ""
        cert_has_text = len(cert_text.strip()) >= MIN_PDF_TEXT_CHARS
    elif not cert and rec["cert_upload_path"]:
        cert_text, cert_has_text = extract_text(absolute(rec["cert_upload_path"]))

    rec["spec_id"] = spec["id"] if spec else None
    prev = previous_receipt(rec)
    results, status, dtype = run_checks({
        "receipt": rec, "spec": spec, "match": match, "slip": dict(slip) if slip else None,
        "cert_on_file": cert, "cert_upload_text": cert_text, "cert_upload_has_text": cert_has_text,
        "previous_photo_hash": prev and prev["photo_hash"],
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
            cert_id = db.execute(
                """INSERT INTO certificates
                   (part_number, lot_number, cert_type, spec_id, pdf_path, raw_text, source, uploaded_by)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                ((match and match["mfr_part_number"]) or rec["part_number"], rec["lot_number"],
                 "/".join(t for k, t in (("cert_coa", "CoA"), ("cert_coc", "CoC")) if spec and spec.get(k)) or None,
                 spec and spec["id"], rec["cert_upload_path"], cert_text, own_tag, rec["user_id"])).lastrowid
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
    rec["spec"] = spec and {k: spec[k] for k in ("id", "item_number", "revision", "status", "category",
                                                 "item_description", "aql", "special_packaging", "pdf_path")}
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
    for k in ("photo_hash",):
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
    """Everything the app already knows, shown while the inspector types."""
    part = (request.args.get("part") or "").strip()
    lot = (request.args.get("lot") or "").strip()
    po = (request.args.get("po") or "").strip()
    out = {"spec": None, "match": None, "certificate": None, "slip": None, "last_receipt": None}

    if part:
        spec, match = find_spec_for_part(part)
        if spec:
            out["spec"] = spec
            out["match"] = match
            parts = rows_to_dicts(get_db().execute(
                "SELECT manufacturer, mfr_part_number, package_size FROM spec_approved_parts WHERE spec_id = ?",
                (spec["id"],)))
            out["spec"]["approved_parts"] = parts
        last = get_db().execute(
            """SELECT r.id, r.created_at, r.status, r.lot_number, r.vendor_id, r.buyer_id,
                      r.photo_path IS NOT NULL AS has_photo, v.name AS vendor_name, b.name AS buyer_name
               FROM receipts r LEFT JOIN vendors v ON v.id = r.vendor_id LEFT JOIN buyers b ON b.id = r.buyer_id
               WHERE r.part_number = ? COLLATE NOCASE
               ORDER BY r.status = 'passed' AND r.photo_path IS NOT NULL DESC, r.id DESC LIMIT 1""", (part,)).fetchone()
        out["last_receipt"] = dict(last) if last else None
        if lot:
            cert = cert_on_file(part, lot, match and match["mfr_part_number"])
            if cert:
                cert.pop("raw_text", None)
                out["certificate"] = cert

    if po:
        slip = latest_slip(po)
        if slip:
            candidates = [part, out["match"] and out["match"]["mfr_part_number"],
                          out["spec"] and out["spec"]["item_number"]]
            ordered, shipped = find_quantities(slip["raw_text"], candidates) if part else (None, None)
            out["slip"] = {"id": slip["id"], "uploaded_at": slip["uploaded_at"], "has_text": bool(slip["has_text"]),
                           "qty_ordered": ordered, "qty_shipped": shipped}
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

        # Packing slip: new upload, or the one already on file for this PO
        slip_id = None
        upload = files.get("packing_slip")
        if upload and upload.filename:
            path = save_pdf(upload, "packing_slips", po)
            text, has_text = extract_text(absolute(path))
            slip_id = db.execute(
                "INSERT INTO packing_slips (po_number, pdf_path, raw_text, has_text, uploaded_by) VALUES (?, ?, ?, ?, ?)",
                (po, path, text, int(has_text), current_user()["id"])).lastrowid
        else:
            slip = latest_slip(po)
            if not slip:
                raise ValueError(f"Upload the packing slip - there is none on file for PO {po}")
            slip_id = slip["id"]

        cur = db.execute(
            """INSERT INTO receipts (user_id, po_number, part_number, lot_number, physical_qty, expiration_date,
                   manufacture_date, sterile, damaged, handling_ok, label_desc_ok, label_other_ok,
                   slip_qty_ordered, slip_qty_shipped, notes, packing_slip_id, vendor_id, buyer_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (current_user()["id"], po, part, (data.get("lot_number") or "").strip().upper() or None, physical,
             exp, dom, sterile, int(bool(data.get("damaged"))),
             int(bool(data.get("handling_ok"))), int(bool(data.get("label_desc_ok"))),
             int(bool(data.get("label_other_ok"))),
             to_int(data.get("slip_qty_ordered")), to_int(data.get("slip_qty_shipped")),
             (data.get("notes") or "").strip() or None, slip_id,
             to_int(data.get("vendor_id")), to_int(data.get("buyer_id"))))
        rid = cur.lastrowid

        photo_path, photo_hash = save_photo(files.get("photo"), "receipts", rid)
        cert_path = save_pdf(files.get("certificate"), "receipts", str(rid))
        db.execute("UPDATE receipts SET photo_path = ?, photo_hash = ?, cert_upload_path = ? WHERE id = ?",
                   (photo_path, photo_hash, cert_path, rid))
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
        """SELECT id FROM receipts WHERE status IN ('hold_certificate', 'hold_capa')
           AND lot_number = ? COLLATE NOCASE""", (lot,)).fetchall()
    for r in rows:
        evaluate(r["id"])
    return len(rows)


@receipts.post("/<int:receipt_id>/rerun")
@login_required
def rerun(receipt_id):
    return _update(receipt_id, "SELECT 1", ())
