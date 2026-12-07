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

Open http://127.0.0.1:5000 and sign in. Stop with `Ctrl + C`.

Demo accounts (fictional, created by `python -m server.seed`):

| Email | Password | Role |
|---|---|---|
| admin@lnh.example | Admin1234 | Admin |
| inspector@lnh.example | Inspect1234 | Inspector |

Or click **Create account** to make your own.

First time on a new PC:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m server.seed            # sample (fictional) users, specs and 8 demo inspections
python run.py
```

Start over with clean demo data: stop the app, then `rm -rf data && python -m server.seed`.
**After an update that changes the database** (the app says the schema is old), do the same.

## How an inspection works

1. **New Inspection** – choose the packing slip (once per PO), the item photo and, if needed, the certificate.
   Each document is **read as soon as it is chosen** (scans too) and fills in PO, part #, lot #, expiry,
   date of manufacture, quantities and "Sterile". Filled fields are highlighted; anything you type is kept.
   Count the items, tick what you see (damage, handling, label). The right-hand panel shows what the app
   found by **part # + lot #**: the spec (pick one if several match), the certificate on file for the lot, last photo.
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

## Reading documents (scans)

Every document (spec sheet, packing slip, certificate, item photo) is read automatically:

- **Text PDFs** are read directly. **Scanned PDFs and photos** go through OCR (RapidOCR) **on this
  computer** – free, offline, nothing leaves the network. OCR is a separate install (about 400 MB):
  `pip install -r requirements-ocr.txt`. Without it the app runs normally, but scans must be typed in. A scanned page takes about 10–15 s; each file is
  read once and remembered.
- **Spec sheet (FQS-0024)**: on *New specification*, choose the PDF and the form is filled in, ticked
  boxes included. Always check it before saving.
- **Optional – Claude**: set `DOC_READER=claude` and an API key to read documents with Claude instead
  (better on poor scans and handwriting). Documents are then **sent to Anthropic**, so get **IT/QA
  approval first**. Set up the key with `ant auth login   # or set ANTHROPIC_API_KEY`. If Claude fails,
  the app falls back to local OCR and says so.
- Values read from a scan are never trusted blindly: a check that can't find a value on a scan asks the
  inspector to **confirm** instead of failing.

## Accounts and roles

- **Anyone** can create an account with their own email and password (limit it to company emails with
  `ALLOWED_EMAIL_DOMAINS`). New accounts are **inspectors**. The first account on a new installation becomes admin.
- **My account** (click your name): change your name and password.
- **Forgot password**: emails a reset link when an email server is configured; otherwise an admin creates a
  one-time reset link on the **Users** page.
- **Admins** also manage the specification library and **Users** (add, remove, make admin, reset links).
  Removed users with inspections on record are deactivated so their name stays on old reports.
- 5 wrong passwords lock an account for 15 minutes.

## Put it online

See **[DEPLOY.md](DEPLOY.md)**: production server (`python serve.py`), Docker, settings, HTTPS, backups
(`python tools/backup.py`).

## Code map

| Part | Folder / file |
|---|---|
| Python backend (Flask) | `server/` |
| – the check rules | `server/checks.py` (tests: `python -m unittest discover tests`) |
| – settings (expiration months, photo threshold) | `server/config.py` |
| – inspections API, reports, email draft | `server/receipts.py`, `server/reports.py` |
| – specs, certificates, accounts | `server/specs.py`, `server/certs.py`, `server/auth.py` |
| – settings from environment (deployment) | `server/config.py`, `.env.example` |
| – PDF text, photo comparison | `server/pdftext.py`, `server/photos.py` |
| – reading documents (OCR, checkboxes, Claude) | `server/ocr.py`, `server/extract.py`, `server/vision.py`, `server/reading.py` |
| – finding spec / certificate by part # + lot # | `server/matching.py` |
| – database tables | `server/schema.sql` |
| JavaScript front end (no build step) | `web/` – one file per page in `web/js/pages/` |
| Data: database + uploaded files | `data/` (never committed) |

## Check a real PDF

`python tools/check_pdf.py samples/` tells whether each PDF is a fillable form, a text PDF or a scan.
Put real documents in `samples/` (never committed).

## Not done yet (next ideas)

- Tune the packing-slip and label reading on more vendors' documents
- AQL sample-size calculation (needs the C=0 sampling table)
