"""Creates the Flask app.

Python side  = the "brain": database, PDF reading, photo comparison, checks.
JavaScript side (web/) = the screens: it calls the Python side through /api/... URLs
and gets JSON back.

Environment variables (all optional on your own PC, see DEPLOY.md for servers):
  DATA_DIR       where the database and uploaded files live (default: ./data)
  SECRET_KEY     signs the sign-in cookie (default: random key saved in DATA_DIR)
  COOKIE_SECURE  "1" when the app is served over HTTPS
  BEHIND_PROXY   "1" when a reverse proxy (nginx, IIS, a cloud load balancer) is in front
"""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from .api import api
from .auth import auth, current_user
from .certs import certs
from .chat import chat
from .db import close_db, init_db
from .procedures import procedures
from .reading import reading
from .receipts import receipts
from .specs import specs

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data")).resolve()


def secret_key():
    """Random key that signs the sign-in cookie; created once and kept in the data folder."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    key_file = DATA_DIR / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
    return key_file.read_text().strip()


def create_app():
    app = Flask(__name__, static_folder=None)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    app.config.update(
        DATA_DIR=DATA_DIR,
        DB_PATH=DATA_DIR / "inspection.db",
        SECRET_KEY=secret_key(),
        MAX_CONTENT_LENGTH=50 * 1024 * 1024,           # 50 MB upload limit
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),  # signed out after 12 hours
        SESSION_COOKIE_HTTPONLY=True,                   # JavaScript can't read the cookie
        SESSION_COOKIE_SAMESITE="Lax",                  # other websites can't post with it
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
    )
    if os.environ.get("BEHIND_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    # Create the tables on first start (safe to run every time)
    init_db(app.config["DB_PATH"])
    app.teardown_appcontext(close_db)

    # JSON endpoints, all under /api
    app.register_blueprint(auth, url_prefix="/api/auth")
    app.register_blueprint(specs, url_prefix="/api/specs")
    app.register_blueprint(receipts, url_prefix="/api/receipts")
    app.register_blueprint(certs, url_prefix="/api/certificates")
    app.register_blueprint(reading, url_prefix="/api/read")
    app.register_blueprint(api, url_prefix="/api")
    app.register_blueprint(procedures, url_prefix="/api/procedures")
    app.register_blueprint(chat, url_prefix="/api/chat")

    @app.before_request
    def sign_in_first():
        """Every API address needs a signed-in user, except signing in itself."""
        path = request.path
        if path.startswith("/api/") and not path.startswith("/api/auth/") and path != "/api/health" \
                and not current_user():
            return jsonify(error="Please sign in"), 401

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if resp.mimetype == "application/json":
            resp.headers.setdefault("Cache-Control", "no-store")
        else:
            # the browser must ask for the page/JS again each time, so an update is seen right away
            resp.headers.setdefault("Cache-Control", "no-cache")
        return resp

    # Everything else is the JavaScript front end in web/
    @app.get("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/<path:filename>")
    def web_files(filename):
        return send_from_directory(WEB_DIR, filename)

    return app
