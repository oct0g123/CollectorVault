"""Photo storage and thumbnail generation.

Photos live on disk under ``$VAULT_HOME/photos/{item_id}/`` and are referenced
by relative path in the DB (so the data dir stays portable). On upload we write
the original and a 400px thumbnail via Pillow.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps

from .config import get_settings

THUMB_MAX = 400
# Pillow-decodable formats we accept; everything else is rejected.
ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".heif"}


class UnsupportedImage(Exception):
    pass


def _item_dir(item_id: int) -> Path:
    d = get_settings().photos_dir / str(item_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _rel(path: Path) -> str:
    """Path relative to VAULT_HOME, used as the stored reference and URL."""
    return str(path.relative_to(get_settings().home))


def save_photo(item_id: int, fileobj: BinaryIO, original_name: str) -> tuple[str, str]:
    """Save an uploaded image and its thumbnail.

    Returns ``(file_path, thumb_path)`` relative to VAULT_HOME. Raises
    :class:`UnsupportedImage` if the bytes aren't a decodable image.
    """
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise UnsupportedImage(f"Unsupported image type: {ext or '(none)'}")

    try:
        image = Image.open(fileobj)
        image.load()
    except Exception as exc:  # noqa: BLE001 - any decode failure is user error
        raise UnsupportedImage("File is not a readable image") from exc

    # Honour EXIF orientation so portrait phone photos aren't sideways.
    image = ImageOps.exif_transpose(image)

    stem = uuid.uuid4().hex
    dest_dir = _item_dir(item_id)

    # Normalise to a web-friendly format: keep PNG for transparency, else JPEG.
    if image.mode in ("RGBA", "LA", "P"):
        out_ext, pil_format = ".png", "PNG"
    else:
        image = image.convert("RGB")
        out_ext, pil_format = ".jpg", "JPEG"

    full_path = dest_dir / f"{stem}{out_ext}"
    thumb_path = dest_dir / f"{stem}_thumb{out_ext}"

    save_kwargs = {"quality": 88} if pil_format == "JPEG" else {}
    image.save(full_path, pil_format, **save_kwargs)

    thumb = image.copy()
    thumb.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
    thumb.save(thumb_path, pil_format, **save_kwargs)

    return _rel(full_path), _rel(thumb_path)


def delete_photo_files(*rel_paths: str | None) -> None:
    """Best-effort removal of stored files for a deleted photo row."""
    home = get_settings().home
    for rel in rel_paths:
        if not rel:
            continue
        try:
            (home / rel).unlink(missing_ok=True)
        except OSError:
            pass
