"""Settings. Numbers for the checks are here; deployment settings come from environment variables
(so the same code runs on a PC and on a server - see DEPLOY.md)."""
import os

# ---------------------------------------------------------------- checks
# Expiration: less than this many months left -> "Needs confirmation"; already expired -> Discrepancy
EXPIRATION_WARNING_MONTHS = 2

# Photo comparison: perceptual-hash distance (0 = identical, 64 = completely different).
# At or below this value the photo "looks the same" as the last passed receipt of the part.
# Two phone photos of the same product usually differ by 5-20; a different product is usually 30+.
PHOTO_SIMILAR_MAX_DISTANCE = 20

# A PDF with fewer text characters than this is treated as a scan (no searchable text).
MIN_PDF_TEXT_CHARS = 20

# ---------------------------------------------------------------- accounts
PASSWORD_MIN_LENGTH = 8
MAX_FAILED_LOGINS = 5           # then the account is locked for LOCK_MINUTES
LOCK_MINUTES = 15
RESET_LINK_HOURS = 24           # "forgot password" link lifetime
INVITE_LINK_DAYS = 7            # link an admin creates for a new user

# Only these email domains may create an account, e.g. "lifenethealth.org".
# Comma-separated; empty = anyone. SET THIS before putting the app on the internet.
ALLOWED_EMAIL_DOMAINS = [d.strip().lower().lstrip("@")
                         for d in os.environ.get("ALLOWED_EMAIL_DOMAINS", "").split(",") if d.strip()]

# Public address of the app, used in emailed links, e.g. "https://inspection.example.org".
# Empty = use the address the browser used.
BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")

# ---------------------------------------------------------------- email (password reset links)
# Leave SMTP_HOST empty to turn email off: then an admin creates reset links on the Users page.
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", SMTP_USER)
