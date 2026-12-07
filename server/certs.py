"""Certificate library API (certificates are stored per part # + lot #).

GET    /api/certificates           list (?q= part or lot)
POST   /api/certificates           upload a certificate directly (multipart: data JSON + pdf);
                                   part # and lot # are read from the PDF when not typed
GET    /api/certificates/<id>/pdf  the PDF
DELETE /api/certificates/<id>      remove (admin)
"""
import json
import sqlite3

from flask import Blueprint, jsonify, request, send_file

from .auth import admin_required, current_user, login_required
from .db import get_db, rows_to_dicts
from .files import absolute, delete_file, save_pdf
from .matching import find_spec
from .pdftext import norm
from .reading import read_saved
from .receipts import recheck_waiting_for_cert

certs = Blueprint("certs", __name__)


@certs.get("")
def list_certs():
    q = (request.args.get("q") or "").strip()
    sql = """SELECT c.id, c.part_number, c.lot_number, c.cert_type, c.source, c.uploaded_at,
                    c.raw_text IS NOT NULL AND c.raw_text != '' AS has_text,
                    json_extract(c.fields, '$.ocr') AS ocr,
                    s.item_number, s.revision, u.name AS uploaded_by,
                    (SELECT COUNT(*) FROM receipts r WHERE r.certificate_id = c.id) AS times_used
             FROM certificates c LEFT JOIN specifications s ON s.id = c.spec_id
             LEFT JOIN users u ON u.id = c.uploaded_by"""
    args = []
    if q:
        sql += " WHERE c.part_number LIKE ? OR c.lot_number LIKE ? OR s.item_number LIKE ? OR c.part_key LIKE ? OR c.lot_key LIKE ?"
        args = [f"%{q}%"] * 3 + [f"%{norm(q)}%"] * 2
    sql += " ORDER BY c.uploaded_at DESC, c.id DESC LIMIT 500"
    return jsonify(rows_to_dicts(get_db().execute(sql, args)))


@certs.post("")
@login_required
def upload_cert():
    """Part # and lot # are read from the certificate; typed values (if any) win."""
    data = json.loads(request.form.get("data") or "{}")
    db = get_db()
    try:
        path = save_pdf(request.files.get("pdf"), "certificates", "_new")
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not path:
        return jsonify(error="Choose the certificate PDF"), 400
    fields = read_saved(path, "cert")
    part = (data.get("part_number") or fields.get("part_number") or "").strip().upper()
    lot = (data.get("lot_number") or fields.get("lot_number") or "").strip().upper()
    if not part or not lot:
        delete_file(path)
        return jsonify(error="The part number and lot number could not be read from this certificate - type them in"), 400
    if db.execute("SELECT 1 FROM certificates WHERE part_key = ? AND lot_key = ?", (norm(part), norm(lot))).fetchone():
        delete_file(path)
        return jsonify(error=f"A certificate for {part} lot {lot} is already on file"), 409
    final = save_pdf_copy(path, "certificates", part, lot)
    spec, _, _ = find_spec(part)
    try:
        cur = db.execute(
            """INSERT INTO certificates (part_number, lot_number, part_key, lot_key, cert_type, spec_id, pdf_path,
                                         raw_text, fields, source, uploaded_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'library upload', ?)""",
            (part, lot, norm(part), norm(lot), (data.get("cert_type") or fields.get("cert_type") or "").strip() or None,
             spec and spec["id"], final, fields.get("text") or "",
             json.dumps({k: v for k, v in fields.items() if k != "text"}), current_user()["id"]))
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error=f"A certificate for {part} lot {lot} is already on file"), 409
    # Inspections that were waiting for this lot's certificate are checked again right away
    rechecked = recheck_waiting_for_cert(part, lot)
    return jsonify(id=cur.lastrowid, part_number=part, lot_number=lot, rechecked=rechecked), 201


def save_pdf_copy(rel_path, *folders):
    """Move a saved PDF into its final folder (data/certificates/<part>/<lot>/)."""
    from pathlib import Path

    from werkzeug.utils import secure_filename
    src = absolute(rel_path)
    dest_dir = absolute("").joinpath(*[secure_filename(f) or "_" for f in folders])
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    src.replace(dest)
    return Path(dest).relative_to(absolute("")).as_posix()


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
