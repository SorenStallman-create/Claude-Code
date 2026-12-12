"""mt picks CLI: offline, fake prices (no network)."""
import datetime as dt
import json

from mt import cli
from mt.app import picks as P

CSV = 'pick_date,ticker,why\n2026-12-04,AA,"Reason one. Risk: binary."\n2026-12-11,CC,"Why. Risk: x."\n'


def _px(vals, start="2026-12-01"):
    d, out = dt.date.fromisoformat(start), {}
    for v in vals:
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        out[d.isoformat()] = v
        d += dt.timedelta(days=1)
    return out


PRICES = {"AA": _px([100] * 4 + [110] * 7), "CC": _px([100] * 10 + [95]),
          "QQQ": _px([100] * 4 + [102] * 7), "SPY": _px([100] * 11)}   # 11 sessions, 2026-12-01 .. 12-15


def _patch(monkeypatch, prices):
    monkeypatch.setattr(P, "load", lambda: (P.parse(CSV), "bundled", []))
    real = P.build
    monkeypatch.setattr(P, "build", lambda: real(prices))


def test_default_latest_only_text(monkeypatch, capsys):
    _patch(monkeypatch, PRICES)
    monkeypatch.setenv("NO_COLOR", "1")
    assert cli.main(["picks"]) == 0
    out = capsys.readouterr().out
    assert "Batch 2026-12-11 (latest)" in out and "2026-12-04" not in out.split("Batch")[1]
    assert "CC" in out and "BEHIND" in out and "-" in out and "AHEAD" not in out
    assert "why: Why." in out and "risk: x." in out and "PENDING (matures" in out
    assert "UNPROVEN" in out and "Source:" in out and "\x1b[" not in out


def test_all_and_signs(monkeypatch, capsys):
    _patch(monkeypatch, PRICES)
    monkeypatch.setenv("NO_COLOR", "1")
    assert cli.main(["picks", "--all"]) == 0
    out = capsys.readouterr().out
    assert "Batch 2026-12-04" in out and "AHEAD" in out and "+" in out


def test_json(monkeypatch, capsys):
    _patch(monkeypatch, PRICES)
    assert cli.main(["picks", "--json", "--all"]) == 0
    o = json.loads(capsys.readouterr().out)
    assert [b["pick_date"] for b in o["batches"]] == ["2026-12-11", "2026-12-04"] and o["caveat"].startswith("UNPROVEN") and "retrieved_utc" in o


def test_offline_fails_soft(monkeypatch, capsys):
    _patch(monkeypatch, {})
    monkeypatch.setenv("NO_COLOR", "1")
    assert cli.main(["picks"]) == 0
    out = capsys.readouterr().out
    assert "PENDING" in out and "UNPROVEN" in out
