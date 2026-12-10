from kura_worker import __version__, main


def test_main_reports_version(capsys):
    main()

    assert __version__ in capsys.readouterr().out
