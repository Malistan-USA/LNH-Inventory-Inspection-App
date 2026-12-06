# LifeNet Health · Receiving Inspection (prototype)

The inspector enters what they see on the item and uploads the packing slip and a photo.
The app finds the specification, the certificate and the packing slip in its database,
runs every check, and gives either a **Final Report** (copy into SAP) or a
**Discrepancy Report** with an Outlook email draft. Runs on one PC, offline.

It does not replace SAP, the QA system, or CAPA management: it tells you yes/no and why.

## Run it

```bash
cd ~/projects/LNH-Inventory-Inspection-App
source .venv/bin/activate        # every new terminal (Windows: .venv\Scripts\activate)
python run.py
```

Open http://127.0.0.1:5000 and sign in as **Admin** (PIN **1234**) or **Inspector A**. Stop with `Ctrl + C`.

First time on a new PC:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m server.seed            # sample (fictional) users, specs and 8 demo inspections
python run.py
```

Start over with clean demo data: stop the app, then `rm -rf data && python -m server.seed`.

## How an inspection works

1. **New Inspection** – type PO, part #, lot #, physical qty, expiration, date of manufacture (optional),
   sterile; upload the packing slip (once per PO) and a photo; tick what you see (damage, handling, label).
   The right-hand panel shows what the app found: spec, certificate on file for the lot, last photo.
2. **Step 1 – Receiving check**: PO and part # on the packing slip, quantity vs *shipped*
   (ordered > shipped = backorder, not a discrepancy), damage, expiration, photo vs last passed receipt.
3. **Step 2 – Specification checks**: current spec version, approved part # (with production-code
   suffix if allowed), storage/handling, labeling, certificate (reused for a repeat lot, otherwise the
   PDF text is searched for part #, lot # and the spec's required wording), 1st/2nd/3rd party, CAPA.
4. **Result**

| Status | Meaning | What to do |
|---|---|---|
| Passed | every check OK or N/A | **Copy for SAP** |
| Discrepancy | Step 1 problem (over/short/miss-ship, damaged, expired, …) | **Open email draft** → review in Outlook → Send |
| On hold: CAPA | Step 2 problem (label, certificate wording, handling …) | enter the CAPA # from the QA system, email |
| Waiting for certificate | spec needs a cert, none on file for the lot | email draft asks the vendor; **upload the cert** on the inspection (or in the Certificate Library) when it arrives — it's checked right away |
| On hold: 2nd party | spec requires 1st/2nd/3rd party inspection | enter Pass/Fail when the result comes back |
| Needs confirmation | the app can't decide (short-dated, photo looks different, scanned PDF) | Accept or Reject each flagged line |
| In progress | no spec approves this part # yet | admin adds the spec → **Re-run checks** |

## Roles

- **Inspector** – inspections, certificate uploads, contacts.
- **Admin** (PIN) – also the specification library (add, new revision, edit, retire, delete unused) and users.

## Code map

| Part | Folder / file |
|---|---|
| Python backend (Flask) | `server/` |
| – the check rules | `server/checks.py` (tests: `python -m unittest discover tests`) |
| – settings (expiration months, photo threshold) | `server/config.py` |
| – inspections API, reports, email draft | `server/receipts.py`, `server/reports.py` |
| – specs, certificates, sign-in | `server/specs.py`, `server/certs.py`, `server/auth.py` |
| – PDF text, photo comparison | `server/pdftext.py`, `server/photos.py` |
| – database tables | `server/schema.sql` |
| JavaScript front end (no build step) | `web/` – one file per page in `web/js/pages/` |
| Data: database + uploaded files | `data/` (never committed) |

## Check a real PDF

`python tools/check_pdf.py samples/` tells whether each PDF is a fillable form, a text PDF or a scan.
Put real documents in `samples/` (never committed). Scanned PDFs work, but the inspector confirms by eye.

## Not done yet (next ideas)

- Auto-fill the spec form from the spec-sheet PDF (needs a real sample PDF to map the fields)
- Vendor-specific packing-slip parsing tuned on real McKesson PDFs
- OCR for scanned PDFs (Tesseract, offline)
- AQL sample-size calculation (needs the C=0 sampling table)
