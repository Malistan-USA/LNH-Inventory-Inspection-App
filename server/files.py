"""Saving uploaded files into the data folder (the database stores only the path)."""
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename


def save_pdf(upload, *subfolders):
    """Save an uploaded PDF under data/<subfolders>/ and return its path relative to data/."""
    if not upload or not upload.filename:
        return None
    head = upload.stream.read(5)
    upload.stream.seek(0)
    if head != b"%PDF-":
        raise ValueError("The uploaded file is not a PDF")

    data_dir = Path(current_app.config["DATA_DIR"])
    folder = data_dir.joinpath(*[secure_filename(s) or "_" for s in subfolders])
    folder.mkdir(parents=True, exist_ok=True)
    name = secure_filename(upload.filename) or "document.pdf"
    target = folder / name
    upload.save(target)
    return target.relative_to(data_dir).as_posix()


def absolute(rel_path):
    return Path(current_app.config["DATA_DIR"]) / rel_path


def delete_file(rel_path):
    if rel_path:
        p = absolute(rel_path)
        if p.is_file():
            p.unlink()
