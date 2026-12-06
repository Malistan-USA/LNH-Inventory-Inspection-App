"""Certificate library API (certificates are stored per part # + lot #).

GET    /api/certificates           list (?q= part or lot)
POST   /api/certificates           upload a certificate directly (multipart: data JSON + pdf)
GET    /api/certificates/<id>/pdf  the PDF
DELETE /api/certificates/<id>      remove (admin)
"""
import json
import sqlite3

from flask import Blueprint, jsonify, request, send_file

from .auth import admin_required, current_user, login_required
from .db import get_db, rows_to_dicts
from .files import absolute, save_pdf
from .pdftext import extract_text
from .receipts import recheck_waiting_for_cert

certs = Blueprint("certs", __name__)


@certs.get("")
def list_certs():
    q = (request.args.get("q") or "").strip()
    sql = """SELECT c.id, c.part_number, c.lot_number, c.cert_type, c.source, c.uploaded_at,
                    c.raw_text IS NOT NULL AND c.raw_text != '' AS has_text,
                    s.item_number, s.revision, u.name AS uploaded_by,
                    (SELECT COUNT(*) FROM receipts r WHERE r.certificate_id = c.id) AS times_used
             FROM certificates c LEFT JOIN specifications s ON s.id = c.spec_id
             LEFT JOIN users u ON u.id = c.uploaded_by"""
    args = []
    if q:
        sql += " WHERE c.part_number LIKE ? OR c.lot_number LIKE ? OR s.item_number LIKE ?"
        args = [f"%{q}%"] * 3
    sql += " ORDER BY c.uploaded_at DESC, c.id DESC LIMIT 500"
    return jsonify(rows_to_dicts(get_db().execute(sql, args)))


@certs.post("")
@login_required
def upload_cert():
    data = json.loads(request.form.get("data") or "{}")
    part = (data.get("part_number") or "").strip().upper()
    lot = (data.get("lot_number") or "").strip().upper()
    if not part or not lot:
        return jsonify(error="Part number and lot number are required"), 400
    db = get_db()
    if db.execute("SELECT 1 FROM certificates WHERE part_number = ? COLLATE NOCASE AND lot_number = ? COLLATE NOCASE",
                  (part, lot)).fetchone():
        return jsonify(error=f"A certificate for {part} lot {lot} is already on file"), 409
    try:
        path = save_pdf(request.files.get("pdf"), "certificates", part, lot)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not path:
        return jsonify(error="Choose the certificate PDF"), 400
    text, _ = extract_text(absolute(path))
    try:
        cur = db.execute(
            """INSERT INTO certificates (part_number, lot_number, cert_type, pdf_path, raw_text, source, uploaded_by)
               VALUES (?, ?, ?, ?, ?, 'library upload', ?)""",
            (part, lot, (data.get("cert_type") or "").strip() or None, path, text, current_user()["id"]))
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error=f"A certificate for {part} lot {lot} is already on file"), 409
    # Inspections that were waiting for this lot's certificate are checked again right away
    rechecked = recheck_waiting_for_cert(part, lot)
    return jsonify(id=cur.lastrowid, rechecked=rechecked), 201


@certs.get("/<int:cert_id>/pdf")
def cert_pdf(cert_id):
    row = get_db().execute("SELECT pdf_path FROM certificates WHERE id = ?", (cert_id,)).fetchone()
    if not row or not row["pdf_path"] or not absolute(row["pdf_path"]).is_file():
        return jsonify(error="PDF not found"), 404
    return send_file(absolute(row["pdf_path"]), mimetype="application/pdf")


@certs.delete("/<int:cert_id>")
@admin_required
def delete_cert(cert_id):
    db = get_db()
    db.execute("UPDATE receipts SET certificate_id = NULL WHERE certificate_id = ?", (cert_id,))
    db.execute("DELETE FROM certificates WHERE id = ?", (cert_id,))
    db.commit()
    return jsonify(ok=True)
