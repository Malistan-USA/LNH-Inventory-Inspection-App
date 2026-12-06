"""Creates the Flask app.

Python side  = the "brain": database, PDF reading, photo comparison, checks.
JavaScript side (web/) = the screens: it calls the Python side through /api/... URLs
and gets JSON back.
"""
from pathlib import Path

from flask import Flask, send_from_directory

from .api import api
from .db import close_db, init_db

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / "data"


def create_app():
    app = Flask(__name__, static_folder=None)
    app.config["DATA_DIR"] = DATA_DIR
    app.config["DB_PATH"] = DATA_DIR / "inspection.db"
    DATA_DIR.mkdir(exist_ok=True)

    # Create the tables on first start (safe to run every time)
    init_db(app.config["DB_PATH"])
    app.teardown_appcontext(close_db)

    # All JSON endpoints live under /api (see server/api.py)
    app.register_blueprint(api, url_prefix="/api")

    # Everything else is the JavaScript front end in web/
    @app.get("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/<path:filename>")
    def web_files(filename):
        return send_from_directory(WEB_DIR, filename)

    return app
