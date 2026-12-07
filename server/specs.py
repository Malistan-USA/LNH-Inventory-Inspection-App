"""Specification library API.

Everyone can read specs. Only admins can add, revise, edit, retire or delete.

GET    /api/specs                 list (filter: ?q=text&status=current|superseded|retired|all)
GET    /api/specs/<id>            one spec with approved parts and all its revisions
GET    /api/specs/<id>/pdf        the uploaded spec PDF
GET    /api/specs/lookup?part=X   the CURRENT spec(s) for part # or LNH item # X
POST   /api/specs                 add a spec, or a new revision of an existing item (admin)
PUT    /api/specs/<id>            fix/edit a spec revision (admin)
POST   /api/specs/<id>/retire     mark an item as no longer used (admin)
DELETE /api/specs/<id>            delete a revision that was never used (admin)
"""
import json
import sqlite3

from flask import Blueprint, jsonify, request, send_file

from .auth import admin_required, current_user
from .db import get_db, rows_to_dicts
from .extract import ITEM_TYPES, SPEC_BOOL, SPEC_TEXT
from .files import absolute, delete_file, save_pdf
from .matching import find_specs, spec_dict

specs = Blueprint("specs", __name__)

# Columns the form can set = exactly the fields of the Specification Sheet (keeps the SQL short and safe).
# The lists live in extract.py so the PDF reader and the form use the same names.
TEXT_FIELDS = SPEC_TEXT
BOOL_FIELDS = SPEC_BOOL
ALL_FIELDS = TEXT_FIELDS + BOOL_FIELDS + ["aql", "item_types", "cert_required", "revision_log"]


def clean(data):
    """Turn the form's JSON into values ready for the database."""
    out = {}
    for f in TEXT_FIELDS:
        v = data.get(f)
        out[f] = str(v).strip() if v not in (None, "") else None
    for f in BOOL_FIELDS:
        out[f] = 1 if data.get(f) in (True, 1, "1", "true", "on") else 0
    try:
        out["aql"] = float(data["aql"]) if data.get("aql") not in (None, "") else None
    except ValueError:
        raise ValueError("Index value (AQL) must be a number, e.g. 2.5")
    out["item_types"] = json.dumps([t for t in data.get("item_types") or [] if t in ITEM_TYPES])
    cr = data.get("cert_required")
    out["cert_required"] = 1 if cr in (True, 1, "1", "yes") else 0 if cr in (False, 0, "0", "no") else None
    log = []
    for e in data.get("revision_log") or []:
        e = {k: (str(e.get(k) or "").strip() or None) for k in ("revised_by", "effective_date", "cco_number", "rev", "summary")}
        if any(e.values()):
            log.append(e)
    out["revision_log"] = json.dumps(log)

    if not out["item_number"]:
        raise ValueError("Item number is required (e.g. 90-0001-01)")
    if not out["revision"]:
        raise ValueError("Revision is required (e.g. 10)")
    return out


def clean_parts(parts):
    rows = []
    for p in parts or []:
        mfr = (p.get("manufacturer") or "").strip()
        num = (p.get("mfr_part_number") or "").strip()
        if not mfr and not num:
            continue                      # empty row in the form
        if not mfr or not num:
            raise ValueError("Each approved part needs both a manufacturer and a part number")
        rows.append((mfr, (p.get("package_size") or "").strip() or None, num,
                     (p.get("revision_level") or "").strip() or None))
    return rows


def read_request():
    """Specs are sent as multipart form: field 'data' = JSON, field 'pdf' = file (optional)."""
    data = json.loads(request.form.get("data") or "{}")
    return data, request.files.get("pdf")


def spec_with_parts(spec_id):
    db = get_db()
    row = db.execute("SELECT * FROM specifications WHERE id = ?", (spec_id,)).fetchone()
    if not row:
        return None
    spec = spec_dict(row)
    spec["revisions"] = rows_to_dicts(db.execute(
        """SELECT id, revision, status, created_at FROM specifications WHERE item_number = ?
           ORDER BY created_at DESC, id DESC""", (spec["item_number"],)))
    spec["times_used"] = db.execute(
        "SELECT COUNT(*) FROM receipts WHERE spec_id = ?", (spec_id,)).fetchone()[0]
    return spec


def save_parts(db, spec_id, parts):
    db.execute("DELETE FROM spec_approved_parts WHERE spec_id = ?", (spec_id,))
    db.executemany(
        """INSERT INTO spec_approved_parts (spec_id, manufacturer, package_size, mfr_part_number, revision_level)
           VALUES (?, ?, ?, ?, ?)""",
        [(spec_id, *p) for p in parts])


# ---------------------------------------------------------------- read

@specs.get("")
def list_specs():
    q = (request.args.get("q") or "").strip()
    status = request.args.get("status", "current")
    sql = """SELECT s.id, s.item_number, s.revision, s.status, s.cert_required, s.item_description,
                    s.created_at, s.pdf_path IS NOT NULL AS has_pdf,
                    GROUP_CONCAT(p.manufacturer || ' ' || p.mfr_part_number, ', ') AS parts
             FROM specifications s
             LEFT JOIN spec_approved_parts p ON p.spec_id = s.id
             WHERE 1 = 1"""
    args = []
    if status != "all":
        sql += " AND s.status = ?"
        args.append(status)
    if q:
        sql += """ AND (s.item_number LIKE ? OR s.item_description LIKE ?
                   OR s.id IN (SELECT spec_id FROM spec_approved_parts
                               WHERE mfr_part_number LIKE ? OR manufacturer LIKE ?))"""
        args += [f"%{q}%"] * 4
    sql += " GROUP BY s.id ORDER BY s.item_number, s.created_at DESC"
    return jsonify(rows_to_dicts(get_db().execute(sql, args)))


@specs.get("/lookup")
def lookup():
    """The heart of automatic matching: which current spec(s) does this part number belong to?"""
    part = (request.args.get("part") or "").strip()
    if not part:
        return jsonify(error="part is required"), 400
    return jsonify(find_specs(part))


@specs.get("/<int:spec_id>")
def get_spec(spec_id):
    spec = spec_with_parts(spec_id)
    return jsonify(spec) if spec else (jsonify(error="Not found"), 404)


@specs.get("/<int:spec_id>/pdf")
def get_pdf(spec_id):
    row = get_db().execute("SELECT pdf_path FROM specifications WHERE id = ?", (spec_id,)).fetchone()
    if not row or not row["pdf_path"] or not absolute(row["pdf_path"]).is_file():
        return jsonify(error="No PDF uploaded for this spec"), 404
    return send_file(absolute(row["pdf_path"]), mimetype="application/pdf")


# ---------------------------------------------------------------- write (admin)

@specs.post("")
@admin_required
def create_spec():
    """New item, or new revision of an existing item (the old current one becomes 'superseded')."""
    data, pdf = read_request()
    db = get_db()
    try:
        values = clean(data)
        parts = clean_parts(data.get("approved_parts"))
        if _duplicate(values):
            return jsonify(error=f"{values['item_number']} revision {values['revision']} already exists"), 409
        pdf_path = save_pdf(pdf, "specs", values["item_number"], f"rev-{values['revision']}")
    except ValueError as e:
        return jsonify(error=str(e)), 400

    try:
        db.execute("""UPDATE specifications SET status = 'superseded'
                      WHERE item_number = ? AND status = 'current'""", (values["item_number"],))
        cols = list(values) + ["pdf_path", "created_by", "status"]
        cur = db.execute(
            f"INSERT INTO specifications ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            list(values.values()) + [pdf_path, current_user()["id"], "current"])
        save_parts(db, cur.lastrowid, parts)
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return jsonify(error=f"{values['item_number']} revision {values['revision']} already exists"), 409
    return jsonify(spec_with_parts(cur.lastrowid)), 201


@specs.put("/<int:spec_id>")
@admin_required
def update_spec(spec_id):
    db = get_db()
    old = db.execute("SELECT * FROM specifications WHERE id = ?", (spec_id,)).fetchone()
    if not old:
        return jsonify(error="Not found"), 404
    data, pdf = read_request()
    try:
        values = clean(data)
        parts = clean_parts(data.get("approved_parts"))
        if _duplicate(values, exclude_id=spec_id):
            return jsonify(error=f"{values['item_number']} revision {values['revision']} already exists"), 409
        new_pdf = save_pdf(pdf, "specs", values["item_number"], f"rev-{values['revision']}")
    except ValueError as e:
        return jsonify(error=str(e)), 400

    if new_pdf:
        values["pdf_path"] = new_pdf
    try:
        db.execute(f"UPDATE specifications SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?",
                   list(values.values()) + [spec_id])
        save_parts(db, spec_id, parts)
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return jsonify(error=f"{values['item_number']} revision {values['revision']} already exists"), 409
    if new_pdf and old["pdf_path"] and old["pdf_path"] != new_pdf:
        delete_file(old["pdf_path"])
    return jsonify(spec_with_parts(spec_id))


@specs.post("/<int:spec_id>/retire")
@admin_required
def retire_spec(spec_id):
    """The item is no longer used: every revision of it becomes 'retired' (kept for history)."""
    db = get_db()
    row = db.execute("SELECT item_number FROM specifications WHERE id = ?", (spec_id,)).fetchone()
    if not row:
        return jsonify(error="Not found"), 404
    db.execute("UPDATE specifications SET status = 'retired' WHERE item_number = ? AND status = 'current'",
               (row["item_number"],))
    db.commit()
    return jsonify(spec_with_parts(spec_id))


@specs.delete("/<int:spec_id>")
@admin_required
def delete_spec(spec_id):
    """Delete a revision that was never used by an inspection (e.g. entered by mistake)."""
    db = get_db()
    spec = db.execute("SELECT * FROM specifications WHERE id = ?", (spec_id,)).fetchone()
    if not spec:
        return jsonify(error="Not found"), 404
    used = db.execute("SELECT COUNT(*) FROM receipts WHERE spec_id = ?", (spec_id,)).fetchone()[0]
    used += db.execute("SELECT COUNT(*) FROM certificates WHERE spec_id = ?", (spec_id,)).fetchone()[0]
    if used:
        return jsonify(error="This revision was used by inspections or certificates, so it is kept "
                             "for history. Use Retire instead."), 409

    db.execute("DELETE FROM specifications WHERE id = ?", (spec_id,))
    # If we deleted the current revision, the newest remaining one becomes current again.
    if spec["status"] == "current":
        prev = db.execute("""SELECT id FROM specifications WHERE item_number = ?
                             ORDER BY created_at DESC, id DESC LIMIT 1""", (spec["item_number"],)).fetchone()
        if prev:
            db.execute("UPDATE specifications SET status = 'current' WHERE id = ?", (prev["id"],))
    db.commit()
    if spec["pdf_path"] and not _path_used(spec["pdf_path"]):
        delete_file(spec["pdf_path"])
    return jsonify(ok=True)


def _path_used(rel_path):
    return get_db().execute("SELECT 1 FROM specifications WHERE pdf_path = ?", (rel_path,)).fetchone() is not None


def _duplicate(values, exclude_id=None):
    return get_db().execute(
        "SELECT 1 FROM specifications WHERE item_number = ? AND revision = ? AND id IS NOT ?",
        (values["item_number"], values["revision"], exclude_id)).fetchone() is not None
