"""Local OCR: reads scanned PDFs and photos on THIS computer (nothing is sent anywhere).

What it gives back for each page:
    lines       - every piece of text with its position: [text, confidence, x0, y0, x1, y1]
    checkboxes  - every small square box, whether it is ticked, and the text printed next to it

How it works (the steps, in order):
  1. Turn each PDF page into a picture (pypdfium2) at 200 dots per inch.
     A PDF that already contains real text (made by a computer) is read directly instead - faster and exact.
  2. Put the page upright. Scanners often save pages sideways (the packing slips do). Sideways text
     gives tall, thin text boxes, so if most boxes are tall we turn the page and read it again.
  3. Read the text with RapidOCR (a free OCR engine that runs offline).
  4. Find checkboxes with OpenCV: small squares on the page. A ticked box has ink in its middle,
     an empty one doesn't. The label is the text just to the right of the box.

Positions are in pixels at 200 dpi, top-left = (0, 0). The parsers in extract.py use them to find
"the value to the right of 'Lot #:'" or "the column under 'Qty Shipped'".
"""
import re
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

DPI = 200
SCALE = DPI / 72                 # PDF points -> pixels
MIN_TEXT_CHARS = 20              # fewer characters than this = treat the page as a scan
BOX_GLYPHS = "口□☐☑✓✔√[]|)( "   # what OCR sometimes reads a checkbox as

_engine = None
_lock = threading.Lock()         # one OCR at a time (it already uses every CPU core)


missing_reason = ""


def available():
    """True when the OCR packages are installed (they are big: a small server may run without them)."""
    global missing_reason
    try:
        import cv2, rapidocr_onnxruntime  # noqa: F401
        missing_reason = ""
        return True
    except Exception as e:               # not installed, or installed but broken
        missing_reason = f"{type(e).__name__}: {e}"
        return False


def _ocr_engine():
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR     # imported here: loading takes a second
        # max_side_len: don't shrink a 200-dpi page, or small print (like label notes) is lost
        _engine = RapidOCR(max_side_len=2600)
    return _engine


# ------------------------------------------------------------------ pages -> pictures

def is_pdf(path):
    with open(path, "rb") as f:
        return f.read(5) == b"%PDF-"


def page_images(path, max_pages=None):
    """Pictures of the pages (PDF) or the photo itself (JPG/PNG), as PIL images."""
    if not is_pdf(path):
        img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")   # phone photos: apply rotation
        img.thumbnail((2000, 2000))
        return [img]
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(path))
    count = len(pdf) if max_pages is None else min(len(pdf), max_pages)
    return [pdf[i].render(scale=SCALE).to_pil().convert("RGB") for i in range(count)]


def pdf_text_lines(path, max_pages=None):
    """Text-based PDFs: the words already inside the PDF, grouped into lines, in the same format as OCR.
    Returns None for a page with (almost) no text, so that page gets OCR instead."""
    import pdfplumber
    pages = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages[:max_pages]:
            words = page.extract_words(keep_blank_chars=False, use_text_flow=True)
            if sum(len(w["text"]) for w in words) < MIN_TEXT_CHARS:
                pages.append(None)
                continue
            lines, cur = [], None
            for w in words:
                box = [w["x0"] * SCALE, w["top"] * SCALE, w["x1"] * SCALE, w["bottom"] * SCALE]
                gap = cur and box[0] - cur[4]
                same_line = cur and abs(box[1] - cur[3]) < 4 and 0 <= gap < 2.5 * (box[3] - box[1])
                if same_line:
                    cur[0] += " " + w["text"]
                    cur[4], cur[5] = box[2], max(cur[5], box[3])
                else:
                    cur = [w["text"], 1.0, *box]
                    lines.append(cur)
            pages.append([[t, c, round(a), round(b), round(x), round(y)] for t, c, a, b, x, y in lines])
    return pages


# ------------------------------------------------------------------ OCR

def _run_ocr(arr, **kw):
    with _lock:
        result, _ = _ocr_engine()(arr, **kw)
    return result or []


def _to_lines(result):
    out = []
    for box, text, conf in result:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        out.append([text.strip(), round(float(conf), 3), round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))])
    return [x for x in out if x[0]]


def upright(img):
    """Turn a sideways or upside-down page so the text reads left to right. Returns (image, lines)."""
    arr = np.asarray(img)
    boxes = _run_ocr(arr, use_det=True, use_cls=False, use_rec=False)
    if boxes:
        b = np.array(boxes)
        w = np.linalg.norm(b[:, 1] - b[:, 0], axis=1)
        h = np.linalg.norm(b[:, 3] - b[:, 0], axis=1)
        if (h > 1.5 * w).mean() > 0.5:                     # mostly tall boxes -> page is sideways
            arr = np.ascontiguousarray(np.rot90(arr, 3))   # turn 90° clockwise
    lines = _to_lines(_run_ocr(arr, use_cls=False))
    if lines and np.mean([x[1] for x in lines]) < 0.8:     # gibberish -> it was upside down
        flipped = np.ascontiguousarray(np.rot90(arr, 2))
        lines2 = _to_lines(_run_ocr(flipped, use_cls=False))
        if lines2 and np.mean([x[1] for x in lines2]) > np.mean([x[1] for x in lines]):
            arr, lines = flipped, lines2
    return Image.fromarray(arr), lines


# ------------------------------------------------------------------ checkboxes

def find_checkboxes(img, lines):
    """Small squares on the page -> [{label, checked, x, y}]. The label is the text right of the box."""
    import cv2
    gray = np.asarray(img.convert("L"))
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

    squares = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if 12 <= w <= 40 and 12 <= h <= 40 and 0.8 <= w / h <= 1.25:
            approx = cv2.approxPolyDP(c, 0.08 * cv2.arcLength(c, True), True)
            if len(approx) == 4 and cv2.contourArea(c) > 0.6 * w * h:
                squares.append((x, y, w, h))
    squares.sort(key=lambda s: -s[2] * s[3])               # a box's outer and inner edge -> keep one
    boxes = []
    for s in squares:
        cx, cy = s[0] + s[2] / 2, s[1] + s[3] / 2
        if not any(abs(cx - b[0] - b[2] / 2) < 8 and abs(cy - b[1] - b[3] / 2) < 8 for b in boxes):
            boxes.append(s)

    out = []
    for x, y, w, h in boxes:
        # Ink in the middle of the box = ticked. Only the middle is used, so table lines
        # touching the box edge don't count. Ticked boxes measure ~0.3, empty ones ~0.0-0.1.
        m = max(4, int(w * 0.3))
        middle = ink[y + m:y + h - m, x + m:x + w - m]
        checked = middle.size > 0 and middle.mean() / 255 > 0.15
        cy = y + h / 2
        label, best = "", None
        for text, _, x0, y0, x1, y1 in lines:
            if not text.strip(BOX_GLYPHS):
                continue                     # OCR read the empty box itself as "口"
            # text that starts at the box (OCR sometimes includes the box) or just right of it,
            # on the same height; being off vertically counts more than being off sideways
            if x0 >= x - 0.6 * w and x0 - (x + w) < 4 * w and y0 - h / 2 <= cy <= y1 + h / 2:
                dist = abs(x0 - (x + w)) + 3 * abs((y0 + y1) / 2 - cy)
                if best is None or dist < best:
                    label, best = text, dist
        label = label.lstrip(BOX_GLYPHS).strip()
        label = re.sub(r"^[1lI|](?=[A-Z][a-z]|NO)", "", label)   # box edge read as "1": "1Drawing"
        out.append({"label": label, "checked": bool(checked), "x": x, "y": y, "size": w})
    out.sort(key=lambda b: (b["y"], b["x"]))
    return out


# ------------------------------------------------------------------ whole document

def read_file(path, max_pages=None, checkboxes=True):
    """Read a PDF or photo. Returns {"pages": [{width, height, lines, checkboxes, ocr}], "ocr": bool}."""
    path = Path(path)
    text_pages = pdf_text_lines(path, max_pages) if is_pdf(path) else [None]
    images = page_images(path, max_pages)
    can_ocr = available()
    pages = []
    for i, img in enumerate(images):
        lines = text_pages[i] if i < len(text_pages) else None
        used_ocr = lines is None
        if used_ocr and not can_ocr:
            lines = []                       # a scan, but no OCR on this server: nothing can be read
        elif used_ocr:
            img, lines = upright(img)
        pages.append({
            "width": img.width, "height": img.height, "lines": lines, "ocr": used_ocr,
            "checkboxes": find_checkboxes(img, lines) if checkboxes and can_ocr else [],
        })
    doc = {"pages": pages, "ocr": any(p["ocr"] for p in pages)}
    if doc["ocr"] and not can_ocr:
        doc["no_ocr"] = True
    return doc


def rows(page, tolerance=0.6):
    """Group a page's lines into rows (things printed side by side), top to bottom, left to right."""
    lines = sorted(page["lines"], key=lambda l: (l[3] + l[5]) / 2)
    out = []
    for line in lines:
        cy, h = (line[3] + line[5]) / 2, line[5] - line[3]
        if out:
            row = out[-1]
            rcy = sum((l[3] + l[5]) / 2 for l in row) / len(row)
            rh = max(l[5] - l[3] for l in row)
            if abs(cy - rcy) < tolerance * max(h, rh):
                row.append(line)
                continue
        out.append([line])
    return [sorted(r, key=lambda l: l[2]) for r in out]


def page_text(page):
    """Plain text of a page: one row per line, cells separated by two spaces."""
    return "\n".join("  ".join(l[0] for l in r) for r in rows(page))


def document_text(doc):
    return "\n\n".join(page_text(p) for p in doc["pages"])
