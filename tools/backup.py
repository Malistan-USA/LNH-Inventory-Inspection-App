"""Back up everything (database + uploaded PDFs and photos) into one zip file.

    python tools/backup.py                 -> backups/inspection-backup-YYYYMMDD-HHMM.zip
    python tools/backup.py /path/to/folder -> zip saved in that folder

Safe to run while the app is running (uses SQLite's online backup).
Restore: stop the app, unzip into the data folder, start the app.
"""
import os
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))


def main():
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"inspection-backup-{datetime.now():%Y%m%d-%H%M}.zip"

    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "inspection.db"
        src = sqlite3.connect(DATA_DIR / "inspection.db")
        dst = sqlite3.connect(snapshot)
        src.backup(dst)                        # consistent copy even while the app writes
        src.close(); dst.close()

        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snapshot, "inspection.db")
            for f in DATA_DIR.rglob("*"):
                if f.is_file() and f.name not in ("inspection.db", "inspection.db-journal", "secret_key"):
                    z.write(f, f.relative_to(DATA_DIR).as_posix())
    print(f"Backup written: {target} ({target.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
