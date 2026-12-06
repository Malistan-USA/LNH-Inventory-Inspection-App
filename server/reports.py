"""Final Report (pasted into SAP), Discrepancy Report, and the Outlook email draft (.eml)."""
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path

ORG = "LifeNet Health"

RESULT_WORD = {"pass": "OK", "na": "N/A", "fail": "FAIL", "confirm": "CHECK", "hold": "PENDING"}


def _line(label, value, width=38):
    return f"{label} {'.' * max(3, width - len(label))} {value}"


def final_report(rec, results, spec):
    by_key = {x["key"]: x for x in results}

    def word(key, extra=""):
        x = by_key.get(key)
        if not x:
            return "N/A"
        w = RESULT_WORD[x["result"]]
        return f"{w}  ({extra})" if extra and x["result"] == "pass" else w

    storage = spec and (spec.get("storage_temperature") or spec.get("shipping_temperature"))
    cert = by_key.get("certificate")
    cert_extra = f"{_cert_types(spec)}, lot {rec['lot_number']}" if cert and cert["result"] == "pass" else ""
    lines = [
        f"{ORG} - Receiving Inspection - FINAL REPORT",
        f"PO: {rec['po_number']}   Part #: {rec['part_number']}   Lot: {rec['lot_number'] or '-'}   "
        f"Qty: {rec['physical_qty']}   LNH: {spec['item_number'] if spec else '-'}",
        "",
        _line("Specification version", f"Rev {spec['revision']}  OK" if spec else "N/A"),
        _line("Receiving (PO, part, qty, damage)", "OK"),
        _line("Expiration", word("expiration", rec.get("expiration_date") or "")),
        _line("Storage", word("storage", storage or "")),
        _line("Certificate", word("certificate", cert_extra)),
        _line("Labeling", word("labeling")),
        _line("Approved part number", word("approved_part")),
        _line("CAPA", "No CAPA" if not rec.get("capa_number") else rec["capa_number"]),
        _line("Second party", word("second_party")),
        "",
        f"Inspected by: {rec.get('inspector') or '-'}   Date: {rec['created_at'][:10]}   Receipt #{rec['id']}",
    ]
    return "\n".join(lines)


def discrepancy_report(rec, results, spec):
    problems = [x for x in results if x["result"] in ("fail", "confirm", "hold") and x["key"] != "capa"]
    lines = [
        f"{ORG} - Receiving Inspection - DISCREPANCY REPORT",
        "",
        f"PO number:      {rec['po_number']}",
        f"LNH / spec #:   {spec['item_number'] + ' Rev ' + spec['revision'] if spec else '-'}",
        f"Part number:    {rec['part_number']}",
        f"Lot number:     {rec['lot_number'] or '-'}",
        f"Quantity:       counted {rec['physical_qty']}"
        + (f", packing slip shipped {rec['slip_qty_shipped']}" if rec.get("slip_qty_shipped") is not None else ""),
        f"Discrepancy:    {rec.get('discrepancy_type') or ('CAPA hold' if rec['status'] == 'hold_capa' else '-')}",
    ]
    if rec.get("capa_number"):
        lines.append(f"CAPA number:    {rec['capa_number']}")
    lines += ["", "Issues found:"]
    lines += [f"  - {x['name']}: {x['detail']}" for x in problems] or ["  - (none)"]
    lines += ["", f"Inspected by: {rec.get('inspector') or '-'}   Date: {rec['created_at'][:10]}   Receipt #{rec['id']}"]
    return "\n".join(lines)


def certificate_request(rec, spec):
    """Text for asking the vendor to send the missing certificate."""
    lines = [
        f"{ORG} - Receiving Inspection - CERTIFICATE REQUEST",
        "",
        f"PO number:      {rec['po_number']}",
        f"LNH / spec #:   {spec['item_number'] + ' Rev ' + spec['revision'] if spec else '-'}",
        f"Part number:    {rec['part_number']}",
        f"Lot number:     {rec['lot_number'] or '-'}",
        f"Quantity:       {rec['physical_qty']}",
        "",
        f"Please send the {_cert_types(spec)} for the lot above. It must show:",
        f"  - part number {rec['part_number']} and lot number {rec['lot_number'] or '-'}",
    ]
    lines += [f'  - "{p}"' for p in (spec or {}).get("cert_required_phrases", [])]
    lines += ["", "The item is on hold until we receive it.",
              "", f"Inspected by: {rec.get('inspector') or '-'}   Date: {rec['created_at'][:10]}   Receipt #{rec['id']}"]
    return "\n".join(lines)


def _cert_types(spec):
    if not spec:
        return "Certificate"
    t = [n for k, n in (("cert_coa", "CoA"), ("cert_coc", "CoC")) if spec.get(k)]
    return "/".join(t) or "Certificate"


def email_draft(rec, report_text, to_addresses, attachments, kind="discrepancy"):
    """An unsent email (.eml). Outlook opens it as a draft; the inspector reviews and clicks Send."""
    msg = EmailMessage()
    msg["To"] = ", ".join(a for a in to_addresses if a)
    what = "Certificate request" if kind == "cert_request" else "Discrepancy"
    msg["Subject"] = f"{what}: PO {rec['po_number']} / Part {rec['part_number']} / Lot {rec['lot_number'] or '-'}"
    msg["Date"] = formatdate(localtime=True)
    msg["X-Unsent"] = "1"                     # tells Outlook to open it as an editable draft
    msg.set_content(
        "Hello,\n\n" + ("Please send us the certificate described below. "
                         if kind == "cert_request" else
                         "During receiving inspection we found the discrepancy below. Please review and advise. ")
        + "\n\n" + report_text + "\n\nThank you,\n"
        + (rec.get("inspector") or "") + f"\n{ORG} Receiving Inspection\n")
    for path, mime in attachments:
        p = Path(path)
        if p.is_file():
            maintype, subtype = mime.split("/")
            msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    return msg.as_bytes()
