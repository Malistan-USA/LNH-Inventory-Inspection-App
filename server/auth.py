"""Accounts and sign-in.

Anyone can create an account (role: inspector) with their own email and password.
Admins add and remove users and can make someone an admin.
Passwords are stored only as salted hashes (werkzeug); reset links are one-time and expire.

The signed-in user is kept in Flask's `session` (a signed browser cookie).
Use the decorators on API functions:
    @login_required  -> any signed-in user
    @admin_required  -> admins only
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta
from functools import wraps

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from . import config
from .db import get_db
from .mailer import email_enabled, send_mail

auth = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- helpers

def current_user():
    if "user" not in g:
        uid = session.get("user_id")
        row = get_db().execute("SELECT id, name, email, role FROM users WHERE id = ? AND active = 1",
                               (uid,)).fetchone() if uid else None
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


def now():
    return datetime.now()


def ts(d):
    return d.strftime("%Y-%m-%d %H:%M:%S")


def check_password_rules(pw):
    if len(pw or "") < config.PASSWORD_MIN_LENGTH:
        return f"Password must be at least {config.PASSWORD_MIN_LENGTH} characters"
    if pw.isdigit() or pw.isalpha():
        return "Use both letters and numbers in the password"
    return None


def check_email(email):
    if not EMAIL_RE.match(email or ""):
        return "Enter a valid email address"
    domain = email.rsplit("@", 1)[1].lower()
    if config.ALLOWED_EMAIL_DOMAINS and domain not in config.ALLOWED_EMAIL_DOMAINS:
        return "Use your company email address (" + ", ".join("@" + d for d in config.ALLOWED_EMAIL_DOMAINS) + ")"
    return None


def make_reset_link(user_id, hours):
    """Create a one-time link. Only the token's hash is stored, so a copied database can't be used to reset."""
    token = secrets.token_urlsafe(32)
    db = get_db()
    db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ? AND used = 0", (user_id,))
    db.execute("INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
               (user_id, hashlib.sha256(token.encode()).hexdigest(), ts(now() + timedelta(hours=hours))))
    db.commit()
    base = config.BASE_URL or request.host_url.rstrip("/")
    return f"{base}/#/reset?token={token}"


def public_user(row):
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}


def admin_count(db):
    return db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1").fetchone()[0]


# ---------------------------------------------------------------- sign up / in / out

@auth.get("/me")
def me():
    return jsonify(current_user())


@auth.get("/options")
def options():
    """What the sign-in screen needs to know."""
    return jsonify(email_reset=email_enabled(), allowed_domains=config.ALLOWED_EMAIL_DOMAINS,
                   password_min=config.PASSWORD_MIN_LENGTH)


@auth.post("/signup")
def signup():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not name:
        return jsonify(error="Enter your name"), 400
    problem = check_email(email) or check_password_rules(password)
    if problem:
        return jsonify(error=problem), 400
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        return jsonify(error="An account with this email already exists. Sign in or reset your password."), 409
    # The very first account becomes the admin, so a fresh installation can be set up.
    role = "admin" if admin_count(db) == 0 else "inspector"
    cur = db.execute("INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                     (name, email, generate_password_hash(password), role))
    db.commit()
    session.clear()
    session["user_id"] = cur.lastrowid
    session.permanent = True
    return jsonify(id=cur.lastrowid, name=name, email=email, role=role), 201


@auth.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    wrong = jsonify(error="Wrong email or password"), 401
    if not row or not row["active"] or not row["password_hash"]:
        return wrong
    if row["locked_until"] and row["locked_until"] > ts(now()):
        return jsonify(error=f"Too many wrong passwords. Try again after {row['locked_until'][11:16]} "
                             "or reset your password."), 429
    if not check_password_hash(row["password_hash"], password):
        fails = row["failed_logins"] + 1
        locked = ts(now() + timedelta(minutes=config.LOCK_MINUTES)) if fails >= config.MAX_FAILED_LOGINS else None
        db.execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?",
                   (0 if locked else fails, locked, row["id"]))
        db.commit()
        return wrong
    db.execute("UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?", (row["id"],))
    db.commit()
    session.clear()
    session["user_id"] = row["id"]
    session.permanent = True
    return jsonify(public_user(row))


@auth.post("/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


# ---------------------------------------------------------------- passwords

@auth.post("/password")
@login_required
def change_password():
    data = request.get_json(silent=True) or {}
    db = get_db()
    row = db.execute("SELECT password_hash FROM users WHERE id = ?", (current_user()["id"],)).fetchone()
    if not check_password_hash(row["password_hash"] or "", data.get("current_password") or ""):
        return jsonify(error="Your current password is not correct"), 400
    problem = check_password_rules(data.get("new_password"))
    if problem:
        return jsonify(error=problem), 400
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
               (generate_password_hash(data["new_password"]), current_user()["id"]))
    db.commit()
    return jsonify(ok=True)


@auth.post("/profile")
@login_required
def update_profile():
    name = ((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not name:
        return jsonify(error="Enter your name"), 400
    db = get_db()
    db.execute("UPDATE users SET name = ? WHERE id = ?", (name, current_user()["id"]))
    db.commit()
    return jsonify(ok=True)


@auth.post("/forgot")
def forgot():
    """Email a reset link. The answer is the same whether or not the email exists (no account guessing)."""
    if not email_enabled():
        return jsonify(error="Password reset by email is not set up on this server. "
                             "Ask an admin to create a reset link for you on the Users page."), 400
    email = ((request.get_json(silent=True) or {}).get("email") or "").strip().lower()
    row = get_db().execute("SELECT id, name FROM users WHERE email = ? AND active = 1", (email,)).fetchone()
    if row:
        link = make_reset_link(row["id"], config.RESET_LINK_HOURS)
        try:
            send_mail(email, "Reset your Receiving Inspection password",
                      f"Hello {row['name']},\n\nOpen this link to choose a new password "
                      f"(valid {config.RESET_LINK_HOURS} hours, one use only):\n\n{link}\n\n"
                      "If you didn't ask for this, you can ignore this email.\n")
        except Exception:
            return jsonify(error="The email could not be sent. Ask an admin for a reset link."), 502
    return jsonify(message="If that email has an account, a reset link is on its way. Check your inbox.")


def _token_row(token):
    return get_db().execute(
        """SELECT pr.*, u.name, u.email FROM password_resets pr JOIN users u ON u.id = pr.user_id
           WHERE pr.token_hash = ? AND pr.used = 0 AND pr.expires_at > ? AND u.active = 1""",
        (hashlib.sha256((token or "").encode()).hexdigest(), ts(now()))).fetchone()


@auth.get("/reset")
def reset_info():
    row = _token_row(request.args.get("token"))
    if not row:
        return jsonify(error="This link is invalid, already used or expired. Ask for a new one."), 400
    return jsonify(name=row["name"], email=row["email"])


@auth.post("/reset")
def reset_password():
    data = request.get_json(silent=True) or {}
    row = _token_row(data.get("token"))
    if not row:
        return jsonify(error="This link is invalid, already used or expired. Ask for a new one."), 400
    problem = check_password_rules(data.get("password"))
    if problem:
        return jsonify(error=problem), 400
    db = get_db()
    db.execute("UPDATE users SET password_hash = ?, failed_logins = 0, locked_until = NULL WHERE id = ?",
               (generate_password_hash(data["password"]), row["user_id"]))
    db.execute("UPDATE password_resets SET used = 1 WHERE id = ?", (row["id"],))
    db.commit()
    session.clear()
    session["user_id"] = row["user_id"]
    session.permanent = True
    return jsonify(ok=True)


# ---------------------------------------------------------------- user management (admin)

@auth.get("/users")
@admin_required
def list_users():
    rows = get_db().execute(
        """SELECT u.id, u.name, u.email, u.role, u.active, u.created_at,
                  u.password_hash IS NOT NULL AS has_password,
                  (SELECT COUNT(*) FROM receipts r WHERE r.user_id = u.id) AS inspections
           FROM users u ORDER BY u.active DESC, u.role, u.name""").fetchall()
    return jsonify([dict(r) for r in rows])


@auth.post("/users")
@admin_required
def add_user():
    """Admin adds someone: they get a link to choose their own password."""
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    role = data.get("role") if data.get("role") in ("inspector", "admin") else "inspector"
    if not name:
        return jsonify(error="Name is required"), 400
    if not EMAIL_RE.match(email):
        return jsonify(error="Enter a valid email address"), 400
    db = get_db()
    existing = db.execute("SELECT id, active FROM users WHERE email = ?", (email,)).fetchone()
    if existing and existing["active"]:
        return jsonify(error=f"{email} already has an account"), 409
    if existing:      # a removed user comes back
        db.execute("UPDATE users SET name = ?, role = ?, active = 1 WHERE id = ?", (name, role, existing["id"]))
        uid = existing["id"]
    else:
        uid = db.execute("INSERT INTO users (name, email, role) VALUES (?, ?, ?)", (name, email, role)).lastrowid
    db.commit()
    return jsonify(invite(uid, name, email)), 201


def invite(uid, name, email):
    link = make_reset_link(uid, config.INVITE_LINK_DAYS * 24)
    sent = False
    if email_enabled():
        try:
            send_mail(email, "Your Receiving Inspection account",
                      f"Hello {name},\n\nAn account was created for you. Open this link to choose your password "
                      f"(valid {config.INVITE_LINK_DAYS} days):\n\n{link}\n")
            sent = True
        except Exception:
            pass
    return {"link": link, "emailed": sent}


@auth.post("/users/<int:user_id>/reset-link")
@admin_required
def admin_reset_link(user_id):
    row = get_db().execute("SELECT id, name, email FROM users WHERE id = ? AND active = 1", (user_id,)).fetchone()
    if not row:
        return jsonify(error="User not found"), 404
    return jsonify(invite(row["id"], row["name"], row["email"]))


@auth.post("/users/<int:user_id>/role")
@admin_required
def set_role(user_id):
    role = (request.get_json(silent=True) or {}).get("role")
    if role not in ("inspector", "admin"):
        return jsonify(error="Role must be inspector or admin"), 400
    db = get_db()
    if user_id == current_user()["id"] and role != "admin":
        return jsonify(error="You can't remove your own admin rights"), 400
    db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
    db.commit()
    return jsonify(ok=True)


@auth.delete("/users/<int:user_id>")
@admin_required
def remove_user(user_id):
    """Remove access. Users with inspections are deactivated (their name stays on old reports)."""
    db = get_db()
    if user_id == current_user()["id"]:
        return jsonify(error="You can't remove yourself"), 400
    row = db.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return jsonify(error="User not found"), 404
    used = db.execute("SELECT COUNT(*) FROM receipts WHERE user_id = ?", (user_id,)).fetchone()[0]
    used += db.execute("SELECT COUNT(*) FROM specifications WHERE created_by = ?", (user_id,)).fetchone()[0]
    used += db.execute("SELECT COUNT(*) FROM certificates WHERE uploaded_by = ?", (user_id,)).fetchone()[0]
    used += db.execute("SELECT COUNT(*) FROM packing_slips WHERE uploaded_by = ?", (user_id,)).fetchone()[0]
    if used:
        db.execute("UPDATE users SET active = 0, password_hash = NULL WHERE id = ?", (user_id,))
        db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ?", (user_id,))
        result = "deactivated"
    else:
        db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        result = "deleted"
    db.commit()
    return jsonify(ok=True, result=result)
