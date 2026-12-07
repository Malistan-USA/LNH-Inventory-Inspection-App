"""Tests for the document readers (server/extract.py), using small hand-made "OCR results"
(fictional numbers) so no real document is needed.  Run:  python -m unittest discover tests

A line is [text, confidence, x0, y0, x1, y1] in pixels, like ocr.py produces.
"""
import unittest

from server import extract as x


def doc(*lines, checkboxes=()):
    return {"pages": [{"width": 1700, "height": 2200, "lines": list(lines), "checkboxes": list(checkboxes),
                       "ocr": True}], "ocr": True}


class DateTests(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(x.parse_date("20-MAR-2027"), "2027-03-20")
        self.assertEqual(x.parse_date("31-0CT-2027"), "2027-10-31")          # OCR read O as 0
        self.assertEqual(x.parse_date("12/01/2026"), "2026-12-01")
        self.assertEqual(x.parse_date("08/30", end_of_month=True), "2030-08-31")
        self.assertEqual(x.parse_date("2027-02-03"), "2027-02-03")
        self.assertEqual(x.all_dates("HBSS  30-JUN-2029  0.00"), [("30-JUN-2029", "2029-06-30")])

    def test_part_shapes(self):
        self.assertTrue(x.looks_like_part("91-234-AB"))
        self.assertTrue(x.looks_like_part("90-0001-01"))
        for not_part in ("3-1", "20-MAR-2027", "1-800-555-0100", "10mg/L"):
            self.assertFalse(x.looks_like_part(not_part), not_part)


class SlipTests(unittest.TestCase):
    def test_reads_po_and_line(self):
        d = doc(["Customer PO:", 1, 200, 100, 330, 120], ["4500000123", 1, 360, 100, 500, 120],
                ["Product Number", 1, 100, 300, 260, 320], ["Lot ID", 1, 600, 300, 680, 320],
                ["QTY Ordered", 1, 1100, 300, 1240, 320], ["Shipped", 1, 1300, 300, 1400, 320],
                ["11-222-AB", 1, 100, 400, 220, 420], ["L0012345", 1, 600, 400, 720, 420],
                ["12/01/2026", 1, 760, 400, 900, 420], ["30.00", 1, 1120, 400, 1190, 420],
                ["24.00", 1, 1310, 400, 1380, 420],
                ["Sample Buffer 1L", 1, 100, 440, 300, 460], ["31-AUG-2030", 1, 760, 440, 900, 460],
                ["Something else", 1, 100, 900, 300, 920], ["12/01/2026", 1, 760, 900, 900, 920])
        out = x.parse_slip(d)
        self.assertEqual(out["po_number"], "4500000123")
        line = out["lines"][0]
        self.assertEqual((line["part_number"], line["qty_ordered"], line["qty_shipped"]), ("11-222-AB", 30, 24))
        self.assertEqual((line["lot_number"], line["expiration_date"]), ("L0012345", "2030-08-31"))
        self.assertEqual(line["description"], "Sample Buffer 1L")


class CertTests(unittest.TestCase):
    def test_reads_fields_and_tests(self):
        d = doc(["Certificate of Analysis", 1, 100, 100, 500, 130],
                ["Catalog #:", 1, 900, 200, 1050, 220], ["11-222-AB", 1, 1300, 200, 1450, 220],
                ["Lot #:", 1, 900, 250, 980, 270], ["L0012345", 1, 1300, 250, 1440, 270],
                ["Expiration Date:", 1, 900, 300, 1100, 320], ["08/30", 1, 1300, 300, 1370, 320],
                ["TEST PARAMETERS", 1, 250, 600, 450, 620], ["SPECIFICATION", 1, 650, 600, 850, 620],
                ["RESULT", 1, 1100, 600, 1200, 620],
                ["pH", 1, 250, 650, 290, 670], ["8.0±0.2", 1, 650, 650, 760, 670], ["8.1", 1, 1100, 650, 1150, 670],
                ["Reviewed By/Date:", 1, 900, 900, 1100, 920], ["JS 08SEP2026", 1, 1150, 900, 1350, 920])
        out = x.parse_cert(d)
        self.assertEqual((out["part_number"], out["lot_number"], out["cert_type"]), ("11-222-AB", "L0012345", "CoA"))
        self.assertEqual(out["expiration_date"], "2030-08-31")
        self.assertEqual(out["tests"][0], {"parameter": "pH", "specification": "8.0±0.2", "result": "8.1"})
        self.assertTrue(out["signed"])


class LabelTests(unittest.TestCase):
    def test_reads_label(self):
        d = doc(["11-222-AB", 1, 500, 790, 650, 820], ["Sample Buffer", 1, 410, 840, 700, 880],
                ["LOT  L0012345", 1, 410, 910, 640, 935], ["STERILE", 1, 420, 980, 500, 1000],
                ["08/26", 1, 480, 1030, 560, 1050], ["08/30", 1, 480, 1090, 560, 1110],
                ["90-0001-01", 1, 540, 1360, 690, 1380])
        out = x.parse_label(d)
        self.assertEqual((out["part_number"], out["lot_number"], out["lnh_item_number"]),
                         ("11-222-AB", "L0012345", "90-0001-01"))
        self.assertEqual((out["manufacture_date"], out["expiration_date"]), ("2026-08-01", "2030-08-31"))
        self.assertTrue(out["sterile"])
        self.assertEqual(out["description"], "Sample Buffer")


if __name__ == "__main__":
    unittest.main()
