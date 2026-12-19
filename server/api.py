"""JSON API that the JavaScript front end calls with fetch()."""
import platform
import sqlite3
from datetime import datetime

from flask import Blueprint, abort, jsonify, request

from .auth import login_required
from .db import get_db, rows_to_dicts

api = Blueprint("api", __name__)

TABLES = ["users", "vendors", "buyers", "specifications", "spec_approved_parts",
          "certificates", "packing_slips", "receipts", "document_cache", "procedures", "receipt_steps", "receipt_events"]


@api.get("/health")
def health():
    """Proves the browser can talk to Python."""
    return jsonify(
        status="ok",
        message="Hello from the Python backend",
        python=platform.python_version(),
        time=datetime.now().isoformat(timespec="seconds"),
    )


@api.get("/db-status")
def db_status():
    """How many rows are in each table."""
    db = get_db()
    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
    return jsonify(counts)


# --- Contacts: vendors, buyers ---------------------------------------------
# Both tables are simple (name + email), so one set of functions serves
# both:  GET/POST /api/vendors and /api/buyers
CONTACT_TABLES = {"vendors": ["name", "email"], "buyers": ["name", "email"]}


def _check_table(table):
    if table not in CONTACT_TABLES:
        abort(404)


@api.get("/<table>")
def list_contacts(table):
    _check_table(table)
    rows = get_db().execute(f"SELECT * FROM {table} ORDER BY name").fetchall()
    return jsonify(rows_to_dicts(rows))


@api.post("/<table>")
@login_required
def add_contact(table):
    _check_table(table)
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify(error="Name is required"), 400

    cols = CONTACT_TABLES[table]
    values = [(data.get(c) or "").strip() or None for c in cols]
    db = get_db()
    try:
        cur = db.execute(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            values,
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error=f"'{name}' already exists"), 409

    row = db.execute(f"SELECT * FROM {table} WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201
