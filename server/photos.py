"""Item photos: save them and compare them with the previous receipt of the same part.

The comparison uses a "perceptual hash": a 64-bit fingerprint of what the picture looks like.
Two photos of the same product give close fingerprints; the distance says how different they are.
It can flag "this looks different from last time" - it can't prove it's the same item,
so a big difference only asks the inspector to look, it never fails a receipt by itself.
"""
from pathlib import Path

import imagehash
from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError


def save_photo(upload, *subfolders, name="photo"):
    """Save an uploaded image as <name>.jpg (max 1600 px). Returns (relative path, hash)."""
    if not upload or not upload.filename:
        return None, None
    try:
        img = Image.open(upload.stream)
        img = ImageOps.exif_transpose(img).convert("RGB")   # phone photos: apply rotation
    except (UnidentifiedImageError, OSError):
        raise ValueError("The photo must be an image file (JPG, PNG, ...)")
    img.thumbnail((1600, 1600))

    data_dir = Path(current_app.config["DATA_DIR"])
    folder = data_dir.joinpath(*map(str, subfolders))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}.jpg"
    img.save(target, "JPEG", quality=85)
    return target.relative_to(data_dir).as_posix(), str(imagehash.phash(img))


def distance(hash_a, hash_b):
    return imagehash.hex_to_hash(hash_a) - imagehash.hex_to_hash(hash_b)
