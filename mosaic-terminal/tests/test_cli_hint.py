"""CLI prints the one-line hint that network errors carry (SEC 403 -> set a contact)."""
from mt import cli, core


def test_cli_prints_hint_for_network_errors(monkeypatch, capsys):
    def boom(args):
        raise core._net_error("https://www.sec.gov/x", status=403)
    ap, _ = cli.build()
    monkeypatch.setattr(cli, "build", lambda: (ap, {}))
    ap.parse_args = lambda argv: type("A", (), {"func": staticmethod(boom)})()
    assert cli.main(["whatever"]) == 1
    err = capsys.readouterr().err
    assert "HTTP 403 forbidden from www.sec.gov" in err and "mosaic config contact" in err
