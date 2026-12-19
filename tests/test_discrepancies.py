"""Tests for the discrepancy rules, procedures, dispositions, sign-in protection and the chat helper.
The app tests use a temporary database. All data is fictional."""
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from server.checks import cold_storage
from tests.test_checks import CERT_FIELDS, CERT_TEXT, receipt, run, spec


class RuleTests(unittest.TestCase):
    def kind(self, key, **kw):
        res, status, dtype = run(**kw)
        return res[key]["result"], res[key]["types"], status

    def test_over_shipment_even_when_slip_agrees(self):
        r = receipt(physical_qty=12, slip_qty_shipped=12, slip_qty_ordered=10)
        self.assertEqual(self.kind("quantity", r=r), ("fail", ["over_shipment"], "discrepancy"))

    def test_backorder_passes_but_is_reported(self):
        res, status, _ = run(receipt(slip_qty_ordered=12))
        self.assertEqual((res["quantity"]["notice"], res["quantity"]["types"], status), (True, ["short_shipment"], "passed"))

    def test_shortened_part_number_on_certificate(self):
        match = {"by": "exact", "mfr_part_number": "XYZ-77001200", "manufacturer": "Maker"}
        kw = dict(r=receipt(part_number="XYZ-77001200"), match=match, cert_text=CERT_TEXT.replace("ABC100", "77001"),
                  slip={"has_text": True, "raw_text": "4500000001 XYZ-77001200"})
        self.assertEqual(self.kind("certificate", **kw), ("fail", ["part_mismatch"], "discrepancy"))
        kw["cert_text"] = CERT_TEXT.replace("ABC100", "90-0001-01")       # our own item # is not the maker's part #
        self.assertEqual(self.kind("certificate", **kw)[0], "fail")

    def test_certificate_problems_and_capa(self):
        self.assertEqual(self.kind("certificate", cert_text=CERT_TEXT.replace("L1", "X9")), ("fail", ["lot"], "discrepancy"))
        self.assertEqual(self.kind("certificate", cert_fields={**CERT_FIELDS, "signed": False}),
                         ("fail", ["certificate"], "discrepancy"))
        bad = {**CERT_FIELDS, "tests": [{"parameter": "pH", "result": "9.9"}]}
        self.assertEqual(self.kind("certificate", cert_fields=bad), ("fail", ["spec_failure"], "hold_capa"))

    def test_expiration_against_certificate(self):
        for on_cert, want in (("2028-01-01", "pass"), ("2028-01-31", "confirm"), ("2027-05-01", "confirm")):
            res, _, _ = run(cert_fields={**CERT_FIELDS, "expiration_date": on_cert})
            self.assertEqual(res["expiry_cert"]["result"], want, on_cert)
        self.assertNotIn("expiry_cert", run()[0])

    def test_waiting_for_the_lab_is_not_a_failure(self):
        s = spec(party2_required=1)
        self.assertEqual(self.kind("second_party", s=s), ("hold", [], "hold_second_party"))
        self.assertEqual(self.kind("second_party", s=s, r=receipt(second_party_result="fail")),
                         ("fail", ["spec_failure"], "hold_capa"))

    def test_unread_photo_is_not_a_missing_label(self):
        s = spec(label_manufacture_date=1)
        r = receipt(label_desc_ok=0, photo_hash="0" * 16, photo_fields={"warnings": ["OCR is off"]})
        res, status, _ = run(r, s=s)
        self.assertEqual((res["labeling"]["result"], status), ("confirm", "needs_confirmation"))
        for words in ("NOT READ", "OCR is off", "date of manufacture, item description"):
            self.assertIn(words, res["labeling"]["detail"])
        self.assertIn("not found on the photo", run({**r, "photo_text": "ABC100 LOT L1 STERILE"}, s=s)[0]["labeling"]["detail"])
        self.assertEqual(run(r, s=s, confirmations={"labeling": False})[1], "hold_capa")       # rejected by the inspector
        self.assertEqual(run({**r, "sterile": "no"}, s=s)[0]["labeling"]["result"], "fail")     # said so explicitly

    def test_damage_details(self):
        res, status, _ = run(receipt(leaking=1, damaged_qty=3, damage_notes="wet box"))
        self.assertIn("safety", res["damage"]["detail"])
        self.assertIn("3 item(s): wet box", res["damage"]["detail"])
        self.assertEqual(status, "discrepancy")

    def test_cold_storage(self):
        for text, want in (("2-8 °C", "refrigerated"), ("2°C - 8°C", "refrigerated"), ("-25 to -15 °C", "frozen"), ("-20 °C", "frozen"),
                           ("15-30 °C", None), ("36-46 °F", "refrigerated"), ("68-77 F", None), ("Keep frozen", "frozen"), (None, None)):
            self.assertEqual(cold_storage({"storage_temperature": text}), want, text)


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        import server
        from pathlib import Path
        with mock.patch.object(server, "DATA_DIR", Path(cls.tmp.name)), mock.patch.dict(os.environ, {"DOC_READER": "local"}):
            cls.app = server.create_app()
        cls.app.config["SECRET_KEY"] = "test"
        cls.admin, cls.user = cls.app.test_client(), cls.app.test_client()
        for c, name in ((cls.admin, "Admin"), (cls.user, "Inspector")):      # the first account becomes admin
            r = c.post("/api/auth/signup", json={"name": name, "email": f"{name.lower()}@x.example", "password": "Passw0rd1"})
            assert r.status_code < 300, r.json

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"DOC_READER": "local"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def new(self, **over):
        data = {"po_number": "4500000777", "part_number": "ZZ-999", "lot_number": "LOT77", "physical_qty": 5, "no_slip": True, **over}
        r = self.user.post("/api/receipts", data={"data": json.dumps(data)}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 201, r.json)
        return r.json

    def test_everything_needs_sign_in(self):
        anyone = self.app.test_client()
        rid = self.new()["id"]
        for rule in self.app.url_map.iter_rules():
            url = str(rule)
            if not url.startswith("/api/") or url.startswith("/api/auth/") or url == "/api/health":
                continue
            for name in rule.arguments:
                url = url.replace(f"<int:{name}>", str(rid)).replace(f"<{name}>", "vendors" if name == "table" else "x")
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                self.assertEqual(anyone.open(url, method=method).status_code, 401, f"{method} {url}")
        with anyone.get("/") as page:
            self.assertEqual(page.status_code, 200)

    def test_missing_slip_is_recorded_with_steps(self):
        r = self.new()
        groups = {g["type"]: g for g in r["guide"]}
        step = groups["documents"]["steps"][0]["text"]
        url = f"/api/receipts/{r['id']}/step"
        after = self.user.post(url, json={"type": "documents", "step": step, "done": True}).json
        self.assertEqual(next(g for g in after["guide"] if g["type"] == "documents")["steps"][0]["by"], "Inspector")
        self.assertEqual(self.user.post(url, json={"type": "documents", "step": "made up", "done": True}).status_code, 400)
        self.assertEqual(len(after["events"]), 1)
        self.assertIn(r["id"], [x["id"] for x in self.user.get("/api/receipts/open").json])

    def test_disposition(self):
        rid = self.new()["id"]
        url = f"/api/receipts/{rid}/disposition"
        # no specification yet: not ready for a decision
        self.assertEqual(self.user.post(url, json={"disposition": "accept", "approved_by": "P. Buyer"}).status_code, 400)
        spec_data = {"item_number": f"90-7777-{rid:02d}", "revision": "01", "cert_required": 0, "label_na": 1, "handling_none": 1,
                     "approved_parts": [{"manufacturer": "Maker", "mfr_part_number": f"DD-{rid}"}]}
        r = self.admin.post("/api/specs", data={"data": json.dumps(spec_data), "pdf": (io.BytesIO(b"%PDF-1.4 test"), "s.pdf")},
                            content_type="multipart/form-data")
        self.assertLess(r.status_code, 300, r.json)
        rid = self.new(part_number=f"DD-{rid}")["id"]
        url = f"/api/receipts/{rid}/disposition"
        self.assertEqual(self.user.post(url, json={"disposition": "accept"}).status_code, 400)
        self.assertEqual(self.user.post(url, json={"disposition": "accept_changes", "approved_by": "QE"}).status_code, 400)
        self.assertEqual(self.user.post(url, json={"disposition": "pending"}).status_code, 200)
        self.assertIn(rid, [x["id"] for x in self.user.get("/api/receipts/open").json])
        done = self.user.post(url, json={"disposition": "return", "approved_by": "P. Buyer", "reference": "RMA 5"}).json
        self.assertIn("Return to vendor, approved by P. Buyer, reference RMA 5", done["report"])
        self.assertNotIn(rid, [x["id"] for x in self.user.get("/api/receipts/open").json])
        self.assertEqual(self.user.post(url, json={"disposition": "accept", "approved_by": "me"}).status_code, 403)
        self.assertEqual(self.admin.post(url, json={"disposition": "pending"}).status_code, 200)

    def test_unread_slip_says_so_and_is_read_again(self):
        unread = {"text": "", "ocr": True, "warnings": ["OCR is not installed"], "lines": []}
        files = {"packing_slip": (io.BytesIO(b"%PDF-1.4 scan"), "s.pdf")}
        data = {"po_number": "4500000888", "part_number": "ZZ-999", "lot_number": "LOT88", "physical_qty": 5}
        slip = lambda r: next(c for c in r["check_results"] if c["key"] == "slip_po")
        with mock.patch("server.receipts.read_saved", return_value=unread):
            r = self.user.post("/api/receipts", data={"data": json.dumps(data), **files}, content_type="multipart/form-data").json
        self.assertEqual(slip(r)["result"], "confirm")
        self.assertIn("NOT READ", slip(r)["detail"])
        self.assertIn("OCR is not installed", slip(r)["detail"])
        ok = {"text": "Customer PO 4500000888 ZZ-999 qty 5", "ocr": True, "po_number": "4500000888", "warnings": [], "lines": []}
        with mock.patch("server.receipts.read_saved", return_value=ok):
            r = self.user.post(f"/api/receipts/{r['id']}/rerun").json
        self.assertEqual(slip(r)["result"], "pass")

    def test_procedures(self):
        good = {"reference": "SOP-TEST", "procedures": {"lot": {"title": "Lot", "steps": ["Step A", " "]}}}
        self.assertEqual(self.user.post("/api/procedures/import", json=good).status_code, 403)
        for bad in ([], {}, {"procedures": {"nope": {}}}, {"procedures": {"lot": {"title": "Lot", "steps": "abc"}}}, {"procedures": {"lot": 3}}):
            self.assertEqual(self.admin.post("/api/procedures/import", json=bad).status_code, 400, bad)
        self.assertEqual(self.admin.post("/api/procedures/import", json=good).json, {"imported": 1})
        lot = next(p for p in self.user.get("/api/procedures").json if p["key"] == "lot")
        self.assertEqual((lot["steps"], lot["reference"]), (["Step A"], "SOP-TEST"))
        self.admin.delete("/api/procedures/lot")

    def ask(self, text, **more):
        return self.user.post("/api/chat", json={"messages": [{"role": "user", "content": text}], **more}).json["reply"]

    def test_chat_without_ai(self):
        rid = self.new()["id"]
        self.assertIn(f"Inspection #{rid}", self.ask(f"why is inspection {rid} on hold?"))
        self.assertIn("Missing receiving documentation", self.ask("what next?", receipt_id=rid))
        self.assertIn("LOT77", self.ask("where is lot LOT77"))
        self.assertIn("Over-shipment", self.ask("we got too many, what do I do?"))
        self.assertIn("open item", self.ask("what is open?"))
        self.assertIn("No inspection", self.ask("inspection 99999"))
        self.assertIn("I can look things up", self.ask("hello"))
        self.assertEqual(self.user.post("/api/chat", json={"messages": "x"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
