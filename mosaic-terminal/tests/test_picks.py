"""Picks ledger: pure functions on fake price dicts, offline."""
import os
import time

import pytest

from mt.app import mcp, picks, project

CSV = 'pick_date,ticker,why\n2026-12-04,AA,"Reason one. Risk: binary."\n2026-12-04,BB,"No risk text"\n2026-12-11,CC,"Why. Risk: x; y."\nbad,ZZ,"skip"\n'


def _px(vals, start="2026-12-01"):
    import datetime as dt
    d = dt.date.fromisoformat(start)
    out = {}
    for v in vals:
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        out[d.isoformat()] = v
        d += dt.timedelta(days=1)
    return out


def test_split_why():
    assert picks.split_why("Because. Risk: it fails.") == ("Because.", "it fails.")
    assert picks.split_why("No risk") == ("No risk", "")


def test_parse_skips_bad_rows():
    rows = picks.parse(CSV)
    assert [r["ticker"] for r in rows] == ["AA", "BB", "CC"]
    assert rows[0]["risk"] == "binary." and rows[1]["risk"] == ""
    assert [d for d, _ in picks.group(rows)] == ["2026-12-11", "2026-12-04"]


def test_add_bdays_skips_weekends():
    assert picks.add_bdays("2026-12-11", 5) == "2026-12-18"
    assert picks.add_bdays("2026-12-11", 10) == "2026-12-25"


def test_horizon_and_score_matured_and_pending():
    c = _px([100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122])    # 12 trading days from 2026-12-01
    d0 = "2026-12-01"
    assert picks.horizon_ret(c, d0, 5) == pytest.approx(0.10)
    assert picks.horizon_ret(c, "2026-12-10", 5) is None
    prices = {"AA": c, "BB": _px([50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61]), "QQQ": _px([100] * 6 + [105] * 6), "SPY": _px([100] * 12)}
    sc = picks.score_batch(d0, ["AA", "BB"], prices)
    assert sc[5]["status"] == "matured" and sc[5]["picks_pct"] == pytest.approx(10.0) and sc[5]["qqq_pct"] == 0.0
    assert sc[5]["excess_qqq_pts"] == pytest.approx(10.0) and sc[10]["status"] == "matured"
    late = picks.score_batch("2026-12-11", ["AA"], prices)
    assert late[5] == {"status": "pending", "matures": "2026-12-18"}


def test_evidence_t_and_caveat():
    ev = picks.evidence([{5: {"status": "matured", "excess_qqq_pts": x}} for x in (1.0, 2.0, 3.0)] + [{5: {"status": "pending"}}])
    h = ev["horizons"]["5"]
    assert h["matured"] == 3 and h["mean_excess_qqq_pts"] == 2.0 and h["t"] == pytest.approx(3.46, abs=0.01)
    assert ev["horizons"]["10"]["matured"] == 0 and ev["line"].startswith("UNPROVEN: paper only until >=12")


def test_build_with_fake_prices_and_bundled_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path))
    monkeypatch.setattr(picks, "_fetch_feed", _down)
    rows, origin, _ = picks.load()
    assert origin == "bundled" and {r["ticker"] for r in rows} >= {"MU", "AMAT", "KLAC", "MSFT", "AAPL"} and all(r["risk"] for r in rows)
    d = tmp_path / "picker-2026-12-11"
    d.mkdir()
    (d / "picks.csv").write_text(CSV)
    rows, origin, _ = picks.load()
    assert origin == "project" and len(rows) == 3
    px = {s: _px([100, 100, 100, 100, 103]) for s in ("AA", "BB", "CC", "QQQ", "SPY")}
    px["AA"] = _px([100, 100, 100, 100, 110])
    out = picks.build(prices=px)
    assert out["caveat"].startswith("UNPROVEN") and out["batches"][0]["latest"] is True
    b = out["batches"][1]
    aa = b["picks"][0]
    assert aa["ret_pct"] == 10.0 and aa["vs_qqq_pts"] == 7.0 and aa["status"] == "AHEAD"
    assert b["score"]["5"]["status"] == "pending"


def test_build_fails_soft(tmp_path, monkeypatch):
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path))
    monkeypatch.setattr(picks.market, "bars", lambda *a, **k: (_ for _ in ()).throw(picks.MTError("down")))
    out = picks.build()
    assert out["warnings"] and all(p["status"] == "NO DATA" for p in out["batches"][0]["picks"])


def test_mcp_tool_registered():
    names = [t[0] for t in mcp.TOOLS]
    assert "mosaic_picks" in names
    desc = dict((t[0], t[1]) for t in mcp.TOOLS)["mosaic_picks"]
    assert "UNPROVEN" in desc


def test_load_survives_missing_bundled_and_reads_bom(tmp_path, monkeypatch):
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path))
    monkeypatch.setattr(picks, "BUNDLED", tmp_path / "nope.csv")
    monkeypatch.setattr(picks, "_fetch_feed", _down)
    rows, origin, warns = picks.load()          # partial update dropped the bundled file: seed, never empty
    assert rows and origin == "seed" and any("unreachable" in w for w in warns)
    d = tmp_path / "picker-2026-12-11"
    d.mkdir()
    (d / "picks.csv").write_bytes(b"\xef\xbb\xbf" + CSV.encode("utf-8"))   # Excel/Notepad BOM must not eat the first header
    rows, origin, _ = picks.load()
    assert origin == "project" and len(rows) == 3


def _down():
    raise picks.MTError("offline")


FEED = "pick_date,ticker,why\n2026-12-12,ZZ,\"Because. Risk: x\"\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    return tmp_path


def test_feed_success_writes_cache_then_uses_fresh_cache(home, monkeypatch):
    calls = []
    monkeypatch.setattr(picks, "_fetch_feed", lambda: calls.append(1) or FEED)
    rows, origin, warns = picks.load()
    assert origin == "live" and rows[0]["ticker"] == "ZZ" and warns == [] and (home / "data" / "picks_feed.csv").exists()
    monkeypatch.setattr(picks, "_fetch_feed", _down)
    rows, origin, _ = picks.load()
    assert origin == "cached" and len(calls) == 1 and rows[0]["ticker"] == "ZZ"


def test_feed_fail_uses_stale_cache(home, monkeypatch):
    monkeypatch.setattr(picks, "_fetch_feed", lambda: FEED)
    picks.load()
    old = time.time() - 7 * 3600
    os.utime(home / "data" / "picks_feed.csv", (old, old))
    monkeypatch.setattr(picks, "_fetch_feed", _down)
    rows, origin, warns = picks.load()
    assert origin == "cached" and rows[0]["ticker"] == "ZZ" and warns == []


def test_no_cache_falls_to_bundled_with_note(home, monkeypatch):
    monkeypatch.setattr(picks, "_fetch_feed", _down)
    rows, origin, warns = picks.load()
    assert origin == "bundled" and len(rows) >= 5 and any("unreachable" in w for w in warns)


def test_bundled_missing_falls_to_seed(home, monkeypatch):
    monkeypatch.setattr(picks, "_fetch_feed", _down)
    monkeypatch.setattr(picks, "BUNDLED", home / "nope.csv")
    rows, origin, warns = picks.load()
    assert origin == "seed" and {r["ticker"] for r in rows} >= {"MU", "AAPL"} and warns


def test_project_folder_wins_over_feed(home, monkeypatch):
    d = home / "home" / "picker-2026-12-11"
    d.mkdir(parents=True)
    (d / "picks.csv").write_text(CSV)
    monkeypatch.setattr(picks, "_fetch_feed", lambda: pytest.fail("feed must not be fetched"))
    assert picks.load()[1] == "project"


@pytest.mark.parametrize("bad", ["", "<html>404</html>", "a,b,c\n1,2,3\n", "pick_date,ticker,why\n", "pick_date,ticker,why\nnot-a-date,X,y\n"])
def test_malformed_feed_ignored(home, monkeypatch, bad):
    monkeypatch.setattr(picks, "_fetch_feed", lambda: bad)
    rows, origin, _ = picks.load()
    assert origin == "bundled" and not (home / "data" / "picks_feed.csv").exists()


def test_seed_matches_bundled():
    from mt.app import picks_seed
    assert picks.parse(picks_seed.SEED_CSV) == picks.parse(picks.BUNDLED.read_text("utf-8-sig"))
