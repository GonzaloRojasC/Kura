import pytest

from kura_worker import __version__, main
from kura_worker.server import load_or_create_token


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
