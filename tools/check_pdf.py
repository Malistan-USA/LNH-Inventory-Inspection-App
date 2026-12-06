"""Check what kind of PDF a document is, so we know how the app can read it.

Usage:
    python tools/check_pdf.py samples/my-spec.pdf
    python tools/check_pdf.py samples/            (every PDF in a folder)

It prints, for each PDF:
  1. FORM FIELDS  - fillable form (best case: values can be read exactly)
  2. TEXT         - text-based PDF (good: words can be searched and parsed)
  3. SCANNED      - only pictures of pages (needs OCR to read)

Nothing is sent anywhere; it only reads the file on this computer.
"""
import sys
from pathlib import Path

import pdfplumber
from pypdf import PdfReader


def check(path: Path):
    print("=" * 70)
    print(f"FILE: {path.name}")

    # 1. Fillable form fields (checkboxes, text boxes)
    reader = PdfReader(str(path))
    fields = reader.get_fields() or {}
    filled = {k: v.get("/V") for k, v in fields.items() if v.get("/V") not in (None, "", "/Off")}
    print(f"Pages: {len(reader.pages)}")
    print(f"Form fields: {len(fields)} total, {len(filled)} filled in")
    for name, value in list(filled.items())[:40]:
        print(f"    {name!r:45} = {value!r}")

    # 2. Selectable text, page by page
    total_chars = 0
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ""
            images = len(page.images)
            total_chars += len(text.strip())
            print(f"--- page {i}: {len(text.strip())} text characters, {images} image(s)")
            for line in text.splitlines()[:25]:
                print(f"    | {line}")

    # Verdict
    if fields:
        verdict = "FORM FIELDS - the app can read values exactly"
    elif total_chars > 50:
        verdict = "TEXT - the app can search and parse the text"
    else:
        verdict = "SCANNED - no text inside; the app would need OCR"
    print(f"\n>>> RESULT: {verdict}\n")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    target = Path(sys.argv[1])
    pdfs = sorted(target.glob("*.pdf")) if target.is_dir() else [target]
    if not pdfs:
        print(f"No PDF files found in {target}")
    for p in pdfs:
        try:
            check(p)
        except Exception as e:  # damaged or password-protected PDF
            print(f"Could not read {p.name}: {e}\n")


if __name__ == "__main__":
    main()
