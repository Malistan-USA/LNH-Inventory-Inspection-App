"""Sign-in. Inspectors pick their name; admins also enter a PIN.

The signed-in user is kept in Flask's `session` (a signed browser cookie).
Use the decorators on API functions:
    @login_required  -> any signed-in user
    @admin_required  -> admins only (spec library changes)
"""
from functools import wraps

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

auth = Blueprint("auth", __name__)


def current_user():
    if "user" not in g:
        uid = session.get("user_id")
        row = get_db().execute("SELECT id, name, role FROM users WHERE id = ?", (uid,)).fetchone() if uid else None
        g.user = dict(row) if row else None
    return g.user


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            return jsonify(error="Please sign in"), 401
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify(error="Please sign in"), 401
        if user["role"] != "admin":
            return jsonify(error="Only an admin can do this"), 403
        return fn(*args, **kwargs)
    return wrapper


@auth.get("/users-list")
def users_list():
    """Names for the sign-in screen (no PINs)."""
    rows = get_db().execute("SELECT id, name, role FROM users ORDER BY name").fetchall()
    return jsonify([dict(r) for r in rows])


@auth.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    row = get_db().execute("SELECT * FROM users WHERE id = ?", (data.get("user_id"),)).fetchone()
    if not row:
        return jsonify(error="Unknown user"), 400
    if row["role"] == "admin":
        if not row["pin_hash"] or not check_password_hash(row["pin_hash"], str(data.get("pin", ""))):
            return jsonify(error="Wrong PIN"), 401
    session.clear()
    session["user_id"] = row["id"]
    return jsonify(id=row["id"], name=row["name"], role=row["role"])


@auth.post("/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@auth.get("/me")
def me():
    return jsonify(current_user())


# ---------------------------------------------------------------- user management (admin)

@auth.get("/users")
@admin_required
def list_users():
    rows = get_db().execute(
        """SELECT u.id, u.name, u.role, (SELECT COUNT(*) FROM receipts r WHERE r.user_id = u.id) AS inspections
           FROM users u ORDER BY u.role, u.name""").fetchall()
    return jsonify([dict(r) for r in rows])


@auth.post("/users")
@admin_required
def add_user():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    role = data.get("role") if data.get("role") in ("inspector", "admin") else "inspector"
    pin = str(data.get("pin") or "").strip()
    if not name:
        return jsonify(error="Name is required"), 400
    if role == "admin" and len(pin) < 4:
        return jsonify(error="Admins need a PIN of at least 4 digits"), 400
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE name = ? COLLATE NOCASE", (name,)).fetchone():
        return jsonify(error=f"'{name}' already exists"), 409
    db.execute("INSERT INTO users (name, role, pin_hash) VALUES (?, ?, ?)",
               (name, role, generate_password_hash(pin) if role == "admin" else None))
    db.commit()
    return jsonify(ok=True), 201


@auth.delete("/users/<int:user_id>")
@admin_required
def delete_user(user_id):
    db = get_db()
    if user_id == current_user()["id"]:
        return jsonify(error="You can't remove yourself"), 400
    if db.execute("SELECT COUNT(*) FROM receipts WHERE user_id = ?", (user_id,)).fetchone()[0]:
        return jsonify(error="This person has inspections on record, so they are kept for history"), 409
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    return jsonify(ok=True)
