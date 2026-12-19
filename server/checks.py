"""The check engine: compares what the inspector saw against the spec, packing slip and certificate.

run_checks(ctx) takes everything already loaded from the database and returns
    results  - one entry per check: {key, step, name, result, detail, kind}
    status   - passed / discrepancy / hold_capa / hold_certificate / hold_second_party /
               needs_confirmation / in_progress
    discrepancy_type - e.g. "short-ship, damaged"

Each check result is one of:
    pass     - OK
    na       - does not apply to this item
    confirm  - the app can't decide; the inspector must Accept or Reject
    hold     - waiting for something (certificate from the vendor, second-party result)
    fail     - problem found

`kind` says what a failure means:
    discrepancy:<type>  -> hold the item and tell Purchasing (Discrepancy Report)
    capa                -> non-conforming material: the item goes on CAPA hold
    setup               -> something is missing in our own library (e.g. no spec yet)

`types` says which procedure applies (the keys of procedures.py), so the page can show the right steps.
A result can also pass with notice=True: nothing to hold, but there is something to report (a backorder).

The engine never touches the database, so the same inputs always give the same results
(easy to test, and every report can be regenerated exactly).
"""
import re
from datetime import date

from .ai_review import lines, packaging_required
from .config import EXPIRATION_WARNING_MONTHS, PHOTO_SIMILAR_MAX_DISTANCE
from .extract import fuzzy, ocr_contains
from .pdftext import contains
from .photos import distance

HANDLING_FIELDS = [f"{w}_{k}" for w in ("storage", "shipping")
                   for k in ("temperature", "humidity", "light", "duration", "misc")]


def add_months(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue


class Checks:
    def __init__(self, confirmations):
        self.results = []
        self.confirmations = confirmations or {}

    def add(self, key, step, name, result, detail, kind=None, types=None, notice=False):
        # A "confirm" the inspector already answered becomes pass (accepted) or fail (rejected)
        if result == "confirm" and key in self.confirmations:
            if self.confirmations[key]:
                result, detail = "pass", f"{detail} - accepted by inspector"
            else:
                result, detail = "fail", f"{detail} - rejected by inspector"
        self.results.append({"key": key, "step": step, "name": name,
                             "result": result, "detail": detail, "kind": kind,
                             "types": TYPES.get(key, []) if types is None else types, "notice": notice})


# Which procedure belongs to which check (a check can also name its own types)
TYPES = {"slip_po": ["documents"], "slip_part": ["wrong_item"], "slip_lot": ["lot"], "damage": ["damaged"],
         "expiration": ["expiration"], "expiry_cert": ["expiration"], "photo": ["wrong_item"],
         "approved_part": ["part_mismatch"], "storage": ["temperature"], "identity": ["wrong_item"],
         "labeling": ["labeling_packaging"], "packaging": ["labeling_packaging"], "certificate": ["certificate"],
         "second_party": ["spec_failure"], "ai_concerns": ["spec_failure"]}
# Words for the Discrepancy Report
TYPE_WORDS = {"part_mismatch": "part number mismatch", "certificate": "incorrect certificate", "lot": "wrong lot"}


def not_read(what, fields):
    """The text for a file nothing was read from, with the reason."""
    why = " ".join((fields or {}).get("warnings") or [])
    return f"NOT READ: the app got no text from the {what}. " + (f"Reason: {why} " if why else "")


def run_checks(ctx, today=None):
    """ctx keys: receipt, spec, match, slip (with fields + line), cert_on_file, new_cert {text, fields, ocr},
    other_part_same_lot, previous_photo_hash, label (photo vs spec findings), confirmations,
    ai (the AI review, or None)."""
    today = today or date.today()
    r = ctx["receipt"]
    spec = ctx.get("spec")
    match = ctx.get("match") or {}
    slip = ctx.get("slip")
    c = Checks(ctx.get("confirmations"))

    part = r["part_number"]
    approved_part = match.get("mfr_part_number")
    item_number = spec["item_number"] if spec else None
    names = [n for n in (part, approved_part, item_number) if n]
    lot = r.get("lot_number")

    # ------------------------------------------------------------------ STEP 1: receiving check
    # Scanned slips are read with OCR, which can misread a character: a number that ISN'T found is
    # "Needs confirmation" (look at the slip), never an automatic fail.
    slip_ocr = bool(slip and slip.get("ocr"))
    if not slip:
        c.add("slip_po", 1, "PO on packing slip", "fail",
              "No packing slip on file for this PO", "discrepancy:missing packing slip")
    elif not slip["has_text"]:
        c.add("slip_po", 1, "PO on packing slip", "confirm",
              not_read("packing slip", slip.get("fields"))
              + f"Open it and check that it shows PO {r['po_number']}", "discrepancy:wrong PO")
    elif found_in(slip["raw_text"], r["po_number"], slip_ocr):
        c.add("slip_po", 1, "PO on packing slip", "pass", f"PO {r['po_number']} found on the packing slip")
    elif slip_ocr:
        read_po = (slip.get("fields") or {}).get("po_number")
        c.add("slip_po", 1, "PO on packing slip", "confirm",
              f"PO {r['po_number']} not found in the scanned slip" + (f" (it reads {read_po})" if read_po else "")
              + " - check the slip", "discrepancy:wrong PO")
    else:
        c.add("slip_po", 1, "PO on packing slip", "fail",
              f"PO {r['po_number']} is not on the packing slip", "discrepancy:wrong PO")

    line = slip and slip.get("line")
    if slip:
        found = next((x for x in names if slip["has_text"] and found_in(slip["raw_text"], x, slip_ocr)), None)
        if line or found:
            c.add("slip_part", 1, "Part # vs packing slip", "pass",
                  f"{(line or {}).get('part_number') or found} found on the packing slip"
                  + (f" ({line['description']})" if line and line.get("description") else ""))
        elif not slip["has_text"] or slip_ocr:
            c.add("slip_part", 1, "Part # vs packing slip", "confirm",
                  f"{part} not found in the scanned slip - check that it lists it" if slip["has_text"] else
                  f"NOT READ: open the packing slip and check that it lists {part}", "discrepancy:miss-ship")
        else:
            c.add("slip_part", 1, "Part # vs packing slip", "fail",
                  f"Neither {', '.join(names)} appears on the packing slip", "discrepancy:miss-ship")

        # Lot on the slip vs the lot on the item
        slip_lots = [x["lot_number"] for x in (line or {}).get("lots", []) if x.get("lot_number")]
        if lot and slip_lots:
            if any(fuzzy(lot) == fuzzy(x) for x in slip_lots):
                c.add("slip_lot", 1, "Lot vs packing slip", "pass", f"Lot {lot} is on the packing slip")
            else:
                c.add("slip_lot", 1, "Lot vs packing slip", "confirm",
                      f"Packing slip lists lot {', '.join(slip_lots)} for this item; the item shows {lot}",
                      "discrepancy:wrong lot")

    # Quantity: physical count vs quantity SHIPPED on the slip
    # The inspector's numbers win; otherwise use what was read from the item's line on the slip.
    slip_row = (slip or {}).get("line") or {}
    shipped = r.get("slip_qty_shipped") if r.get("slip_qty_shipped") is not None else slip_row.get("qty_shipped")
    ordered = r.get("slip_qty_ordered") if r.get("slip_qty_ordered") is not None else slip_row.get("qty_ordered")
    physical = r.get("physical_qty")
    qty = lambda result, detail, kind=None, types=None, notice=False: c.add(
        "quantity", 1, "Quantity", result, detail, kind, types, notice)
    if physical is None:
        qty("fail", "Physical quantity was not entered", "discrepancy:quantity", ["documents"])
    elif ordered is not None and physical > ordered:          # even when the slip agrees with the count
        qty("fail", f"Counted {physical}, but {ordered} were ordered (+{physical - ordered})"
            + (f"; the slip says {shipped} shipped" if shipped is not None else ""),
            "discrepancy:over-ship", ["over_shipment"])
    elif shipped is None:
        short = ordered is not None and physical < ordered
        qty("confirm", f"Counted {physical}; shipped qty not read from the slip - confirm it matches"
            + (f" ({ordered} were ordered)" if short else ""),
            "discrepancy:short-ship" if short else "discrepancy:quantity", ["short_shipment"] if short else ["documents"])
    elif physical > shipped:
        qty("fail", f"Counted {physical}, slip says {shipped} shipped (+{physical - shipped})",
            "discrepancy:over-ship", ["over_shipment"])
    elif physical < shipped:
        qty("fail", f"Counted {physical}, slip says {shipped} shipped (-{shipped - physical})",
            "discrepancy:short-ship", ["short_shipment"])
    elif ordered is not None and ordered > shipped:           # the vendor says so on the slip: process what came
        qty("pass", f"Counted {physical} = shipped {shipped}, but {ordered} were ordered: "
            f"{ordered - shipped} missing (backorder) - tell Purchasing", types=["short_shipment"], notice=True)
    else:
        qty("pass", f"Counted {physical} = shipped {shipped}")

    if r.get("damaged") or r.get("leaking"):
        c.add("damage", 1, "Damage", "fail",
              ("LEAKING OR WET PACKAGE - follow the safety procedure first. " if r.get("leaking") else "")
              + "Inspector reported damage" + (f" on {r['damaged_qty']} item(s)" if r.get("damaged_qty") else "")
              + (f": {r['damage_notes']}" if r.get("damage_notes") else ""), "discrepancy:damaged")
    else:
        c.add("damage", 1, "Damage", "pass", "No damage")

    exp = r.get("expiration_date")
    if not exp:
        c.add("expiration", 1, "Expiration", "na", "No expiration date on the item")
    else:
        exp_d = date.fromisoformat(exp)
        if exp_d <= today:
            c.add("expiration", 1, "Expiration", "fail", f"Expired on {exp}", "discrepancy:expired")
        elif exp_d < add_months(today, EXPIRATION_WARNING_MONTHS):
            c.add("expiration", 1, "Expiration", "confirm",
                  f"Expires {exp} - less than {EXPIRATION_WARNING_MONTHS} months left", "discrepancy:short dated")
        else:
            c.add("expiration", 1, "Expiration", "pass", f"Expires {exp}")

    prev_hash = ctx.get("previous_photo_hash")
    if not r.get("photo_hash"):
        c.add("photo", 1, "Photo vs previous receipt", "na", "No photo uploaded")
    elif not prev_hash:
        c.add("photo", 1, "Photo vs previous receipt", "na", "First receipt of this part - nothing to compare")
    else:
        d = distance(r["photo_hash"], prev_hash)
        if d <= PHOTO_SIMILAR_MAX_DISTANCE:
            c.add("photo", 1, "Photo vs previous receipt", "pass", f"Looks like the previous receipt (difference {d}/64)")
        else:
            c.add("photo", 1, "Photo vs previous receipt", "confirm",
                  f"Looks different from the previous receipt (difference {d}/64) - compare side by side",
                  "discrepancy:miss-ship")

    # ------------------------------------------------------------------ STEP 2: specification checks
    if not spec:
        c.add("spec", 2, "Specification", "fail",
              f"No current specification approves part # {part}. Ask an admin to add it, then re-run checks.",
              "setup")
        return finish(c, r)

    if spec["status"] != "current":
        c.add("spec", 2, "Specification", "fail",
              f"{spec['item_number']} Rev {spec['revision']} is {spec['status']}", "capa")
    else:
        c.add("spec", 2, "Specification version", "pass", f"{spec['item_number']} Rev {spec['revision']} (current)")

    approved = ", ".join(f"{p['mfr_part_number']} ({p['manufacturer']})" for p in spec.get("approved_parts", []))
    also = f" - it also matches {', '.join(match['ambiguous'])}; make sure this is the right spec" \
        if match.get("ambiguous") else ""
    photo_part = (r.get("photo_fields") or {}).get("part_number")
    if match.get("by") == "exact":
        c.add("approved_part", 2, "Approved part number", "confirm" if also else "pass",
              f"{part} is approved for {match.get('manufacturer')}{also}", "discrepancy:part number mismatch")
    elif match.get("by") == "prefix":
        c.add("approved_part", 2, "Approved part number", "confirm",
              f"{part} = approved {approved_part} + extra '{match.get('extra')}' (production code?) - check the "
              f"spec allows it{also}", "discrepancy:part number mismatch")
    else:   # found by the LNH item number: is the manufacturer's part # on the item an approved one?
        ok = photo_part and any(fuzzy(photo_part) == fuzzy(p["mfr_part_number"]) for p in spec.get("approved_parts", []))
        c.add("approved_part", 2, "Approved part number", "pass" if ok and not also else "confirm",
              (f"Photo shows {photo_part}, approved for this spec" if ok else
               f"Found by LNH item # {item_number}. Check the manufacturer's part # on the item is one of: "
               f"{approved or '(none listed)'}") + also, "discrepancy:part number mismatch")

    handling = [f for f in HANDLING_FIELDS if spec.get(f)]
    if spec.get("handling_none") or not handling:
        c.add("storage", 2, "Storage / handling", "na", "Spec has no handling requirement")
    else:
        need = ", ".join(f"{f.replace('_', ' ')}: {spec[f]}" for f in handling)
        if r.get("handling_ok"):
            c.add("storage", 2, "Storage / handling", "pass", need)
        else:
            c.add("storage", 2, "Storage / handling", "fail", f"Not received as required ({need})",
                  "discrepancy:temperature / storage")

    ai = ctx.get("ai")
    identity(c, ai)
    labeling(c, r, spec, ctx.get("label") or {}, names, ai)
    certificate(c, ctx, r, spec, names)
    expiry_vs_certificate(c, ctx, r)
    packaging(c, r, spec, ai)
    if (ai or {}).get("concerns"):
        c.add("ai_concerns", 2, "Other concerns (AI)", "confirm", "; ".join(ai["concerns"]), "capa")

    parties = [(n, spec.get(f"party{n}_name")) for n in (1, 2, 3) if spec.get(f"party{n}_required")]
    if not parties:
        c.add("second_party", 2, "Technical inspection", "na", "No 1st/2nd/3rd party inspection required")
    else:
        who = ", ".join(f"{['1st', '2nd', '3rd'][n - 1]} party" + (f" ({name})" if name else "") for n, name in parties)
        res = r.get("second_party_result")
        if res == "pass":
            c.add("second_party", 2, "Technical inspection", "pass", f"{who}: passed")
        elif res == "fail":
            c.add("second_party", 2, "Technical inspection", "fail", f"{who}: failed", "capa")
        else:
            c.add("second_party", 2, "Technical inspection", "hold", f"Waiting for {who} result", types=[])

    return finish(c, r)


# ------------------------------------------------------------------ AI answers (see ai_review.py)

def ai_answer(ai, key):
    """(verdict, "what the AI saw") for one requirement; (None, "") when the AI didn't look."""
    a = ((ai or {}).get("answers") or {}).get(key)
    if not a:
        return None, ""
    seen = f'"{a["evidence"]}" on the {a["source"]}' if a["evidence"] and a["source"] != "none" else a["explanation"]
    return a["verdict"], seen


def combine(state, text, ai, key):
    """Our own result for one requirement + the AI's answer -> (final state, text).

    state: ok      our code found it
           doubt   our code can't tell (a scan, unusual wording)
           missing the wording isn't there - the AI may recognise other words for it
           wrong   a fact that contradicts the requirement (a number outside the limit, another lot)
    The AI may settle doubt/missing. If it disagrees with "ok" or "wrong", the inspector decides."""
    verdict, seen = ai_answer(ai, key)
    if verdict == "met":
        if state == "wrong":
            return "doubt", f"{text}, but the AI reads {seen}"
        return "ok", text if state == "ok" else f"{seen} (AI)"
    if verdict == "not_met":
        if state == "ok":
            return "doubt", f"{text}, but the AI disagrees: {seen}"
        return state, f"{text} (AI: {seen})"
    if state == "missing" and (verdict == "unclear" or (ai or {}).get("error")):
        return "doubt", f"{text} - not confirmed yet"      # the AI couldn't tell, or didn't work: ask
    return state, text


def identity(c, ai):
    """The AI looked at the item photo: is it the right product, part # and lot?"""
    answers = {k: ai_answer(ai, k) for k in ("part_match", "product_match", "lot_match")}
    if not any(v for v, _ in answers.values()):
        return
    wrong = [seen for v, seen in answers.values() if v == "not_met"]
    good = [seen for v, seen in answers.values() if v == "met"]
    if wrong:
        c.add("identity", 2, "Item photo vs spec (AI)", "confirm",
              "Is this the right item? " + "; ".join(wrong), "discrepancy:miss-ship",
              ["lot"] if [k for k, (v, _) in answers.items() if v == "not_met"] == ["lot_match"] else None)
    elif answers["part_match"][0] == "met" or answers["product_match"][0] == "met":
        c.add("identity", 2, "Item photo vs spec (AI)", "pass", "; ".join(good))
    else:
        c.add("identity", 2, "Item photo vs spec (AI)", "confirm",
              "The AI could not recognise the item on the photo - compare it with the spec", "discrepancy:miss-ship")


def packaging(c, r, spec, ai):
    need = packaging_required(spec)
    if not need:
        c.add("packaging", 2, "Special packaging", "na", "Spec has no special packaging requirement")
        return
    if r.get("packaging_ok"):
        state, text = combine("ok", f"Inspector confirmed: {need}", ai, "packaging")
    else:
        state, text = combine("doubt", f"Check how the item arrived: {need}", ai, "packaging")
        if state == "ok":
            text = f"{need}: {text}"
    c.add("packaging", 2, "Special packaging", "pass" if state == "ok" else "confirm", text, "capa")


def labeling(c, r, spec, label, names, ai=None):
    """The spec's label requirements against what the inspector entered/ticked and what the photo shows."""
    if spec.get("label_na"):
        c.add("labeling", 2, "Labeling", "na", "Spec: labeling N/A")
        return
    photo = r.get("photo_fields") or {}
    missing, doubts, seen_by_ai = [], [], []
    # Not entered, and nobody saw it on the photo. A photo can be unread, blurred or show another side, so that
    # doesn't prove the label lacks it: the inspector looks. Only their answer (or the AI's) makes it a failure.
    unsure = []
    has_photo = bool(r.get("photo_hash"))

    # Values the inspector types. The AI may SEE one that was not typed, but then the inspector must look:
    # without the value, the expiration and lot checks didn't run.
    for key, field, name in (("label_expiration", "expiration_date", "expiration date"),
                             ("label_mfr_lot", "lot_number", "lot number"),
                             ("label_manufacture_date", "manufacture_date", "date of manufacture")):
        if not spec.get(key):
            continue
        verdict, seen = ai_answer(ai, key)
        if r.get(field):
            if verdict == "not_met":
                doubts.append(f"{name} {r[field]} was entered, but the AI disagrees: {seen}")
        elif verdict == "met":
            doubts.append(f"{name} was not entered, but the AI sees {seen}")
        elif has_photo and verdict != "not_met":
            unsure.append(name)
        else:
            missing.append(name)

    # Things the inspector ticks, or the AI recognises on the photo
    for key, needed, ok, name, finding in (
        ("label_sterile", spec.get("label_sterile"), r.get("sterile") == "yes", '"Sterile"', None),
        ("label_desc_general", spec.get("label_desc_general"), r.get("label_desc_ok"), "item description", "description"),
        ("label_other", spec.get("label_other") and spec.get("label_other_text"), r.get("label_other_ok"),
         spec.get("label_other_text"), "other"),
    ):
        if not needed:
            continue
        if ok and finding and label.get(finding, {}).get("ok") is False:
            state, text = combine("doubt", label[finding]["detail"], ai, key)
        else:
            said_no = key == "label_sterile" and r.get("sterile") == "no"
            state, text = combine("ok" if ok else "wrong" if said_no else "missing", name, ai, key)
        if state == "missing" and has_photo and ai_answer(ai, key)[0] is None:
            unsure.append(name)
        elif state in ("missing", "wrong"):
            missing.append(text)
        elif state == "doubt":
            doubts.append(text)
        elif "(AI)" in text:
            seen_by_ai.append(text)

    if spec.get("label_mfr_part"):
        photo_text = r.get("photo_text") or ""
        not_seen = len(photo_text.strip()) >= 10 and not any(n and fuzzy(n) in fuzzy(photo_text) for n in names)
        state, text = combine("doubt" if not_seen else "ok", "manufacturer's part # not seen on the photo" if not_seen
                              else "manufacturer's part #", ai, "label_mfr_part")
        if state != "ok":
            doubts.append(text)
    if photo.get("lot_number") and r.get("lot_number") and fuzzy(photo["lot_number"]) != fuzzy(r["lot_number"]) \
            and ai_answer(ai, "lot_match")[0] != "met":
        doubts.append(f"photo shows lot {photo['lot_number']}, entered {r['lot_number']}")

    if unsure:
        doubts.insert(0, ("not entered, and not found on the photo: " if (r.get("photo_text") or "").strip() else
                          not_read("photo", photo) + "Look at the label yourself for: ") + ", ".join(unsure))

    required_any = any(spec.get(k) for k in ("label_expiration", "label_mfr_lot", "label_manufacture_date",
                                              "label_sterile", "label_desc_general", "label_mfr_part", "label_other"))
    if not required_any:
        c.add("labeling", 2, "Labeling", "na", "Spec has no label requirement")
    elif missing:
        c.add("labeling", 2, "Labeling", "fail", "Missing on label: " + "; ".join(missing + doubts), "capa")
    elif doubts:
        c.add("labeling", 2, "Labeling", "confirm", "Check the label: " + "; ".join(doubts), "capa")
    else:
        c.add("labeling", 2, "Labeling", "pass", "All required label elements present"
              + (": " + "; ".join(seen_by_ai) if seen_by_ai else ""))


def certificate(c, ctx, r, spec, names):
    lot = r.get("lot_number")
    ai = ctx.get("ai")
    if not spec.get("cert_required"):
        c.add("certificate", 2, "Certificate", "na", "Spec: no certification/documentation required")
        return
    if ctx.get("cert_on_file"):
        cert = ctx["cert_on_file"]
        c.add("certificate", 2, "Certificate", "pass",
              f"{cert.get('cert_type') or 'Certificate'} for lot {cert['lot_number']} already on file "
              f"(approved {cert['uploaded_at'][:10]}) - reused")
        return
    new = ctx.get("new_cert")
    other = ctx.get("other_part_same_lot") or []
    warn = (f" (a certificate for lot {lot} is on file for a different part: "
            f"{', '.join(o['part_number'] for o in other)} - not used)") if other else ""
    if new is None:
        c.add("certificate", 2, "Certificate", "hold",
              f"No certificate on file for lot {lot or '?'} - request it from the vendor and upload it when it arrives"
              + warn)
        return
    text, fields, is_ocr = new["text"] or "", new.get("fields") or {}, new.get("ocr")
    if len(text.strip()) < 20:
        if not (ai or {}).get("answers"):
            c.add("certificate", 2, "Certificate", "confirm",
                  not_read("certificate", fields) + "Open it and check that it shows the part #, lot # and: "
                  + (spec.get("cert_additional_info") or "required info").replace("\n", "; "), "capa")
            return
        is_ocr = True                       # our reader saw nothing, so "not found" proves nothing

    absent = "doubt" if is_ocr else "missing"          # a scan may be misread; a text PDF is exact
    found = []                                         # (state, text, type) of every requirement

    def check(key, state, text, kind="certificate"):
        found.append((*combine(state, text, ai, key), kind))

    # part #: the COMPLETE manufacturer part # must be there ("77001" is not enough for "ABC-77001200").
    # A text PDF without it is for another item, whatever the wording.
    approved = (ctx.get("match") or {}).get("mfr_part_number")
    full = [n for n in (approved, r["part_number"]) if n] if approved else \
        [p["mfr_part_number"] for p in spec.get("approved_parts", [])] or names
    shown = fields.get("part_number") or next((n for n in names if found_in(text, n, is_ocr)), None)
    if any(found_in(text, n, is_ocr) for n in full):
        check("cert_part", "ok", "part #", "part_mismatch")
    else:
        check("cert_part", "doubt" if is_ocr else "wrong", f"complete part # {' / '.join(full)} not found"
              + (f" (certificate shows {shown})" if shown else ""), "part_mismatch")
    if not lot:
        found.append(("wrong", "no lot # entered", "lot"))
    elif found_in(text, lot, is_ocr):
        check("cert_lot", "ok", f"lot {lot}", "lot")
    else:
        check("cert_lot", "doubt" if is_ocr else "wrong", f"lot {lot} not found" +
              (f" (certificate shows {fields['lot_number']})" if fields.get("lot_number") else ""), "lot")

    # "it must include:" lines
    for i, req in enumerate(lines(spec.get("cert_must_include"))):
        low = req.lower()
        if "sign" in low:
            if fields.get("signed") is True:
                state, words = "ok", "signed"
            elif fields.get("signed") is False:
                state, words = "missing", "not signed/dated"
            else:
                state, words = "doubt", ("signature/date - look at the signature line" if fields.get("signature_line")
                                         else "no signature area found")
        elif "steril" in low:
            # STER + L: also finds "sterlized", a common misspelling
            state, words = ("ok", "sterilization statement") if re.search(r"STERI?L", text, re.I) \
                else (absent, "no sterilization statement")
        elif re.search(r"\b(lot|batch|part)\b", low) and not re.search(r"dat|expir|result|quantit", low):
            continue                                   # part # and lot # were checked above
        else:
            state, words = "doubt", req
        check(f"cert_must_{i}", state, words)

    # "Additional information required": each test must be on the cert, with a result inside the limit
    for i, line in enumerate(lines(spec.get("cert_additional_info"))):
        pair = requirements(line)
        if not pair:
            check(f"cert_info_{i}", "doubt", line)
            continue
        name, requirement = pair[0]
        test = find_test(fields.get("tests") or [], text, name)
        if test is None:
            check(f"cert_info_{i}", absent, f"{name} not found")
            continue
        verdict = meets(requirement, test.get("result") or "")
        if verdict is True:
            check(f"cert_info_{i}", "ok", f"{name} {test.get('result')}")
        elif verdict is False:
            check(f"cert_info_{i}", "wrong", f"{name} {test.get('result')} is outside {requirement}", "spec_failure")
        else:
            check(f"cert_info_{i}", "doubt",
                  f"{name}: check the result ({test.get('result') or 'not read'}) meets {requirement}")

    ok = [t for s, t, _ in found if s == "ok"]
    doubts = [t for s, t, _ in found if s == "doubt"]
    fails = [t for s, t, _ in found if s in ("missing", "wrong")]
    # The procedure(s) for the problems. Only a result outside the limit is non-conforming material (CAPA);
    # a wrong or incomplete document goes to Purchasing.
    states = ("missing", "wrong") if fails else ("doubt",)
    types = list(dict.fromkeys(k for s, _, k in found if s in states))
    kind = "capa" if "spec_failure" in types else "discrepancy:" + ", ".join(TYPE_WORDS[k] for k in types)
    detail = ("Found " + ", ".join(ok) + ". " if ok else "")
    if fails:
        c.add("certificate", 2, "Certificate", "fail", detail + "Problem: " + "; ".join(fails + doubts) + warn, kind, types)
    elif doubts:
        c.add("certificate", 2, "Certificate", "confirm", detail + "Check: " + "; ".join(doubts) + warn, kind, types)
    else:
        c.add("certificate", 2, "Certificate", "pass", "New certificate checked. " + detail.strip() + warn)


def expiry_vs_certificate(c, ctx, r):
    """The expiration date on the item against the one on its certificate (new or on file)."""
    cert = ctx.get("cert_on_file") or ctx.get("new_cert") or {}
    on_cert, entered = (cert.get("fields") or {}).get("expiration_date"), r.get("expiration_date")
    if not on_cert or not entered:
        return
    if on_cert == entered:
        result, detail = "pass", f"Label and certificate both say {entered}"
    elif on_cert[:7] == entered[:7]:
        result, detail = "confirm", (f"Same month, different day: entered {entered}, certificate {on_cert}. If the label "
                                     "shows only month/year, the day on the certificate counts")
    else:
        result, detail = "confirm", f"The label says {entered}, the certificate says {on_cert}"
    c.add("expiry_cert", 2, "Expiration vs certificate", result, detail, "discrepancy:expiration date")


# ------------------------------------------------------------------ cold items

def cold_storage(spec):
    """'frozen', 'refrigerated' or None, from the spec's storage/shipping temperature."""
    for key in ("storage_temperature", "shipping_temperature"):
        text = (spec or {}).get(key) or ""
        if re.search(r"frozen|freez|dry ice", text, re.I):
            return "frozen"
        if re.search(r"refrigerat|cold pack|ice pack", text, re.I):
            return "refrigerated"
        # "2-8": the dash is not a minus sign
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", re.sub(r"(?<=[\d°CF])\s*[-–]\s*(?=\d)", " to ", text))]
        if re.search(r"\d\s*°?\s*F\b", text) and not re.search(r"\d\s*°?\s*C\b", text):
            numbers = [(n - 32) / 1.8 for n in numbers]
        if numbers and max(numbers) < 0:
            return "frozen"
        if numbers and max(numbers) <= 10:
            return "refrigerated"
    return None


# ------------------------------------------------------------------ certificate values

NUM = r"(\d*\.?\d+)"


def requirements(info):
    """'Endotoxin: < or = .5EU/mL\npH: 8.0 +/- 0.2' -> [('Endotoxin', '< or = .5EU/mL'), ('pH', '8.0 +/- 0.2')]"""
    out = []
    for line in (info or "").splitlines():
        m = re.match(r"\s*([A-Za-z][A-Za-z ()/-]{0,40}?)\s*[:=]\s*(.+)$", line)
        if m:
            out.append((m[1].strip(), m[2].strip()))
    return out


def find_test(tests, text, name):
    key = fuzzy(name)
    for t in tests:
        if t.get("parameter") and key in fuzzy(t["parameter"]):
            return t
    for row in (text or "").splitlines():             # no table read: the line that names the test
        if key and fuzzy(row).startswith(key):
            return {"parameter": name, "result": row[len(name):].strip()}
    return None


def meets(requirement, result):
    """True / False if the result is inside / outside the requirement, None if it can't be told.
    Understands: 8.0 +/- 0.2, 8.0±0.2, < or = 0.5, ≤ 0.5, >= 95, 6.8 - 7.2, and words (Pass, Clear)."""
    req = requirement.replace(",", ".")
    res = (result or "").replace(",", ".")
    m = re.search(NUM, res)
    if not m:
        words = re.findall(r"[A-Za-z]{3,}", req)
        if words and res.strip():
            return all(w.lower() in res.lower() for w in words)
        return None
    value = float(m[1])
    below = bool(re.search(r"<\s*" + re.escape(m[1]) + r"|less than", res, re.I))   # result "< 0.1"
    pm = re.search(NUM + r"\s*(?:\+/-|\+-|±)\s*" + NUM, req)
    if pm:
        centre, tol = float(pm[1]), float(pm[2])
        return None if below else centre - tol - 1e-9 <= value <= centre + tol + 1e-9
    le = re.search(r"(?:<\s*or\s*=|≤|<=|=<|NMT|not more than|max\.?)\s*" + NUM, req, re.I)
    if le:
        return value <= float(le[1]) + 1e-9
    lt = re.search(r"<\s*" + NUM, req)
    if lt:
        return value < float(lt[1]) or (below and value <= float(lt[1]))
    ge = re.search(r"(?:>\s*or\s*=|≥|>=|=>|NLT|not less than|min\.?)\s*" + NUM, req, re.I)
    if ge:
        return None if below else value >= float(ge[1]) - 1e-9
    rng = re.search(NUM + r"\s*(?:-|–|to)\s*" + NUM, req)
    if rng:
        return None if below else float(rng[1]) <= value <= float(rng[2])
    return None


def found_in(text, needle, is_ocr):
    return ocr_contains(text, needle) if is_ocr else contains(text, needle)


def finish(c, r):
    results = c.results
    fails = [x for x in results if x["result"] == "fail"]
    capa_needed = any(x["kind"] == "capa" for x in fails)

    if capa_needed:
        if r.get("capa_number"):
            results.append({"key": "capa", "step": 2, "name": "CAPA", "result": "fail",
                            "detail": f"CAPA number {r['capa_number']}", "kind": None})
        else:
            results.append({"key": "capa", "step": 2, "name": "CAPA", "result": "hold",
                            "detail": "CAPA required - enter the CAPA number from the QA system", "kind": None})
    elif any(x["step"] == 2 for x in results):
        results.append({"key": "capa", "step": 2, "name": "CAPA", "result": "pass",
                        "detail": f"No open issue (CAPA {r['capa_number']} was recorded earlier)"
                        if r.get("capa_number") else "No CAPA", "kind": None})

    discrepancy_types = sorted({word for x in fails if (x["kind"] or "").startswith("discrepancy:")
                                for word in x["kind"].split(":", 1)[1].split(", ")})
    if any(x["kind"] == "setup" for x in fails):
        status = "in_progress"
    elif discrepancy_types:
        status = "discrepancy"
    elif capa_needed:
        status = "hold_capa"
    elif any(x["result"] == "confirm" for x in results):
        status = "needs_confirmation"
    elif any(x["result"] == "hold" and x["key"] == "certificate" for x in results):
        status = "hold_certificate"
    elif any(x["result"] == "hold" for x in results):
        status = "hold_second_party"
    else:
        status = "passed"
    return results, status, ", ".join(discrepancy_types) or None
