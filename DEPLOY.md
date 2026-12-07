# Deploying the Receiving Inspection app

Right now the app runs on your PC (`python run.py`) and only your PC can open it.
To open it from anywhere you need a **server** that is always on, plus a few settings.

## What every deployment needs

| You need | Why | In this project |
|---|---|---|
| A computer that is always on (server, VM or cloud service) | Your PC sleeps and goes home with you | — |
| Python 3.12 **or** Docker | Runs the app | `serve.py`, `Dockerfile` |
| A **persistent disk** for the `data` folder | Holds the database and every uploaded PDF and photo | `DATA_DIR` setting |
| **HTTPS** (a padlock address) | Passwords and documents must be encrypted on the way | done by IIS/nginx or the cloud host |
| A web address, e.g. `inspection.<company>.org` | Something people can type | IT / DNS |
| A secret key | Signs the sign-in cookies | `SECRET_KEY` |
| Company-email-only sign-up | So strangers can't create accounts | `ALLOWED_EMAIL_DOMAINS` |
| Daily backups | One disk failure must not lose inspection records | `python tools/backup.py` |
| Email server (optional) | "Forgot password" emails; without it admins create reset links | `SMTP_*` settings |

All settings are listed in [.env.example](.env.example).

> **Reading documents:** scans are read by OCR on the server itself (`pip install -r requirements-ocr.txt`,
> about 400 MB disk and ~1 GB RAM while reading; nothing leaves the network). It does not fit a free
> PythonAnywhere account (512 MB disk); without it the app runs, but scans are typed in by hand. `DOC_READER=claude` sends documents to Anthropic instead —
> only with IT/QA approval.

> **Before anything goes online, get IT and QA approval.** Specification sheets and certificates are
> company documents, and this is a prototype, not a validated system. IT decides where it may run,
> and may require single sign-on (Microsoft login) instead of app passwords.

## Option A – Company server + VPN (recommended for LifeNet Health)

Reachable from anywhere through the company VPN, and documents never leave the company network.
This is usually the fastest option for IT to approve.

1. Ask IT for a small Windows or Linux server/VM (2 CPU, 4 GB RAM, 20+ GB disk is plenty) with Python 3.12.
2. Copy the project to it (`git clone` your repository), then:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate            # Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Set the environment variables from `.env.example` (at least `SECRET_KEY`, `DATA_DIR`,
   `ALLOWED_EMAIL_DOMAINS`, `BASE_URL`; with HTTPS also `COOKIE_SECURE=1` and `BEHIND_PROXY=1`).
4. Start it: `python serve.py` (listens on port 8000). IT makes it a service so it starts with the server
   (Windows: NSSM or Task Scheduler; Linux: systemd).
5. IT puts IIS or nginx in front with the company HTTPS certificate and a DNS name.
6. Schedule `python tools/backup.py <backup folder>` daily.
7. Open the address, **create the first account – it automatically becomes the admin** – then add the
   specifications and invite the inspectors.

## Option B – Cloud hosting (reachable on the open internet)

Any host that runs a Docker container **with a persistent disk** works, for example Render, Railway,
Fly.io, Azure App Service / Azure Container Apps, or a cloud VM with Docker.
Example with Render (check current prices on their site; a small instance plus a 1–5 GB disk is enough):

1. Make your GitHub repository **private** (it is public now).
2. Render → New → Web Service → connect the repository → it detects the `Dockerfile`.
3. Add a **Disk** mounted at `/data`.
4. Add the environment variables from `.env.example`
   (`SECRET_KEY`, `ALLOWED_EMAIL_DOMAINS`, `BASE_URL`, `COOKIE_SECURE=1`, `BEHIND_PROXY=1`).
5. Deploy. Render gives you an HTTPS address; you can add your own domain later.
6. Open it and create the first account (it becomes the admin).

Important for any cloud host:
- Run **one** instance only. The database is SQLite (one file), which is right for one site's
  inspection team but must not be shared by several app copies.
- Without a persistent disk, every restart **deletes all data**.
- Set up backups of the disk (host snapshots or `tools/backup.py` to another storage).

## Option C – Quick demo from your own PC (temporary)

To show the prototype to someone outside your building for an hour, a tunnel service
(e.g. Cloudflare Tunnel or ngrok) can give your running `python run.py` a temporary public HTTPS address.
Use **only the fictional demo data** for this, never real documents, and stop it after the demo.

## Moving your data to the server

The whole app state is the `data` folder. Make a zip with `python tools/backup.py`, copy it to the server,
unzip it into the server's `DATA_DIR`, start the app. (Start the server with a fresh `SECRET_KEY`;
everyone just signs in again.)

## Checklist before go-live

- [ ] IT/QA approval for where the app and documents live
- [ ] HTTPS working, `COOKIE_SECURE=1`
- [ ] `SECRET_KEY` set to a long random value (never committed to git)
- [ ] `ALLOWED_EMAIL_DOMAINS` set to the company domain
- [ ] First admin account created; demo accounts **not** loaded (don't run `server.seed` on the server)
- [ ] Daily backup scheduled and one restore tested
- [ ] Repository private
