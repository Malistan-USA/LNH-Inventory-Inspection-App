# LNH Inventory Inspection App

Receiving-inspection prototype: the inspector enters what they see and uploads the
packing slip, certificate and photo; the app compares them against the stored
specification and produces a Final Report (for SAP) or a Discrepancy Report with an
Outlook email draft. Runs on one PC, offline.

## Stack

| Part | Tech | Folder |
|---|---|---|
| Backend (database, PDF reading, photo comparison, checks) | Python 3.12 + Flask | `server/` |
| Front end (screens) | Plain HTML, CSS and JavaScript modules (no build step) | `web/` |
| Data | SQLite + uploaded files | `data/` (not in git) |

The JavaScript pages call the Python backend with `fetch("/api/...")` and get JSON back.

## Roles

- **Admin**: manages the specification library (add, new revision, edit, retire, delete). Signs in with a PIN.
- **Inspector**: enters what they see on the item, uploads the packing slip and photo; the app finds the
  spec, certificate and packing slip in the database and runs every check.

## Run it

```bash
python3 -m venv .venv            # once
source .venv/bin/activate        # every new terminal (Windows: .venv\Scripts\activate)
pip install -r requirements.txt  # once, or when requirements change
python -m server.seed           # optional: load sample (fictional) data
                                 # sign in as 'Admin' (PIN 1234) or 'Inspector A'
python run.py
```

Open http://127.0.0.1:5000

If the app says the database uses an older layout: stop it, delete the `data` folder,
run `python -m server.seed` again and restart (prototype only, sample data).

## Check a real PDF

`python tools/check_pdf.py samples/` tells whether each PDF is a fillable form, a text PDF or a scan.
Put real documents in `samples/` (never committed).

## Build plan

1. ~~Mock-up~~
2. ~~Project setup~~
3. ~~Database (7 tables)~~
4. ~~Specification library (admin: add, revise, edit, retire, delete)~~
5. New Inspection form
6. Check engine, Step 1
7. Check engine, Step 2
8. Result page and reports
9. Email draft
10. History and reuse
11. Dashboard
12. Smart checks (PDF text, photo similarity)
13. Demo polish
