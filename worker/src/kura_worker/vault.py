"""The vault file (phase 7, S5): the whole library in one zip the user keeps anywhere.

`vault.json` holds the items (with full text), the spaces and which items are in
them; `thumbs/<item id>.webp` holds the saved thumbnails. Devices, pairing keys
and API keys never go in: they live elsewhere and are left out on purpose.
Importing merges: what is missing is added, what is already here is kept.
"""

import io
import json
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .store import (
    ITEM_COLUMNS,
    SpaceCycleError,
    SpaceDeletedError,
    SpaceNotFoundError,
    Store,
    item_from_row,
)
from .thumbs import ThumbnailStore

FORMAT = 1
MAX_JSON_BYTES = 512_000_000
MAX_THUMB_BYTES = 5_000_000


class VaultError(ValueError):
    """The file is not a Kura vault this version can read."""


def export_vault(store: Store, thumbs: ThumbnailStore | None, folder: Path) -> Path:
    """Writes `kura-vault-<date>.zip` into `folder` and returns its path."""
    with store.read() as conn:
        rows = conn.execute(
            f"select {ITEM_COLUMNS}, content_md from items order by created_at"
        ).fetchall()
        items = [_exported(item_from_row(conn, row)) for row in rows]
        spaces = [
            dict(row)
            for row in conn.execute(
                "select id, name, created_at, parent_id from spaces order by created_at"
            )
        ]
    vault = {
        "format": FORMAT,
        "app_version": __version__,
        "exported_at": store.now(),
        "items": items,
        "spaces": spaces,
        # No user setting lives on the PC yet besides secrets, which stay out.
        "settings": {},
    }
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder / f"kura-vault-{stamp}.zip"
    partial = target.with_suffix(".part")
    with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("vault.json", json.dumps(vault, ensure_ascii=False))
        for item in items if thumbs else []:
            path = thumbs.path(item["id"])
            if path.exists():
                # Already compressed: stored as is.
                archive.write(path, f"thumbs/{item['id']}.webp", zipfile.ZIP_STORED)
    partial.replace(target)
    return target


def import_vault(
    store: Store, thumbs: ThumbnailStore | None, data: bytes
) -> dict[str, int]:
    """Merges a vault into the library. Raises VaultError for anything else."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        info = archive.getinfo("vault.json")
        if info.file_size > MAX_JSON_BYTES:
            raise VaultError("The vault is too large.")
        vault = json.loads(archive.read(info))
    except (
        zipfile.BadZipFile,
        zlib.error,
        OSError,
        KeyError,
        ValueError,
        RecursionError,
    ) as error:
        if isinstance(error, VaultError):
            raise
        raise VaultError("This file is not a Kura vault.") from error
    if not isinstance(vault, dict) or vault.get("format") != FORMAT:
        raise VaultError("This vault was made by a different Kura version.")

    spaces_added = 0
    records = _records(vault.get("spaces"))
    parents: list[tuple[str, str]] = []
    for space in records:
        try:
            _, created = store.create_space(str(space["name"]), str(space["id"]))
        except (KeyError, SpaceDeletedError):
            continue  # deleted here on purpose: it stays deleted
        spaces_added += created
        if created and space.get("parent_id"):
            # After every space exists, so a parent listed later is found.
            parents.append((str(space["id"]), str(space["parent_id"])))
    for space_id, parent_id in parents:
        try:
            store.move_space(space_id, parent_id)
        except (SpaceNotFoundError, SpaceCycleError, SpaceDeletedError):
            continue  # its parent is gone here: it stays at the top

    added = kept = 0
    for item in _records(vault.get("items")):
        try:
            is_new = store.import_item(item)
        except (KeyError, TypeError, ValueError):
            continue  # a damaged entry; the rest still comes in
        if not is_new:
            kept += 1
            continue
        added += 1
        item_id = str(item["id"])
        space_ids = [str(s) for s in item.get("space_ids") or []]
        if space_ids:
            store.set_item_spaces(item_id, space_ids)
        if thumbs:
            _restore_thumb(archive, thumbs, item_id)
    return {"items_added": added, "items_kept": kept, "spaces_added": spaces_added}


def _exported(item: dict[str, Any]) -> dict[str, Any]:
    item.pop("rev", None)  # revisions belong to each library
    return item


def _records(value: Any) -> list[dict[str, Any]]:
    return (
        [entry for entry in value if isinstance(entry, dict)]
        if isinstance(value, list)
        else []
    )


def _restore_thumb(
    archive: zipfile.ZipFile, thumbs: ThumbnailStore, item_id: str
) -> None:
    try:
        info = archive.getinfo(f"thumbs/{item_id}.webp")
        target = thumbs.path(item_id)
    except (KeyError, ValueError):
        return
    if info.file_size > MAX_THUMB_BYTES:
        return
    try:
        data = archive.read(info)
    except (zipfile.BadZipFile, zlib.error, OSError):
        return  # a damaged copy: the link's own thumbnail shows instead
    thumbs.restore(item_id, data, target)
