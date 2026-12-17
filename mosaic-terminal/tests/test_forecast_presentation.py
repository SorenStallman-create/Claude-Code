"""Forecast entry points preserve provider, price basis and original capture time."""
import datetime as dt
import json
import shutil
import subprocess
import time

import numpy as np
import pytest

from mt import cli, mosaic, predict as P
from mt.app import server
from mt.core import MTError


def sample(provider="Equibles"):
    start = dt.date(2020, 1, 2)
    dates = [start + dt.timedelta(days=i) for i in range(2100) if mosaic.is_session(start + dt.timedelta(days=i))][:1300]
    r = np.random.default_rng(63).normal(0.0002, 0.01, len(dates))
    d = P.make_series(dates, 100 * np.exp(r.cumsum()), symbol="QQQ")
    d.update(provider=provider, basis="split-close-and-total-return", source=provider + " settled daily prices",
             retrieved_utc="2026-12-17T21:12:00Z", stale=False, log_eligible=True)
    return d


def test_cli_forecast_shows_original_capture_and_marks_stale(monkeypatch, capsys):
    d = sample()
    d.update(stale=True, warnings=["STALE: all feeds unavailable"])
    monkeypatch.setattr(P, "load_series", lambda _: d)
    monkeypatch.setattr(P, "cached_eval", lambda *a: None)
    cli.main(["forecast", "QQQ", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["provider"] == "Equibles" and out["stale"]
    assert out["source"] == d["source"] and out["retrieved_utc"] == d["retrieved_utc"]
    assert out["history"]["dates"][-1] == out["as_of"]
    assert out["history_coverage"]["bars"] == 1300


def test_eval_cache_changes_when_same_dates_prices_or_provider_change(monkeypatch, tmp_path):
    d = sample()
    calls = []
    monkeypatch.setattr(P, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(P, "evaluate", lambda *_a, **_k: {"probe": calls.append(None) or len(calls)})
    assert P.cached_eval(d, 21) == P.cached_eval(d, 21) == {"probe": 1}
    revised = dict(d, adj=d["adj"].copy())
    revised["adj"][23] *= 0.999
    assert P.cached_eval(revised, 21) == {"probe": 2}
    assert P.cached_eval(dict(revised, provider="Yahoo"), 21) == {"probe": 3}


def test_app_never_replays_old_unversioned_forecast_or_persists_stale(monkeypatch):
    q = {"sym": "QQQ", "h": "21"}
    key = ("fc", P.FORECAST_INPUT_VERSION, "QQQ", 21)
    server._cache.clear()
    server._disk_save(("fc", "QQQ", 21), {"price": -100})
    def unavailable(_):
        raise MTError("provider outage")
    monkeypatch.setattr(P, "load_series", unavailable)
    with pytest.raises(MTError, match="provider outage"):
        server.ep_forecast(q)

    d = sample()
    d["fresh_until_epoch"] = time.time() + 120
    monkeypatch.setattr(P, "cached_eval", lambda *a: None)
    monkeypatch.setattr(P, "load_series", lambda _: d)
    fresh = server.envelope(server.ep_forecast(q))
    assert not fresh.get("stale") and fresh["source"] == d["source"]
    saved = server._disk_load(key)
    server._cache.clear()  # simulate app restart
    monkeypatch.setattr(P, "load_series", lambda _: {**d, "stale": True})
    assert server.envelope(server.ep_forecast(q))["stale"]
    assert key not in server._cache and server._disk_load(key) == saved
    monkeypatch.setattr(P, "load_series", unavailable)
    restored = server.envelope(server.ep_forecast(q))
    assert restored["stale"] and restored["data"]["retrieved_utc"] == d["retrieved_utc"]
    assert d["retrieved_utc"] in restored["warnings"][-1]


def test_expired_memory_forecast_not_current_even_within_ttl(monkeypatch):
    key = ("fc", P.FORECAST_INPUT_VERSION, "QQQ", 21)
    now = time.time()
    server._cache[key] = now, {"price": -100, "fresh_until_epoch": now - 1}
    def unreachable(_):
        raise MTError("provider outage")
    monkeypatch.setattr(P, "load_series", unreachable)
    with pytest.raises(MTError, match="provider outage"):
        server.ep_forecast({"sym": "QQQ", "h": "21"})
    server._cache.pop(key, None)


def test_ledger_gates_stale_and_expired_origins_and_scores_same_basis(monkeypatch):
    d = sample()
    origin = P.slice_series(d, 1100)
    first, end = P._log_window(origin["dates"][-1].astype(dt.date), "Equibles")
    monkeypatch.setattr(P, "time_now", lambda: first + 1)
    for flags, expected in [({"stale": True}, "stale"), ({"log_eligible": False}, "validated window"),
                            ({"log_eligible": True, "log_until_epoch": first}, "next session")]:
        with pytest.raises(MTError, match=expected):
            P.log_forecast({**origin, **flags})
    assert not P.ledger_path().exists()
    e, new = P.log_forecast({**origin, "log_eligible": True, "log_until_epoch": end})
    assert new and e["input_version"] == P.FORECAST_INPUT_VERSION
    assert P.score_ledger([e], {"QQQ": d})["n_matured"] == 1
    assert P.score_ledger([e], {"QQQ": dict(d, provider="Yahoo")})["n_pending"] == 1
    assert P.score_ledger([e], {"QQQ": dict(d, basis="price-only")})["n_pending"] == 1
    hole = {**d, **{k: np.delete(d[k], 1100) for k in ("dates", "close", "adj")}}
    assert "session" in P.score_ledger([e], {"QQQ": hole})["pending"][0]["reason"]
    for timestamp in (None, dt.datetime.fromtimestamp(end, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      dt.datetime.fromtimestamp(first - 1, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")):
        assert "verified forward window" in P.score_ledger([dict(e, logged_utc=timestamp)], {"QQQ": d})["pending"][0]["reason"]
    legacy = {k: v for k, v in e.items() if k not in ("provider", "basis", "input_version")}
    assert P.score_ledger([legacy], {"QQQ": d})["n_pending"] == 1

    calls = []
    def load(sym, *, provider=None):
        calls.append((sym, provider))
        return d
    monkeypatch.setattr(P, "load_series", load)
    assert P.score_ledger([e], P.load_ledger_series([e]))["n_matured"] == 1
    assert calls == [("QQQ", "Equibles")]


def test_forward_endpoint_does_not_save_outage_as_healthy(monkeypatch):
    d = sample()
    origin = {**P.slice_series(d, 1100), "log_eligible": True}
    first, _ = P._log_window(origin["dates"][-1].astype(dt.date), "Equibles")
    monkeypatch.setattr(P, "time_now", lambda: first + 1)
    P.log_forecast(origin, 21)
    key = ("fwd", P.FORECAST_INPUT_VERSION)
    server._cache.pop(key, None)
    monkeypatch.setattr(P, "load_ledger_series", lambda _: {("QQQ", "Equibles"): d})
    assert server.ep_forward({})["n_matured"] == 1
    stable = server._disk_load(key)
    server._cache.pop(key, None)
    monkeypatch.setattr(P, "load_ledger_series", lambda _: {})
    out = server.envelope(server.ep_forward({}))
    assert out["stale"] and out["data"]["n_pending"] == 1 and "Equibles" in out["warnings"][-1]
    assert key not in server._cache and server._disk_load(key) == stable


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_browser_ignores_legacy_forecast_cache_and_expires_new_observations():
    script = """
import assert from 'node:assert/strict';
globalThis.location = {search:''};
const path = '/api/forecast?sym=QQQ';
const entries = new Map([['mosaic.c.' + path, '{"t":1000,"env":{"ok":true}}']]);
globalThis.localStorage = {
  getItem: (p) => entries.get(p) ?? null, setItem: (p,x) => entries.set(p,x),
  removeItem: (p) => entries.delete(p), get length() { return entries.size; },
  key: (i) => [...entries.keys()][i]
};
const {get,put,fresh} = await import('./cache.js');
const {fanSeries} = await import('./fan.js');
Date.now = () => 1500;
assert.equal(get(path), null);
put(path, {ok:true,data:{fresh_until_epoch:2}});
assert.ok(fresh(path));
Date.now = () => 2000;
assert.equal(fresh(path), null);
assert.equal(get(path).env.stale, true);
const data = {as_of:'2026-12-04', price:100, horizon_days:1, fan:{days:[1],p50:[101]},
              history:{dates:['2026-12-03','2026-12-04'],close:[99,100]}};
assert.deepEqual(fanSeries(data,{dates:['2026-12-04'],close:[200]}).actual,[99,100,null]);
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=server.STATIC, check=True, timeout=15)
