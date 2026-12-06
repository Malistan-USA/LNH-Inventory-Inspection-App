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
from datetime import date

from .config import EXPIRATION_WARNING_MONTHS, PHOTO_SIMILAR_MAX_DISTANCE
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
    """ctx keys: receipt, spec, match, slip, cert_on_file, cert_upload_text, cert_upload_has_text,
    previous_photo_hash."""
    today = today or date.today()
    r = ctx["receipt"]
    spec = ctx.get("spec")
    match = ctx.get("match") or {}
    slip = ctx.get("slip")
    c = Checks(ctx.get("confirmations"))

    part = r["part_number"]
    approved_part = match.get("mfr_part_number")
    item_number = spec["item_number"] if spec else None
    lot = r.get("lot_number")

    # ------------------------------------------------------------------ STEP 1: receiving check
    if not slip:
        c.add("slip_po", 1, "PO on packing slip", "fail",
              "No packing slip on file for this PO", "discrepancy:missing packing slip")
    elif not slip["has_text"]:
        c.add("slip_po", 1, "PO on packing slip", "confirm",
              f"Packing slip is a scan - check that it shows PO {r['po_number']}", "discrepancy:wrong PO")
    elif contains(slip["raw_text"], r["po_number"]):
        c.add("slip_po", 1, "PO on packing slip", "pass", f"PO {r['po_number']} found on the packing slip")
    else:
        c.add("slip_po", 1, "PO on packing slip", "fail",
              f"PO {r['po_number']} is not on the packing slip", "discrepancy:wrong PO")

    if slip:
        candidates = [part, approved_part, item_number]
        found = next((x for x in candidates if x and slip["has_text"] and contains(slip["raw_text"], x)), None)
        if not slip["has_text"]:
            c.add("slip_part", 1, "Part # vs packing slip", "confirm",
                  f"Packing slip is a scan - check that it lists {part}", "discrepancy:miss-ship")
        elif found:
            c.add("slip_part", 1, "Part # vs packing slip", "pass", f"{found} found on the packing slip")
        else:
            c.add("slip_part", 1, "Part # vs packing slip", "fail",
                  f"Neither {part}" + (f", {item_number}" if item_number else "") +
                  " appears on the packing slip", "discrepancy:miss-ship")

    # Quantity: physical count vs quantity SHIPPED on the slip
    shipped, ordered, physical = r.get("slip_qty_shipped"), r.get("slip_qty_ordered"), r.get("physical_qty")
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

    if spec["category"] == "non_inspection":
        c.add("category", 2, "Category", "pass", "Non-inspection item - no further checks")
        return finish(c, r)

    how = "exact match" if match.get("exact") else f"{approved_part} + production code"
    c.add("approved_part", 2, "Approved part number", "pass",
          f"{part} approved for {match.get('manufacturer')} ({how})")

    handling = [f for f in HANDLING_FIELDS if spec.get(f)]
    if not handling:
        c.add("storage", 2, "Storage / handling", "na", "Spec has no handling requirement")
    else:
        need = ", ".join(f"{f.replace('_', ' ')}: {spec[f]}" for f in handling)
        if r.get("handling_ok"):
            c.add("storage", 2, "Storage / handling", "pass", need)
        else:
            c.add("storage", 2, "Storage / handling", "fail", f"Not received as required ({need})", "capa")

    missing = []
    if spec.get("label_expiration") and not exp:
        missing.append("expiration date")
    if spec.get("label_mfr_lot") and not lot:
        missing.append("lot number")
    if spec.get("label_manufacture_date") and not r.get("manufacture_date"):
        missing.append("date of manufacture")
    if spec.get("label_sterile") and r.get("sterile") != "yes":
        missing.append('"Sterile"')
    if (spec.get("label_desc_exact") or spec.get("label_desc_general")) and not r.get("label_desc_ok"):
        missing.append("item description" + (" (exact)" if spec.get("label_desc_exact") else ""))
    if spec.get("label_other") and not r.get("label_other_ok"):
        missing.append(spec["label_other"])
    required_any = any(spec.get(k) for k in ("label_expiration", "label_mfr_lot", "label_manufacture_date",
                                              "label_sterile", "label_desc_exact", "label_desc_general",
                                              "label_mfr_part", "label_other"))
    if not required_any:
        c.add("labeling", 2, "Labeling", "na", "Spec has no label requirement")
    elif missing:
        c.add("labeling", 2, "Labeling", "fail", "Missing on label: " + "; ".join(missing), "capa")
    else:
        c.add("labeling", 2, "Labeling", "pass", "All required label elements present")

    if spec["category"] != "spec_cert":
        c.add("certificate", 2, "Certificate", "na", "Spec does not require a certificate")
    elif ctx.get("cert_on_file"):
        cert = ctx["cert_on_file"]
        c.add("certificate", 2, "Certificate", "pass",
              f"{cert.get('cert_type') or 'Certificate'} for lot {cert['lot_number']} already on file "
              f"(approved {cert['uploaded_at'][:10]}) - reused")
    elif ctx.get("cert_upload_text") is None:
        c.add("certificate", 2, "Certificate", "hold",
              f"No certificate on file for lot {lot or '?'} - request it from the vendor and upload it when it arrives")
    elif not ctx.get("cert_upload_has_text"):
        c.add("certificate", 2, "Certificate", "confirm",
              "Certificate is a scan - check it shows the part #, lot # and: "
              + (", ".join(spec["cert_required_phrases"]) or "required info"), "capa")
    else:
        text = ctx["cert_upload_text"]
        missing = []
        if not (contains(text, part) or (approved_part and contains(text, approved_part))):
            missing.append(f"part # {approved_part or part}")
        if not lot or not contains(text, lot):
            missing.append(f"lot {lot or '(not entered)'}")
        missing += [f'"{p}"' for p in spec["cert_required_phrases"] if not contains(text, p)]
        if missing:
            c.add("certificate", 2, "Certificate", "fail", "Certificate is missing: " + ", ".join(missing), "capa")
        else:
            found = ", ".join([approved_part or part, lot] + spec["cert_required_phrases"])
            c.add("certificate", 2, "Certificate", "pass", f"New certificate checked - found {found}")

    parties = [(n, spec.get(f"party{n}_name")) for n in (1, 2, 3) if spec.get(f"party{n}_required")]
    if not parties:
        c.add("second_party", 2, "Second party", "na", "No 1st/2nd/3rd party inspection required")
    else:
        who = ", ".join(f"{['1st', '2nd', '3rd'][n - 1]} party" + (f" ({name})" if name else "") for n, name in parties)
        res = r.get("second_party_result")
        if res == "pass":
            c.add("second_party", 2, "Second party", "pass", f"{who}: passed")
        elif res == "fail":
            c.add("second_party", 2, "Second party", "fail", f"{who}: failed", "capa")
        else:
            c.add("second_party", 2, "Second party", "hold", f"Waiting for {who} result")

    return finish(c, r)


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
