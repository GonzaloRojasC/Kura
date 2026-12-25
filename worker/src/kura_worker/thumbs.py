"""Thumbnails kept on the PC (phase 7, S1): social CDN links expire, a local copy does not.

Each item has at most one file, `<data_dir>/thumbs/<item id>.webp`, at most 640 px
wide. Its version (a short hash of the file) goes into `metadata.thumb`, so
clients can cache the image for good and still notice a new one.
"""

import hashlib
import io
import logging
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

if TYPE_CHECKING:
    from .store import Store

log = logging.getLogger(__name__)

MAX_SIZE = (640, 1280)
QUALITY = 78
# Images come from third-party sites: only decoders for common web formats run.
FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "AVIF")
# Item ids are UUIDs or client-chosen ids of the same shape; nothing else names a file.
_SAFE_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


class ThumbnailStore:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def path(self, item_id: str) -> Path:
        """Raises ValueError for an id that could point outside the folder."""
        if not _SAFE_ID.match(item_id):
            raise ValueError(f"not an item id: {item_id!r}")
        return self._folder / f"{item_id}.webp"

    def save(self, item_id: str, data: bytes) -> str:
        """Compresses `data` (any image Pillow reads) and returns its version.

        Raises OSError (Pillow's UnidentifiedImageError included) when it is not an image.
        """
        with Image.open(io.BytesIO(data), formats=_available(FORMATS)) as image:
            image.load()
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            image.thumbnail(MAX_SIZE)
            buffer = io.BytesIO()
            image.save(buffer, "WEBP", quality=QUALITY, method=4)
        output = buffer.getvalue()
        target = self.path(item_id)
        self._folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part")
        partial.write_bytes(output)
        os.replace(partial, target)
        return _version(output)

    def restore(self, item_id: str, data: bytes, target: Path | None = None) -> bool:
        """Writes a copy from a vault unchanged (so its version still matches), if it is an image."""
        try:
            with Image.open(io.BytesIO(data), formats=("WEBP",)) as image:
                image.verify()
        except Exception:  # noqa: BLE001 - not an image: skip it
            return False
        target = target or self.path(item_id)
        self._folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part")
        partial.write_bytes(data)
        os.replace(partial, target)
        return True

    def version(self, item_id: str) -> str | None:
        target = self.path(item_id)
        return _version(target.read_bytes()) if target.exists() else None

    def prune(self, store: "Store") -> int:
        """Deletes the files of items that no longer exist; returns how many."""
        if not self._folder.exists():
            return 0
        with store.read() as conn:
            known = {row[0] for row in conn.execute("select id from items")}
        removed = 0
        for file in self._folder.glob("*.webp"):
            if file.stem not in known:
                file.unlink(missing_ok=True)
                removed += 1
        return removed


def _available(formats: tuple[str, ...]) -> tuple[str, ...]:
    """The formats this Pillow build can open (AVIF needs a recent one)."""
    Image.init()
    return tuple(name for name in formats if name in Image.OPEN)


def _version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]
