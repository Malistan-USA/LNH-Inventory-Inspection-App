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
    discrepancy:<type>  -> Step 1 problem, Discrepancy Report to buyer + vendor
    capa                -> Step 2 problem, item goes on CAPA hold
    setup               -> something is missing in our own library (e.g. no spec yet)

The engine never touches the database, so the same inputs always give the same results
(easy to test, and every report can be regenerated exactly).
"""
import re
from datetime import date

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

    def add(self, key, step, name, result, detail, kind=None):
        # A "confirm" the inspector already answered becomes pass (accepted) or fail (rejected)
        if result == "confirm" and key in self.confirmations:
            if self.confirmations[key]:
                result, detail = "pass", f"{detail} - accepted by inspector"
            else:
                result, detail = "fail", f"{detail} - rejected by inspector"
        self.results.append({"key": key, "step": step, "name": name,
                             "result": result, "detail": detail, "kind": kind})


def run_checks(ctx, today=None):
    """ctx keys: receipt, spec, match, slip (with fields + line), cert_on_file, new_cert {text, fields, ocr},
    other_part_same_lot, previous_photo_hash, label (photo vs spec findings), confirmations."""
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
              f"The packing slip could not be read - check that it shows PO {r['po_number']}", "discrepancy:wrong PO")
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
                  f"{part} not found in the scanned slip - check that it lists it", "discrepancy:miss-ship")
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
    backorder = ""
    if ordered is not None and shipped is not None and ordered > shipped:
        backorder = f" ({ordered - shipped} to follow - backorder, not a discrepancy)"
    if physical is None:
        c.add("quantity", 1, "Quantity", "fail", "Physical quantity was not entered", "discrepancy:quantity")
    elif shipped is None:
        c.add("quantity", 1, "Quantity", "confirm",
              f"Counted {physical}; shipped qty not read from the slip - confirm it matches",
              "discrepancy:quantity")
    elif physical == shipped:
        c.add("quantity", 1, "Quantity", "pass", f"Counted {physical} = shipped {shipped}{backorder}")
    elif physical > shipped:
        c.add("quantity", 1, "Quantity", "fail",
              f"Counted {physical}, slip says {shipped} shipped (+{physical - shipped})", "discrepancy:over-ship")
    else:
        c.add("quantity", 1, "Quantity", "fail",
              f"Counted {physical}, slip says {shipped} shipped (-{shipped - physical})", "discrepancy:short-ship")

    if r.get("damaged"):
        c.add("damage", 1, "Damage", "fail", "Inspector reported damage", "discrepancy:damaged")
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
              f"{part} is approved for {match.get('manufacturer')}{also}", "capa")
    elif match.get("by") == "prefix":
        c.add("approved_part", 2, "Approved part number", "confirm",
              f"{part} = approved {approved_part} + extra '{match.get('extra')}' (production code?) - check the "
              f"spec allows it{also}", "capa")
    else:   # found by the LNH item number: is the manufacturer's part # on the item an approved one?
        ok = photo_part and any(fuzzy(photo_part) == fuzzy(p["mfr_part_number"]) for p in spec.get("approved_parts", []))
        c.add("approved_part", 2, "Approved part number", "pass" if ok and not also else "confirm",
              (f"Photo shows {photo_part}, approved for this spec" if ok else
               f"Found by LNH item # {item_number}. Check the manufacturer's part # on the item is one of: "
               f"{approved or '(none listed)'}") + also, "capa")

    handling = [f for f in HANDLING_FIELDS if spec.get(f)]
    if spec.get("handling_none") or not handling:
        c.add("storage", 2, "Storage / handling", "na", "Spec has no handling requirement")
    else:
        need = ", ".join(f"{f.replace('_', ' ')}: {spec[f]}" for f in handling)
        if r.get("handling_ok"):
            c.add("storage", 2, "Storage / handling", "pass", need)
        else:
            c.add("storage", 2, "Storage / handling", "fail", f"Not received as required ({need})", "capa")

    labeling(c, r, spec, ctx.get("label") or {}, names)
    certificate(c, ctx, r, spec, names)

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
            c.add("second_party", 2, "Technical inspection", "hold", f"Waiting for {who} result")

    return finish(c, r)


def labeling(c, r, spec, label, names):
    """The spec's label requirements against what the inspector entered/ticked and what the photo shows."""
    if spec.get("label_na"):
        c.add("labeling", 2, "Labeling", "na", "Spec: labeling N/A")
        return
    photo = r.get("photo_fields") or {}
    missing, doubts = [], []
    if spec.get("label_expiration") and not r.get("expiration_date"):
        missing.append("expiration date")
    if spec.get("label_mfr_lot") and not r.get("lot_number"):
        missing.append("lot number")
    if spec.get("label_manufacture_date") and not r.get("manufacture_date"):
        missing.append("date of manufacture")
    if spec.get("label_sterile") and r.get("sterile") != "yes":
        missing.append('"Sterile"')
    if spec.get("label_desc_general") and not r.get("label_desc_ok"):
        missing.append("item description")
    if spec.get("label_other") and spec.get("label_other_text") and not r.get("label_other_ok"):
        missing.append(spec["label_other_text"])
    photo_text = r.get("photo_text") or ""
    if spec.get("label_mfr_part") and len(photo_text.strip()) >= 10 and not any(
            n and fuzzy(n) in fuzzy(photo_text) for n in names):
        doubts.append("manufacturer's part # not seen on the photo")
    if photo.get("lot_number") and r.get("lot_number") and fuzzy(photo["lot_number"]) != fuzzy(r["lot_number"]):
        doubts.append(f"photo shows lot {photo['lot_number']}, entered {r['lot_number']}")
    for key in ("description", "other"):
        if label.get(key, {}).get("ok") is False and (r.get("label_desc_ok") if key == "description" else r.get("label_other_ok")):
            doubts.append(label[key]["detail"])

    required_any = any(spec.get(k) for k in ("label_expiration", "label_mfr_lot", "label_manufacture_date",
                                              "label_sterile", "label_desc_general", "label_mfr_part", "label_other"))
    if not required_any:
        c.add("labeling", 2, "Labeling", "na", "Spec has no label requirement")
    elif missing:
        c.add("labeling", 2, "Labeling", "fail", "Missing on label: " + "; ".join(missing), "capa")
    elif doubts:
        c.add("labeling", 2, "Labeling", "confirm", "Check the label: " + "; ".join(doubts), "capa")
    else:
        c.add("labeling", 2, "Labeling", "pass", "All required label elements present")


def certificate(c, ctx, r, spec, names):
    lot = r.get("lot_number")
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
    text, fields, is_ocr = new["text"], new.get("fields") or {}, new.get("ocr")
    if len((text or "").strip()) < 20:
        c.add("certificate", 2, "Certificate", "confirm",
              "The certificate could not be read - check it shows the part #, lot # and: "
              + (spec.get("cert_additional_info") or "required info").replace("\n", "; "), "capa")
        return

    fails, doubts, ok = [], [], []
    # part # and lot #
    if any(found_in(text, n, is_ocr) for n in names):
        ok.append("part #")
    else:
        (doubts if is_ocr else fails).append(f"part # {names[1] if len(names) > 1 else names[0]} not found")
    if not lot:
        fails.append("no lot # entered")
    elif found_in(text, lot, is_ocr):
        ok.append(f"lot {lot}")
    else:
        (doubts if is_ocr else fails).append(f"lot {lot} not found" +
                                             (f" (certificate shows {fields['lot_number']})" if fields.get("lot_number") else ""))
    # "it must include:" lines
    for req in (spec.get("cert_must_include") or "").splitlines():
        low = req.lower()
        if "sign" in low:
            if fields.get("signed") is True:
                ok.append("signed")
            elif fields.get("signed") is False:
                fails.append("not signed/dated")
            elif fields.get("signature_line"):
                doubts.append("signature/date - look at the signature line")
            else:
                doubts.append("no signature area found")
        elif "steril" in low:
            if re.search(r"STERIL", text, re.I):
                ok.append("sterilization statement")
            else:
                (doubts if is_ocr else fails).append("no sterilization statement")
    # "Additional information required": each test must be on the cert, with a result inside the limit
    for name, requirement in requirements(spec.get("cert_additional_info")):
        test = find_test(fields.get("tests") or [], text, name)
        if test is None:
            (doubts if is_ocr else fails).append(f"{name} not found")
            continue
        verdict = meets(requirement, test.get("result") or "")
        if verdict is True:
            ok.append(f"{name} {test.get('result')}")
        elif verdict is False:
            fails.append(f"{name} {test.get('result')} is outside {requirement}")
        else:
            doubts.append(f"{name}: check the result ({test.get('result') or 'not read'}) meets {requirement}")

    detail = ("Found " + ", ".join(ok) + ". " if ok else "")
    if fails:
        c.add("certificate", 2, "Certificate", "fail", detail + "Problem: " + "; ".join(fails + doubts) + warn, "capa")
    elif doubts:
        c.add("certificate", 2, "Certificate", "confirm", detail + "Check: " + "; ".join(doubts) + warn, "capa")
    else:
        c.add("certificate", 2, "Certificate", "pass", "New certificate checked. " + detail.strip() + warn)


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

    discrepancy_types = sorted({x["kind"].split(":", 1)[1] for x in fails
                                if (x["kind"] or "").startswith("discrepancy:")})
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
