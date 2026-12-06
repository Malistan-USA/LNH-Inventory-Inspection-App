"""Database connection helpers (Python's built-in sqlite3, nothing to install).

get_db()  -> connection for the current web request (opened once, closed automatically)
init_db() -> creates the tables from schema.sql if they don't exist yet
"""
import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 4     # bump when schema.sql changes in a way old databases can't use


def connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row          # rows behave like dicts: row["name"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path):
    conn = connect(db_path)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    has_tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    if has_tables and version < SCHEMA_VERSION:
        conn.close()
        raise SystemExit(
            f"\nThe database at {db_path} uses an older layout (version {version}).\n"
            "This is a prototype with sample data only: stop the app, delete the 'data' folder,\n"
            "then run 'python -m server.seed' and start again.\n")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.close()


def rows_to_dicts(rows):
    """sqlite3.Row objects -> plain dicts, so Flask can turn them into JSON."""
    return [dict(r) for r in rows]
