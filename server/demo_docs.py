"""Makes small FICTIONAL documents for the demo: text PDFs (packing slips, certificates) and photos.

The PDF writer is tiny on purpose: one page, plain text lines, a built-in font.
"""
import io
import random

from PIL import Image, ImageDraw


def text_pdf(lines):
    """Return bytes of a one-page PDF whose text can be selected and searched."""
    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    y, ops = 760, ["BT /F1 10 Tf"]
    for line in lines:
        size = 14 if line.isupper() and len(line) < 40 else 10
        ops.append(f"/F1 {size} Tf 1 0 0 1 50 {y} Tm ({esc(line)}) Tj")
        y -= 18 if size == 14 else 14
    ops.append("ET")
    content = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    pdf, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return pdf


def packing_slip(po, lines, vendor="SAMPLE MEDICAL DISTRIBUTOR"):
    """lines: list of (line_no, vendor_item, mfr_number, ordered, uom, shipped, description, cust_item)."""
    rows = ["PACKING SLIP", f"SHIPPED FROM: {vendor}", f"CUST P.O. NUMBER: {po}",
            "ORDER NUMBER: 900001  INVOICE NUMBER: 800001", "",
            "LN#  ITEM / MFG NUMBER          QTY ORD UOM SHIPPED DESCRIPTION              CUST ITEM #"]
    for ln, vitem, mfr, ordered, uom, shipped, desc, cust in lines:
        rows.append(f"{ln} * {vitem} & {mfr} {ordered} {uom} {shipped} {desc} {cust}")
    rows += ["", "SAMPLE DOCUMENT FOR DEMONSTRATION ONLY"]
    return text_pdf(rows)


def certificate(part, lot, tests, kind="CERTIFICATE OF ANALYSIS"):
    """tests: [(parameter, specification, result)]"""
    rows = [f"{p:<16}{spec:<16}{res}" for p, spec, res in tests]
    return text_pdf([kind, "SAMPLE MANUFACTURER", f"Product number: {part}", f"Lot number: {lot}", "",
                     f"{'TEST':<16}{'SPECIFICATION':<16}RESULT", *rows, "",
                     "Reviewed by: Q. Sample   Date: 2026-01-10",
                     "Product is sterilized per applicable standards.",
                     "SAMPLE DOCUMENT FOR DEMONSTRATION ONLY"])


def photo(variant, seed=0):
    """A fake 'product photo'. Same variant + different seed = same product, slightly different shot."""
    rnd = random.Random(seed)
    img = Image.new("RGB", (640, 480), (235, 238, 242))
    d = ImageDraw.Draw(img)
    dx, dy = rnd.randint(-6, 6), rnd.randint(-6, 6)
    if variant == "box":
        d.rectangle((150 + dx, 90 + dy, 490 + dx, 400 + dy), fill=(32, 84, 147))
        d.rectangle((180 + dx, 150 + dy, 460 + dx, 250 + dy), fill=(250, 250, 250))
        d.rectangle((200 + dx, 175 + dy, 420 + dx, 190 + dy), fill=(30, 30, 30))
        d.rectangle((200 + dx, 205 + dy, 360 + dx, 220 + dy), fill=(120, 190, 60))
    elif variant == "pouch":
        d.ellipse((140 + dx, 80 + dy, 500 + dx, 420 + dy), fill=(200, 60, 50))
        d.polygon([(320 + dx, 120 + dy), (430 + dx, 360 + dy), (210 + dx, 360 + dy)], fill=(255, 220, 90))
    else:
        d.rectangle((220 + dx, 60 + dy, 420 + dx, 430 + dy), fill=(90, 90, 90))
        d.rectangle((240 + dx, 100 + dy, 400 + dx, 160 + dy), fill=(240, 240, 240))
    for _ in range(400):                       # a little "camera noise"
        x, y = rnd.randrange(640), rnd.randrange(480)
        img.putpixel((x, y), tuple(min(255, c + rnd.randint(-20, 20)) for c in img.getpixel((x, y))))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()
