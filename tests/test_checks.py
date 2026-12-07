"""Tests for the check engine.  Run:  python -m unittest discover tests

Each test builds the inputs by hand (no database) and checks the result,
so you can change a rule in server/checks.py and see immediately what broke.
All numbers and names are fictional.
"""
import unittest
from datetime import date

from server.checks import meets, requirements, run_checks

TODAY = date(2026, 12, 5)
SLIP = {"has_text": True, "ocr": False,
        "raw_text": "CUST P.O. NUMBER: 4500000001\n10 * 77001 & ABC100 10 BX 10 ITEM 90-0001-01"}
CERT_TEXT = ("Catalog #: ABC100  Lot #: L1\nTEST SPECIFICATION RESULT\npH 7.0 +/- 0.5  7.2\n"
             "Reviewed by: Q. Sample  Date: 2026-11-01\nSterile filtered")
CERT_FIELDS = {"signed": True, "signature_line": True,
               "tests": [{"parameter": "pH", "specification": "7.0 +/- 0.5", "result": "7.2"}]}


def spec(**over):
    s = dict(id=1, item_number="90-0001-01", revision="01", status="current",
             storage_temperature="15-30 C", label_expiration=1, label_mfr_lot=1, label_sterile=1,
             label_desc_general=1, label_other=0, label_other_text=None, cert_required=1,
             cert_must_include="Certificate must be signed and dated\nLot or Batch Number must be listed\n"
                               "Indication that the item has been sterilized",
             cert_additional_info="pH: 7.0 +/- 0.5",
             approved_parts=[{"manufacturer": "Maker", "mfr_part_number": "ABC100"}])
    s.update(over)
    return s


def receipt(**over):
    r = dict(id=1, po_number="4500000001", part_number="ABC100", lot_number="L1", physical_qty=10,
             slip_qty_ordered=10, slip_qty_shipped=10, expiration_date="2028-01-01", sterile="yes",
             damaged=0, handling_ok=1, label_desc_ok=1, label_other_ok=1, photo_hash=None)
    r.update(over)
    return r


DEFAULT = object()


def run(r=None, s=DEFAULT, cert_text=CERT_TEXT, cert_fields=None, cert_ocr=False, **ctx):
    new_cert = None if cert_text is None else {"text": cert_text, "fields": cert_fields or CERT_FIELDS, "ocr": cert_ocr}
    base = {"receipt": r or receipt(), "spec": spec() if s is DEFAULT else s,
            "match": {"by": "exact", "mfr_part_number": "ABC100", "manufacturer": "Maker", "exact": True},
            "slip": SLIP, "new_cert": new_cert}
    base.update(ctx)
    results, status, dtype = run_checks(base, today=TODAY)
    return {x["key"]: x for x in results}, status, dtype


class CheckEngineTests(unittest.TestCase):
    def test_everything_correct_passes(self):
        res, status, _ = run()
        self.assertEqual(status, "passed", res)

    def test_short_ship_is_discrepancy(self):
        res, status, dtype = run(receipt(physical_qty=8))
        self.assertEqual(res["quantity"]["result"], "fail")
        self.assertEqual((status, dtype), ("discrepancy", "short-ship"))

    def test_backorder_is_not_a_discrepancy(self):
        res, status, _ = run(receipt(slip_qty_ordered=12))
        self.assertIn("backorder", res["quantity"]["detail"])
        self.assertEqual(status, "passed")

    def test_expired_and_short_dated(self):
        _, status, dtype = run(receipt(expiration_date="2026-12-01"))
        self.assertEqual((status, dtype), ("discrepancy", "expired"))
        res, status, _ = run(receipt(expiration_date="2027-01-10"))
        self.assertEqual(res["expiration"]["result"], "confirm")
        self.assertEqual(status, "needs_confirmation")

    def test_confirmation_accept_and_reject(self):
        r = receipt(expiration_date="2027-01-10")
        _, status, _ = run(r, confirmations={"expiration": True})
        self.assertEqual(status, "passed")
        _, status, _ = run(r, confirmations={"expiration": False})
        self.assertEqual(status, "discrepancy")

    def test_missing_certificate_waits_for_vendor(self):
        res, status, _ = run(cert_text=None)
        self.assertEqual(res["certificate"]["result"], "hold")
        self.assertEqual(status, "hold_certificate")

    def test_certificate_value_out_of_limit_is_capa(self):
        fields = {**CERT_FIELDS, "tests": [{"parameter": "pH", "result": "7.9"}]}
        res, status, _ = run(cert_fields=fields)
        self.assertIn("outside", res["certificate"]["detail"])
        self.assertEqual(status, "hold_capa")

    def test_scanned_certificate_missing_lot_asks_inspector(self):
        res, status, _ = run(cert_text=CERT_TEXT.replace("L1", "X9"), cert_ocr=True)
        self.assertEqual(res["certificate"]["result"], "confirm")
        self.assertEqual(status, "needs_confirmation")

    def test_certificate_on_file_is_reused(self):
        res, status, _ = run(cert_text=None, cert_on_file={"cert_type": "CoA", "lot_number": "L1",
                                                           "uploaded_at": "2026-11-01 10:00:00"})
        self.assertIn("reused", res["certificate"]["detail"])
        self.assertEqual(status, "passed")

    def test_label_missing_sterile_is_capa(self):
        res, status, _ = run(receipt(sterile="no"))
        self.assertIn("Sterile", res["labeling"]["detail"])
        self.assertEqual(status, "hold_capa")

    def test_photo_lot_differs_asks_inspector(self):
        r = receipt(photo_fields={"lot_number": "L7"}, photo_text="ABC100 LOT L7 Sterile")
        res, status, _ = run(r)
        self.assertEqual(res["labeling"]["result"], "confirm")
        self.assertEqual(status, "needs_confirmation")

    def test_no_spec_waits_for_admin(self):
        _, status, _ = run(s=None, match=None)
        self.assertEqual(status, "in_progress")

    def test_production_code_suffix_asks_inspector(self):
        match = {"by": "prefix", "mfr_part_number": "ABC100", "manufacturer": "Maker", "extra": "07"}
        res, status, _ = run(receipt(part_number="ABC10007"), match=match)
        self.assertEqual(res["approved_part"]["result"], "confirm")
        self.assertEqual(status, "needs_confirmation")

    def test_second_party_hold_then_pass(self):
        s = spec(party2_required=1, party2_name="QC")
        _, status, _ = run(s=s)
        self.assertEqual(status, "hold_second_party")
        _, status, _ = run(receipt(second_party_result="pass"), s=s)
        self.assertEqual(status, "passed")

    def test_part_not_on_packing_slip_is_miss_ship(self):
        slip = {"has_text": True, "raw_text": "CUST P.O. NUMBER: 4500000001  OTHER-ITEM 10 BX 10"}
        _, status, dtype = run(slip=slip)
        self.assertEqual((status, dtype), ("discrepancy", "miss-ship"))

    def test_scanned_slip_misread_asks_inspector(self):
        slip = {"has_text": True, "ocr": True, "raw_text": "Customer PO: 4500000O01  ABC1OO 10 EA 10"}
        res, status, _ = run(slip=slip)
        self.assertEqual(res["slip_po"]["result"], "pass")       # O read for 0 still matches
        slip = {"has_text": True, "ocr": True, "raw_text": "Customer PO: 4511111111  OTHER 10 EA 10"}
        res, status, _ = run(slip=slip)
        self.assertEqual(res["slip_po"]["result"], "confirm")
        self.assertEqual(status, "needs_confirmation")

    def test_no_cert_no_labels_spec_passes(self):
        res, status, _ = run(s=spec(cert_required=0, label_na=1), cert_text=None)
        self.assertEqual(res["certificate"]["result"], "na")
        self.assertEqual(status, "passed")


class CertificateValueTests(unittest.TestCase):
    def test_requirements_and_limits(self):
        self.assertEqual(requirements("Endotoxin: < or = .5EU/mL\npH: 8.0 +/- 0.2"),
                         [("Endotoxin", "< or = .5EU/mL"), ("pH", "8.0 +/- 0.2")])
        self.assertTrue(meets("< or = .5EU/mL", "< 0.1 EU/mL"))
        self.assertFalse(meets("≤ 0.5 EU/mL", "0.7 EU/mL"))
        self.assertTrue(meets("8.0 +/- 0.2", "8.1 @ 21 °C"))
        self.assertFalse(meets("8.0±0.2", "8.3"))
        self.assertTrue(meets("Pass", "Pass"))
        self.assertIsNone(meets("see method", "12"))


if __name__ == "__main__":
    unittest.main()
