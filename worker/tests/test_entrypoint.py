import json
from typing import ClassVar

import pytest

from kura_worker import __version__, cli, main
from kura_worker.server import load_or_create_token
from kura_worker.store import Store


def test_version_flag_prints_the_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_token_prints_the_device_token_and_keeps_it_between_runs(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("KURA_DATA_DIR", str(tmp_path / "data"))

    main(["token"])
    first = capsys.readouterr().out.strip()
    main(["token"])
    second = capsys.readouterr().out.strip()

    assert len(first) >= 32
    assert first == second == (tmp_path / "data" / "token").read_text().strip()
    assert load_or_create_token(tmp_path / "data") == first


def test_import_supabase_needs_a_database_url(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KURA_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(SystemExit) as exit_info:
        main(["import-supabase"])

    assert exit_info.value.code == 2
    assert "DATABASE_URL" in capsys.readouterr().err


def test_a_bad_setting_exits_with_a_clear_message(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KURA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KURA_PORT", "nope")

    with pytest.raises(SystemExit) as exit_info:
        main(["token"])

    assert exit_info.value.code == 2
    assert "KURA_PORT" in capsys.readouterr().err


def test_a_blank_token_file_gets_a_new_token(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "token").write_text("  \n", encoding="utf-8")
    token = load_or_create_token(data)
    assert len(token) >= 32
    assert (data / "token").read_text(encoding="utf-8").strip() == token


def test_the_token_command_still_prints_a_token_that_works(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("KURA_DATA_DIR", str(tmp_path))

    main(["token"])
    token = capsys.readouterr().out.strip()

    store = Store(tmp_path / "kura.db")
    assert store.verify_token(token) is True
    assert [d["name"] for d in store.list_devices()] == ["Legacy device"]
    store.close()


def test_the_token_help_says_it_is_the_legacy_token(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])

    assert "legacy token" in capsys.readouterr().out


class FakeAnnouncer:
    events: ClassVar[list[str]] = []

    def __init__(self, *args, **kwargs):
        FakeAnnouncer.events.append("create")

    def start(self):
        FakeAnnouncer.events.append("start")

    def close(self):
        FakeAnnouncer.events.append("close")


@pytest.fixture
def serve_nothing(monkeypatch):
    """Runs `kura-server run` up to the point of serving, without any socket."""
    configs = []

    async def serve(self, sockets=None):
        configs.append(self.config)

    FakeAnnouncer.events = []
    monkeypatch.setattr("uvicorn.Server.serve", serve)
    monkeypatch.setattr(cli, "open_sockets", lambda port, lan: [])
    monkeypatch.setattr(cli, "Announcer", FakeAnnouncer)
    return configs


@pytest.mark.parametrize("stored", ["old-phone-token", "  ", None])
def test_starting_imports_an_existing_token_once(
    tmp_path, monkeypatch, serve_nothing, stored
):
    monkeypatch.setenv("KURA_DATA_DIR", str(tmp_path))
    if stored is not None:
        (tmp_path / "token").write_text(stored, encoding="utf-8")

    main(["run", "--no-worker"])
    main(["run", "--no-worker"])

    store = Store(tmp_path / "kura.db")
    expected = ["Legacy device"] if stored and stored.strip() else []
    assert [d["name"] for d in store.list_devices()] == expected
    if expected:
        assert store.verify_token(stored) is True
    store.close()
    assert serve_nothing[0].proxy_headers is False


@pytest.mark.parametrize(
    "lan, events", [("1", ["create", "start", "close"]), ("0", [])]
)
def test_kura_lan_zero_turns_the_announcement_off(
    tmp_path, monkeypatch, serve_nothing, lan, events
):
    monkeypatch.setenv("KURA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KURA_LAN", lan)

    main(["run", "--no-worker"])

    assert FakeAnnouncer.events == events


def test_pair_prints_a_code_and_the_qr_and_devices_lists_them(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("KURA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "lan_addresses", lambda: ["192.168.1.5"])

    main(["pair"])
    out = capsys.readouterr().out
    qr = json.loads(out.strip().splitlines()[-1])
    assert qr["code"] in out.splitlines()[0]
    assert (qr["kura"], qr["addrs"], qr["port"]) == (1, ["192.168.1.5"], 8765)

    main(["devices"])
    assert "No paired devices" in capsys.readouterr().out
    store = Store(tmp_path / "kura.db")
    store.redeem_pairing_code(qr["code"], "Pixel")
    store.close()
    main(["devices"])
    assert "Pixel" in capsys.readouterr().out
