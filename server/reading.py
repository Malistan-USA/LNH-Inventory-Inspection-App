"""Reading documents as soon as they are chosen in a form, so the form can fill itself in.

GET  /api/read/engine          which reader is on: {"engine": "local" | "claude"}
POST /api/read/<kind>          multipart: file (+ optional part, lot, po)  ->  the fields read
                               kind = spec (admins) | slip | cert | label (the item photo)

Reading a scan takes a while (about 10-15 s per page with the local reader), so the result is kept
in the document_cache table by the file's fingerprint: when the same file is uploaded again
with "Run checks", it is not read a second time.
"""
import json
import tempfile
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request

from . import vision
from .auth import current_user, login_required
from .db import get_db
from .extract import KINDS, fuzzy, read
from .files import absolute
from .matching import (cert_on_file, certs_for_lot_other_part, find_spec, known_parts, label_findings,
                       slip_line)

reading = Blueprint("reading", __name__)


class DbCache:
    """get/put for extract.read(): results stored as JSON in the document_cache table."""
    def get(self, key):
        row = get_db().execute("SELECT value FROM document_cache WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key, value):
        db = get_db()
        db.execute("INSERT OR REPLACE INTO document_cache (key, value) VALUES (?, ?)", (key, json.dumps(value)))
        db.commit()


def read_file(path, kind):
    """Read a file that is already saved (absolute path)."""
    return read(path, kind, known_parts(), DbCache())


def read_saved(rel_path, kind):
    return read_file(absolute(rel_path), kind) if rel_path else None


def read_upload(upload, kind):
    """Read a file straight from the form, without keeping it."""
    tmp_dir = Path(current_app.config["DATA_DIR"]) / "tmp"
    tmp_dir.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=tmp_dir, delete=False) as tmp:
        upload.save(tmp)
        path = Path(tmp.name)
    try:
        return read_file(path, kind)
    finally:
        path.unlink(missing_ok=True)


@reading.get("/engine")
def engine():
    return jsonify(engine="claude" if vision.enabled() else "local")


@reading.post("/<kind>")
@login_required
def read_document(kind):
    if kind not in KINDS:
        return jsonify(error="Unknown document type"), 404
    if kind == "spec" and current_user()["role"] != "admin":
        return jsonify(error="Only an admin can add specifications"), 403
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify(error="Choose a file"), 400
    try:
        result = read_upload(upload, kind)
    except Exception as e:                         # unreadable / damaged file
        current_app.logger.exception("reading %s failed", kind)
        return jsonify(error=f"The file could not be read: {e}"), 400

    part = (request.form.get("part") or "").strip()
    lot = (request.form.get("lot") or "").strip()

    if kind == "slip":
        candidates = [part]
        if part:
            spec, match, _ = find_spec(part)
            if spec:
                candidates += [spec["item_number"], match.get("mfr_part_number")]
        result["matched_line"] = slip_line(result, candidates) if part else None

    elif kind == "label":
        # Which spec is this? The typed part # first, then what the photo shows.
        for p in (part, result.get("part_number"), result.get("lnh_item_number")):
            spec, match, candidates = find_spec(p) if p else (None, None, [])
            if spec:
                result["spec"] = {"id": spec["id"], "item_number": spec["item_number"], "revision": spec["revision"],
                                  "item_description": spec["item_description"],
                                  "approved_parts": spec["approved_parts"], "match": match}
                result["label_checks"] = label_findings(spec, result, result.get("text"))
                break

    elif kind == "cert":
        p = part or result.get("part_number")
        spec, match, _ = find_spec(p) if p else (None, None, [])
        names = [p, spec and spec["item_number"], match and match.get("mfr_part_number")]
        the_lot = lot or result.get("lot_number")
        on_file = cert_on_file(the_lot, names) if the_lot else None
        result["spec"] = spec and {"id": spec["id"], "item_number": spec["item_number"], "revision": spec["revision"]}
        result["on_file"] = on_file and {"id": on_file["id"], "uploaded_at": on_file["uploaded_at"]}
        result["other_part_same_lot"] = certs_for_lot_other_part(the_lot, names) if the_lot else []
        if part and result.get("part_number") and spec and not any(
                n and _key(n) == _key(result["part_number"]) for n in names):
            result["warnings"].append(f"The certificate shows part {result['part_number']}, not {part}.")
        if lot and result.get("lot_number") and _key(lot) != _key(result["lot_number"]):
            result["warnings"].append(f"The certificate shows lot {result['lot_number']}, not {lot}.")
    return jsonify(result)


def _key(v):
    return fuzzy(v)
