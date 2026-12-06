"""Settings for the checks. Change a number here and restart the app."""

# Expiration: less than this many months left -> "Needs confirmation"; already expired -> Discrepancy
EXPIRATION_WARNING_MONTHS = 2

# Photo comparison: perceptual-hash distance (0 = identical, 64 = completely different).
# At or below this value the photo "looks the same" as the last passed receipt of the part.
# Two phone photos of the same product usually differ by 5-20; a different product is usually 30+.
PHOTO_SIMILAR_MAX_DISTANCE = 20

# A PDF with fewer text characters than this is treated as a scan (no searchable text).
MIN_PDF_TEXT_CHARS = 20
