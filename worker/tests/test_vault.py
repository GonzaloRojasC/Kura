"""Vault export and import (phase 7, S5): one zip the user keeps wherever they like."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from starlette.testclient import TestClient

from kura_worker.server import create_app
from kura_worker.store import Store
from kura_worker.thumbs import ThumbnailStore
from kura_worker.vault import VaultError, export_vault, import_vault


def webp() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 36), (255, 85, 0)).save(buffer, "WEBP")
    return buffer.getvalue()


def filled(store: Store, thumbs: ThumbnailStore) -> tuple[str, str]:
    space, _ = store.create_space("Data engineering")
    item_id = store.capture("https://example.com/a", "web").item["id"]
    with store.write() as conn:
        conn.execute(
            "update items set status = 'done', title = 'A title', summary = 'A summary',"
            " content_md = 'Full text', metadata = json_object('thumb', ?) where id = ?",
            (thumbs.save(item_id, webp()), item_id),
        )
    store.set_item_spaces(item_id, [space["id"]])
    store.ensure_device("Phone", "device-token-value")
    return item_id, space["id"]


def test_export_writes_one_zip_with_library_full_text_spaces_and_thumbnails(
    store, tmp_path
):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    item_id, space_id = filled(store, thumbs)

    path = export_vault(store, thumbs, tmp_path / "Downloads")

    assert path.parent == tmp_path / "Downloads" and path.suffix == ".zip"
    with zipfile.ZipFile(path) as archive:
        vault = json.loads(archive.read("vault.json"))
        assert (
            archive.read(f"thumbs/{item_id}.webp") == thumbs.path(item_id).read_bytes()
        )
    assert vault["format"] == 1
    [item] = vault["items"]
    assert item["title"] == "A title" and item["content_md"] == "Full text"
    assert item["space_ids"] == [space_id]
    assert vault["spaces"] == [
        {
            "id": space_id,
            "name": "Data engineering",
            "created_at": vault["spaces"][0]["created_at"],
            "parent_id": None,
        }
    ]


def test_the_export_holds_no_secrets(store, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret-value")
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    filled(store, thumbs)
    with store.read() as conn:
        token_hashes = [
            row[0] for row in conn.execute("select token_hash from devices")
        ]

    path = export_vault(store, thumbs, tmp_path)

    raw = zipfile.ZipFile(path).read("vault.json").decode()
    assert "sk-secret-value" not in raw
    assert "Phone" not in raw and "device-token-value" not in raw
    assert all(token_hash not in raw for token_hash in token_hashes)


def test_import_restores_everything_into_an_empty_library(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    item_id, space_id = filled(store, thumbs)
    data = export_vault(store, thumbs, tmp_path).read_bytes()
    fresh = Store(tmp_path / "fresh.db")
    fresh_thumbs = ThumbnailStore(tmp_path / "fresh-thumbs")

    result = import_vault(fresh, fresh_thumbs, data)

    assert result == {"items_added": 1, "items_kept": 0, "spaces_added": 1}
    restored = fresh.get_item(item_id)
    assert restored["title"] == "A title" and restored["status"] == "done"
    assert restored["space_ids"] == [space_id]
    assert fresh_thumbs.version(item_id) == restored["metadata"]["thumb"]


def test_import_keeps_what_is_already_there(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    item_id, _ = filled(store, thumbs)
    data = export_vault(store, thumbs, tmp_path).read_bytes()
    with store.write() as conn:
        conn.execute("update items set title = 'Edited here' where id = ?", (item_id,))

    result = import_vault(store, thumbs, data)

    assert result == {"items_added": 0, "items_kept": 1, "spaces_added": 0}
    assert store.get_item(item_id)["title"] == "Edited here"


@pytest.mark.parametrize(
    "data",
    [b"not a zip", b""],
)
def test_import_refuses_a_file_that_is_not_a_vault(store, tmp_path, data):
    with pytest.raises(VaultError):
        import_vault(store, ThumbnailStore(tmp_path / "thumbs"), data)


def test_import_ignores_thumbnail_names_that_are_not_item_ids(store, tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "vault.json", json.dumps({"format": 1, "items": [], "spaces": []})
        )
        archive.writestr("thumbs/../../evil.webp", webp())
    thumbs = ThumbnailStore(tmp_path / "thumbs")

    import_vault(store, thumbs, buffer.getvalue())

    assert not (tmp_path / "evil.webp").exists()


def client_for(store, tmp_path, host="127.0.0.1"):
    app = create_app(
        store,
        thumbs=ThumbnailStore(tmp_path / "thumbs"),
        downloads_dir=tmp_path / "Downloads",
    )
    base = "http://127.0.0.1:8765" if host == "127.0.0.1" else "http://testserver"
    return TestClient(app, base_url=base, client=(host, 50000))


def test_the_desktop_exports_and_imports_through_the_api(store, tmp_path):
    store.create_space("Jobs")
    client = client_for(store, tmp_path)

    exported = client.post("/api/vault/export")

    assert exported.status_code == 200
    path = exported.json()["path"]
    assert path.startswith(str(tmp_path / "Downloads"))
    imported = client.post(
        "/api/vault/import",
        content=Path(path).read_bytes(),
        headers={"content-type": "application/zip"},
    )
    assert imported.status_code == 200
    assert imported.json() == {"items_added": 0, "items_kept": 0, "spaces_added": 0}
    assert client.post("/api/vault/import", content=b"junk").status_code == 400


def test_a_paired_phone_cannot_export_or_import(store, tmp_path):
    token = "device-token-value"
    store.ensure_device("Phone", token)
    remote = client_for(store, tmp_path, host="192.168.1.35")
    auth = {"authorization": f"Bearer {token}"}

    assert remote.post("/api/vault/export", headers=auth).status_code == 403
    assert (
        remote.post("/api/vault/import", content=b"x", headers=auth).status_code == 403
    )


def test_a_damaged_thumbnail_entry_does_not_stop_the_import(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    item_id, _ = filled(store, thumbs)
    data = bytearray(export_vault(store, thumbs, tmp_path).read_bytes())
    # Corrupt the stored thumbnail bytes inside the zip (its CRC no longer matches).
    start = data.find(b"RIFF")
    data[start + 20 : start + 30] = b"\x00" * 10
    fresh = Store(tmp_path / "fresh.db")

    result = import_vault(fresh, ThumbnailStore(tmp_path / "fresh-thumbs"), bytes(data))

    assert result["items_added"] == 1
    assert fresh.get_item(item_id)["space_ids"]


def test_subspaces_survive_a_vault_round_trip(store, tmp_path):
    from kura_worker.store import Store
    from kura_worker.vault import export_vault, import_vault

    parent, _ = store.create_space("Cocina")
    store.create_space("Postres", parent_id=parent["id"])
    data = export_vault(store, None, tmp_path / "out").read_bytes()

    other = Store(tmp_path / "other.db")
    import_vault(other, None, data)

    spaces = {s["name"]: s for s in other.list_spaces()["spaces"]}
    assert spaces["Postres"]["parent_id"] == parent["id"]
    other.close()
