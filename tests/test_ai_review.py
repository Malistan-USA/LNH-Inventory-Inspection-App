"""Tests for the AI review: the requirement list, cleaning the answers, and combining them with our own checks.
Claude itself is never called here - the answers are written by hand. All data is fictional."""
import unittest

from server.ai_review import build_requirements, clean, packaging_required
from tests.test_checks import CERT_TEXT, receipt, run, spec


def ai(concerns=(), **verdicts):
    return {"answers": {k: {"verdict": v, "evidence": "words seen", "source": "certificate", "explanation": "why"}
                        for k, v in verdicts.items()}, "concerns": list(concerns)}


class RequirementTests(unittest.TestCase):
    def test_list_follows_the_spec(self):
        s = spec(special_packaging="- Poly lined box\n- Hazard label")
        ids = [r["id"] for r in build_requirements(s, receipt(), True, True)]
        for want in ("part_match", "lot_match", "label_sterile", "cert_lot", "cert_must_2", "cert_info_0", "packaging"):
            self.assertIn(want, ids)
        self.assertNotIn("label_mfr_part", ids)                       # not ticked on this spec
        ids = [r["id"] for r in build_requirements(spec(label_na=1), receipt(), False, False)]
        self.assertEqual(ids, [])

    def test_packaging_not_applicable(self):
        self.assertIsNone(packaging_required({"special_packaging": "N/A"}))
        self.assertIsNone(packaging_required({"special_packaging": "Box", "special_packaging_na": 1}))
        self.assertIsNone(packaging_required({"special_packaging": None}))

    def test_bad_answers_become_unclear(self):
        needs = [{"id": i, "area": "label", "text": i} for i in "abcd"]
        a = lambda id_, v, ev="x": {"id": id_, "verdict": v, "evidence": ev, "source": "item photo", "explanation": ""}
        out = clean({"answers": [a("a", "met"), a("b", "met", ""), a("c", "met"), a("c", "not_met"), a("zzz", "met")],
                     "concerns": [" "]}, needs)
        self.assertEqual({k: v["verdict"] for k, v in out["answers"].items()},
                         {"a": "met", "b": "unclear", "c": "unclear", "d": "unclear"})
        self.assertEqual(out["concerns"], [])


class CombineTests(unittest.TestCase):
    def test_other_words_for_sterilized(self):
        text = CERT_TEXT.replace("Sterile filtered", "Gamma irradiated 25 kGy")
        self.assertEqual(run(cert_text=text)[0]["certificate"]["result"], "fail")
        self.assertEqual(run(cert_text=text, ai=ai(cert_must_2="met"))[0]["certificate"]["result"], "pass")
        self.assertEqual(run(cert_text=text, ai=ai(cert_must_2="not_met"))[0]["certificate"]["result"], "fail")
        self.assertEqual(run(cert_text=text, ai=ai(cert_must_2="unclear"))[0]["certificate"]["result"], "confirm")

    def test_misspelled_sterlized_needs_no_ai(self):
        text = CERT_TEXT.replace("Sterile filtered", "Product was sterlized")
        self.assertEqual(run(cert_text=text)[0]["certificate"]["result"], "pass")

    def test_ai_never_passes_a_wrong_fact(self):
        bad = {"signed": True, "tests": [{"parameter": "pH", "result": "9.9"}]}
        self.assertEqual(run(cert_fields=bad, ai=ai(cert_info_0="met"))[0]["certificate"]["result"], "confirm")
        other_lot = CERT_TEXT.replace("L1", "X9")
        self.assertEqual(run(cert_text=other_lot, ai=ai(cert_lot="met"))[0]["certificate"]["result"], "confirm")
        self.assertEqual(run(receipt(sterile="no"), ai=ai(label_sterile="met"))[0]["labeling"]["result"], "confirm")
        # an expiry date that was not typed was not checked either
        self.assertEqual(run(receipt(expiration_date=None), ai=ai(label_expiration="met"))[0]["labeling"]["result"],
                         "confirm")

    def test_ai_disagreeing_asks_the_inspector(self):
        for key, check in (("cert_must_0", "certificate"), ("label_desc_general", "labeling"), ("lot_match", "identity")):
            res, status, _ = run(ai=ai(**{key: "not_met"}))
            self.assertEqual((res[check]["result"], status), ("confirm", "needs_confirmation"), key)
        self.assertEqual(run(ai=ai(["Opened box"]))[1], "needs_confirmation")

    def test_description_found_by_ai(self):
        r = receipt(label_desc_ok=0)
        self.assertEqual(run(r)[0]["labeling"]["result"], "fail")
        self.assertEqual(run(r, ai=ai(label_desc_general="met"))[0]["labeling"]["result"], "pass")

    def test_packaging(self):
        s = spec(special_packaging="Poly lined box")
        self.assertEqual(run(s=s)[0]["packaging"]["result"], "confirm")
        self.assertEqual(run(receipt(packaging_ok=1), s=s)[0]["packaging"]["result"], "pass")
        self.assertEqual(run(s=s, ai=ai(packaging="met"))[0]["packaging"]["result"], "pass")
        self.assertEqual(run(receipt(packaging_ok=1), s=s, ai=ai(packaging="not_met"))[0]["packaging"]["result"], "confirm")

    def test_unreadable_certificate_answered_by_ai(self):
        yes = ai(cert_part="met", cert_lot="met", cert_must_0="met", cert_must_2="met", cert_info_0="met")
        empty = dict(cert_text="", cert_fields={"tests": []}, cert_ocr=True)
        self.assertEqual(run(**empty)[0]["certificate"]["result"], "confirm")
        self.assertEqual(run(**empty, ai=yes)[0]["certificate"]["result"], "pass")

    def test_failed_review_changes_nothing(self):
        self.assertEqual(run(ai={"error": "no internet"})[1], "passed")

    def test_failed_review_asks_about_unticked_boxes(self):
        down = {"error": "no internet"}
        self.assertEqual(run(receipt(label_desc_ok=0), ai=down)[0]["labeling"]["result"], "confirm")
        self.assertEqual(run(receipt(sterile="no"), ai=down)[0]["labeling"]["result"], "fail")


if __name__ == "__main__":
    unittest.main()
