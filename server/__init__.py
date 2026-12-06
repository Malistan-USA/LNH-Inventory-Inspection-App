"""Creates the Flask app.

Python side  = the "brain": database, PDF reading, photo comparison, checks.
JavaScript side (web/) = the screens: it calls the Python side through /api/... URLs
and gets JSON back.
"""
import secrets
from pathlib import Path

from flask import Flask, send_from_directory

from .api import api
from .auth import auth
from .certs import certs
from .db import close_db, init_db
from .receipts import receipts
from .specs import specs

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / "data"


def secret_key():
    """Random key that signs the sign-in cookie; created once and kept in data/."""
    key_file = DATA_DIR / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
    return key_file.read_text().strip()


def create_app():
    app = Flask(__name__, static_folder=None)
    DATA_DIR.mkdir(exist_ok=True)
    app.config.update(
        DATA_DIR=DATA_DIR,
        DB_PATH=DATA_DIR / "inspection.db",
        SECRET_KEY=secret_key(),
        MAX_CONTENT_LENGTH=50 * 1024 * 1024,     # 50 MB upload limit
    )

    # Create the tables on first start (safe to run every time)
    init_db(app.config["DB_PATH"])
    app.teardown_appcontext(close_db)

    # JSON endpoints, all under /api
    app.register_blueprint(auth, url_prefix="/api/auth")
    app.register_blueprint(specs, url_prefix="/api/specs")
    app.register_blueprint(receipts, url_prefix="/api/receipts")
    app.register_blueprint(certs, url_prefix="/api/certificates")
    app.register_blueprint(api, url_prefix="/api")

    # Everything else is the JavaScript front end in web/
    @app.get("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/<path:filename>")
    def web_files(filename):
        return send_from_directory(WEB_DIR, filename)

    return app
