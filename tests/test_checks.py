"""Tests for the check engine.  Run:  python -m unittest discover tests

Each test builds the inputs by hand (no database) and checks the result,
so you can change a rule in server/checks.py and see immediately what broke.
"""
import unittest
from datetime import date

from server.checks import run_checks

TODAY = date(2026, 12, 5)
SLIP = {"has_text": True, "raw_text": "CUST P.O. NUMBER: 4500000001\n10 * 77001 & ABC10007 10 BX 10 ITEM 90-0001"}


def spec(**over):
    s = dict(id=1, item_number="90-0001", revision="01", status="current", category="spec_cert",
             storage_temperature="15-30 C", label_expiration=1, label_mfr_lot=1, label_sterile=1,
             label_desc_general=1, label_other=None, cert_coa=1, cert_required_phrases=["Tests=Pass", "Accepted"])
    s.update(over)
    return s


def receipt(**over):
    r = dict(id=1, po_number="4500000001", part_number="ABC10007", lot_number="L1", physical_qty=10,
             slip_qty_ordered=10, slip_qty_shipped=10, expiration_date="2028-01-01", sterile="yes",
             damaged=0, handling_ok=1, label_desc_ok=1, label_other_ok=1, photo_hash=None)
    r.update(over)
    return r


DEFAULT = object()


def run(r=None, s=DEFAULT, cert_text="ABC100 lot L1 Tests=Pass Conclusion: Accepted", **ctx):
    base = {"receipt": r or receipt(), "spec": spec() if s is DEFAULT else s,
            "match": {"mfr_part_number": "ABC100", "manufacturer": "Maker", "exact": False},
            "slip": SLIP, "cert_upload_text": cert_text, "cert_upload_has_text": cert_text is not None}
    base.update(ctx)
    results, status, dtype = run_checks(base, today=TODAY)
    return {x["key"]: x for x in results}, status, dtype


class CheckEngineTests(unittest.TestCase):
    def test_everything_correct_passes(self):
        _, status, _ = run()
        self.assertEqual(status, "passed")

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

    def test_certificate_missing_wording_is_capa(self):
        res, status, _ = run(cert_text="ABC100 lot L1 Tests=Pass")
        self.assertIn('"Accepted"', res["certificate"]["detail"])
        self.assertEqual(status, "hold_capa")

    def test_certificate_on_file_is_reused(self):
        res, status, _ = run(cert_text=None, cert_on_file={"cert_type": "CoA", "lot_number": "L1",
                                                           "uploaded_at": "2026-11-01 10:00:00"})
        self.assertIn("reused", res["certificate"]["detail"])
        self.assertEqual(status, "passed")

    def test_label_missing_sterile_is_capa(self):
        res, status, _ = run(receipt(sterile="no"))
        self.assertIn("Sterile", res["labeling"]["detail"])
        self.assertEqual(status, "hold_capa")

    def test_no_spec_waits_for_admin(self):
        _, status, _ = run(s=None, match=None)
        self.assertEqual(status, "in_progress")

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

    def test_scanned_slip_asks_inspector(self):
        res, status, _ = run(slip={"has_text": False, "raw_text": ""})
        self.assertEqual(res["slip_po"]["result"], "confirm")
        self.assertEqual(status, "needs_confirmation")

    def test_non_inspection_item_skips_spec_checks(self):
        res, status, _ = run(s=spec(category="non_inspection"), cert_text=None)
        self.assertNotIn("certificate", res)
        self.assertEqual(status, "passed")


if __name__ == "__main__":
    unittest.main()
