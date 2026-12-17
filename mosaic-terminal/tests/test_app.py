"""App backend tests: offline (synthetic series, no network)."""
import json
import shutil
import subprocess
import threading
import urllib.error
import urllib.request

import numpy as np
import pytest

from mt import predict as P
from mt.app import lab, server


def _dates(n):
    d = np.arange(np.datetime64("2004-01-01"), np.datetime64("2004-01-01") + np.timedelta64(int(n * 1.5), "D"))
    return d[np.array([x.astype(object).weekday() < 5 for x in d])][:n]


def _series(n=2200, seed=5, mu=0.0004):
    r = np.random.default_rng(seed).normal(mu, 0.011, n)
    return P.make_series(_dates(n), 100 * np.cumprod(1 + r), symbol="SYN")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MT_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("MT_CACHE", str(tmp_path / "cache"))
    d = _series()
    monkeypatch.setattr(lab, "load_data", lambda sym, cash: (d, np.full(len(d["adj"]), 0.02 / 252) if cash == "tbill" else None))
    server._cache.clear()
    return d


@pytest.fixture
def srv():
    s = server.make_server(0)
    port = s.server_address[1]
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield port
    s.shutdown()
    s.server_close()


def call(port, path, method="GET", body=None, headers=None, host=None):
    h = {"Host": host or f"127.0.0.1:{port}"}
    h.update(headers or {})
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def jget(port, path):
    st, _, b = call(port, path)
    return st, json.loads(b)


# ---------------------------------------------------------------- engine
def test_buyhold_matches_benchmark():
    r = lab.run("buyhold", "SYN", start=2004, record=False)
    assert r["verdict"] == "BASELINE"
    assert abs(r["stats"]["full"]["cagr_pct"] - r["stats"]["full"]["bench_cagr_pct"]) < 1e-6
    assert r["series"]["equity"][0] == 1.0 and len(r["series"]["dates"]) == len(r["series"]["equity"])
    assert r["leak_check"]["ok"]


def test_stats_match_predict_engine(isolated):
    d = isolated
    c = np.full(len(d["adj"]), 0.02 / 252)
    ref = P.run_backtest(d, "trend200", 2004, 5.0, c)
    r = lab.run("trend200", "SYN", start=2004, cost_bps=5.0, cash="tbill", record=False)
    for k in ("develop", "unseen", "full"):
        assert r["stats"][k]["cagr_pct"] == pytest.approx(ref[k]["strategy"]["cagr_pct"], abs=1e-3)
        assert r["stats"][k]["excess_vs_matched_pt"] == pytest.approx(ref[k]["excess_vs_matched_pt"], abs=1e-3)
    assert r["p_value"] == pytest.approx(ref["p_value"])


def test_leak_detected_and_forces_fail(tmp_path):
    code = ("import numpy as np\nNAME='Peeker'\nSYMBOL='SYN'\ndef signal(d):\n"
            "    a=d['adj']; out=np.full(len(a),np.nan); out[:-1]=(a[1:]>a[:-1]).astype(float); out[-1]=1.0; return out\n")
    lab.add_plugin_code("Peeker", code)
    r = lab.run("peeker", "SYN", start=2004, record=False)
    assert not r["leak_check"]["ok"] and r["leak_check"]["mismatches"]
    assert r["verdict"] == "FAIL" and "LEAK" in r["verdict_reason"]


def test_margin_costs_reduce_return():
    code = "import numpy as np\ndef signal(d):\n    return np.full(len(d['adj']),1.5)\n"
    lab.add_plugin_code("Lev15", code)
    cheap = lab.run("lev15", "SYN", start=2004, margin_rate=0.0, record=False)
    dear = lab.run("lev15", "SYN", start=2004, margin_rate=0.113, record=False)
    assert dear["stats"]["full"]["cagr_pct"] < cheap["stats"]["full"]["cagr_pct"]
    assert max(dear["series"]["exposure"]) == 1.5


def test_exposure_clipped():
    lab.add_plugin_code("Big", "import numpy as np\ndef signal(d):\n    return np.full(len(d['adj']),3.0)\n")
    r = lab.run("big", "SYN", start=2004, record=False)
    assert max(r["series"]["exposure"]) == 1.5 and any("clipped" in w for w in r["warnings"])


def test_after_tax_below_pretax_and_taxes_paid():
    r = lab.run("trend200", "SYN", start=2004, record=False)
    at = r["after_tax"]
    assert at["tax_paid_pct_of_final"] > 0
    assert at["cagr_pct"] < r["stats"]["full"]["cagr_pct"]
    assert r["series"]["equity_after_tax"][-1] < r["series"]["equity"][-1]
    assert lab.run("trend200", "SYN", start=2004, tax=False, record=False)["after_tax"] is None


def test_trials_recorded_once():
    lab.run("trend200", "SYN", start=2004)
    n1 = P.count_trials()
    lab.run("trend200", "SYN", start=2004)
    assert P.count_trials() == n1 >= 1
    lab.run("rsi2", "SYN", start=2004)
    assert P.count_trials() == n1 + 1


def test_too_short_is_error(monkeypatch):
    d = _series(400)
    monkeypatch.setattr(lab, "load_data", lambda s, c: (d, None))
    with pytest.raises(Exception):
        lab.run("buyhold", "SYN", start=2004, cash="zero")


# ---------------------------------------------------------------- plugins
def test_plugin_validation_rejects_bad_code():
    for code in ("def signal(d:\n", "x=1\n", "def signal(d):\n    raise ValueError('boom')\n",
                 "def signal(d):\n    return [1,2]\n", "import os\nraise SystemExit(3)\n"):
        with pytest.raises(Exception) as ei:
            lab.add_plugin_code("bad", code)
        assert type(ei.value).__name__ == "MTError"
    assert not (lab.models_dir() / "bad.py").exists()


def test_models_list_has_builtins_and_example():
    ids = {m["id"]: m for m in lab.list_models()}
    assert {"buyhold", "s1", "trend200", "mom12_1", "rsi2", "example_trend_vol"} <= set(ids)
    assert ids["example_trend_vol"]["kind"] == "plugin" and ids["s1"]["file"] is None
    assert "def sig_s1" in lab.model_code("s1")


def test_example_plugin_runs():
    r = lab.run("example_trend_vol", "SYN", start=2004, record=False)
    assert r["leak_check"]["ok"] and r["verdict"] in ("PASS", "FAIL")


# ---------------------------------------------------------------- server
def test_health_and_envelope(srv):
    st, j = jget(srv, "/api/health")
    assert st == 200 and j["ok"] and "models_dir" in j["data"] and set(j) >= {"data", "warnings", "source", "as_of"}
    assert {"build", "build_on_disk", "static_dir", "restart_required"} <= set(j["data"]) and j["data"]["static_dir"].endswith("static")


def test_builds_differ_only_when_both_known():
    assert server.builds_differ("abc1234", "def5678")
    assert not server.builds_differ("abc1234", "abc1234")
    assert not server.builds_differ("zip", "def5678") and not server.builds_differ("abc1234", "unknown")


def test_old_server_on_port_is_refused(monkeypatch, capsys):
    monkeypatch.setattr(server, "make_server", lambda port: (_ for _ in ()).throw(OSError("in use")))
    monkeypatch.setattr(server, "_running_health", lambda port: {"version": "1", "build": "aaaaaaa"})
    monkeypatch.setattr(server, "_STARTED_BUILD", "bbbbbbb")
    with pytest.raises(SystemExit) as e:
        server.serve(port=8765, open_window=False)
    assert e.value.code == 3 and "old Mosaic is still running" in capsys.readouterr().err


def test_updater_reports_restart_required(monkeypatch):
    from mt.app import updater
    monkeypatch.setitem(updater._state, "rc", 0)
    assert updater.status()["restart_required"] is True
    monkeypatch.setitem(updater._state, "rc", 1)
    assert updater.status()["restart_required"] is False


def test_backtest_endpoint(srv):
    st, j = jget(srv, "/api/backtest?model=trend200&sym=SYN&start=2004&cash=tbill")
    assert st == 200 and j["ok"], j
    d = j["data"]
    assert d["verdict"] in ("PASS", "FAIL") and len(d["series"]["dates"]) <= 1500
    assert set(d["stats"]) == {"develop", "unseen", "full"}


def test_app_errors_are_json_200(srv):
    st, j = jget(srv, "/api/backtest?model=nope")
    assert st == 200 and j["ok"] is False and "unknown model" in j["error"]
    st, j = jget(srv, "/api/backtest?model=s1&start=abc")
    assert st == 200 and j["ok"] is False


def test_bad_host_rejected(srv):
    st, _, _ = call(srv, "/api/health", host="evil.example:80")
    assert st == 403


def test_post_security_and_roundtrip(srv):
    st, _, b = call(srv, "/api/update", "POST", {})
    assert st == 403 and not json.loads(b)["ok"]
    st, _, b = call(srv, "/api/update", "POST", {}, {"X-Mosaic": "1", "Origin": "http://evil.example"})
    assert st == 403
    st, _, b = call(srv, "/api/models", "POST", {"name": "x", "code": "y"}, {"X-Mosaic": "1"})
    assert st == 404                                              # the model lab has no UI write path any more
    code = "import numpy as np\nNAME='Always in'\ndef signal(d):\n    return np.ones(len(d['adj']))\n"
    row = lab.add_plugin_code("Always in", code)                  # MCP path
    assert row["id"] == "always_in" and row["kind"] == "plugin"
    st, j = jget(srv, "/api/models")
    assert "always_in" in [m["id"] for m in j["data"]]
    st, j = jget(srv, "/api/claude_sees?watch=SPY&sym=QQQ")
    assert st == 200 and j["ok"] and {"tools", "calls", "snapshot"} <= set(j["data"])


def test_static_serving(srv, monkeypatch, tmp_path):
    st_dir = tmp_path / "static"
    (st_dir / "fonts").mkdir(parents=True)
    (st_dir / "index.html").write_text("<html>hi</html>")
    (st_dir / "app.js").write_text("export {}")
    (st_dir / "app.css").write_text("a{}")
    (st_dir / "fonts" / "f.woff2").write_bytes(b"wOF2")
    (st_dir / "logo.svg").write_text("<svg/>")
    monkeypatch.setattr(server, "STATIC", st_dir)
    st, h, b = call(srv, "/")
    assert st == 200 and b"hi" in b and h["Content-Type"].startswith("text/html") and "no-store" in h["Cache-Control"]
    for path, ct in (("/app.js", "javascript"), ("/app.css", "text/css"), ("/fonts/f.woff2", "font/woff2"), ("/logo.svg", "image/svg+xml")):
        st, h, _ = call(srv, path)
        assert st == 200 and ct in h["Content-Type"], path
    st, _, _ = call(srv, "/../../etc/passwd")
    assert st in (403, 404)
    st, _, _ = call(srv, "/%2e%2e/%2e%2e/etc/passwd")
    assert st == 404


def test_cli_registered():
    from mt import cli
    ap, failed = cli.build()
    assert "app" not in failed
    a = ap.parse_args(["model", "list", "--json"])
    assert a.action == "list"
    assert ap.parse_args(["app", "--no-open", "--port", "9"]).port == 9


def test_s1_blend_uses_real_and_synthetic_qld(isolated):
    d = isolated
    n = len(d["adj"])
    k = 800   # QLD "starts" at bar k
    r = np.r_[0.0, d["adj"][1:] / d["adj"][:-1] - 1.0]
    rq = 2 * r + 0.0003
    qa = 50 * np.cumprod(1 + rq[k:])
    qld = P.make_series(d["dates"][k:], qa, symbol="QLD")
    res = lab.run("s1", sym="QQQ", start=2005, qld=qld, record=False)
    assert res["model"]["name"] == "S1 (80% QQQ + 20% QLD)"
    assert any("SYNTHETIC QLD" in w for w in res["warnings"])
    assert any("rebalanced daily" in w for w in res["warnings"])
    assert res["leak_check"]["ok"] and res["after_tax"] is not None
    # IN-sleeve return: synthetic before QLD's first bar, real after
    c = np.full(n, 0.02 / 252)
    ri, synth, first = lab.s1_in_return(d, c, qld)
    assert synth[:k].sum() == k - 1 and not synth[k + 1:].any() and first == str(d["dates"][k])
    assert ri[5] == pytest.approx(0.8 * r[5] + 0.2 * (2 * r[5] - c[5] - 0.0095 / 252))
    assert ri[k + 10] == pytest.approx(0.8 * r[k + 10] + 0.2 * rq[k + 10])
    # QQQ-only rule is the old model and differs from the blend
    q = lab.run("s1_qqq", sym="QQQ", start=2005, record=False)
    assert q["model"]["name"] == "S1 rule, QQQ only" and q["stats"]["full"]["cagr_pct"] != res["stats"]["full"]["cagr_pct"]
    assert res["stats"]["full"]["bench_cagr_pct"] == pytest.approx(q["stats"]["full"]["bench_cagr_pct"])
    ids = {m["id"] for m in lab.list_models()}
    assert {"s1", "s1_qqq"} <= ids


def test_s1_only_for_qqq(isolated):
    with pytest.raises(lab.MTError):
        lab.run("s1", sym="SPY", record=False)


# ---------------------------------------------------------------- verdict tiers and robustness
def test_min_decisions_constant_shared():
    assert lab.MIN_UNSEEN_DECISIONS == P.MIN_UNSEEN_DECISIONS == 8


def test_inconclusive_when_too_few_decisions(isolated):
    # one OUT stretch inside the unseen period (bars >= 60% of window) = 2 position changes, no losing edge forced
    lab.add_plugin_code("few", "import numpy as np\nNAME='Few'\nSYMBOL='SYN'\n"
                        "def signal(d):\n    n=len(d['adj']); e=np.ones(n); e[:260]=np.nan; e[1700:1703]=0.0\n    return e\n")
    r = lab.run("few", "SYN", start=2004, record=False)
    assert r["power"] == {"unseen_decisions": 2, "min_needed": 8}
    assert r["verdict"] == "INCONCLUSIVE", r["verdict_reason"]
    assert r["verdict_reason"].startswith("too few trades to judge: 2 position changes in unseen period (need 8)")


def test_fail_when_few_decisions_but_loses(isolated, monkeypatch):
    lab.add_plugin_code("few", "import numpy as np\nNAME='Few'\nSYMBOL='SYN'\n"
                        "def signal(d):\n    n=len(d['adj']); e=np.ones(n); e[:260]=np.nan; e[1700:1760]=0.0\n    return e\n")
    r = lab.run("few", "SYN", start=2004, record=False)
    ex = r["stats"]["unseen"]["excess_vs_matched_pt"]
    assert r["power"]["unseen_decisions"] < 8 and ex < 0
    monkeypatch.setattr(lab, "INCONCLUSIVE_LOSS_PT", -ex / 2)       # lost by more than the allowed margin -> FAIL, not INCONCLUSIVE
    assert lab.run("few", "SYN", start=2004, record=False)["verdict"] == "FAIL"
    monkeypatch.setattr(lab, "INCONCLUSIVE_LOSS_PT", -ex * 2)       # within the margin -> INCONCLUSIVE
    assert lab.run("few", "SYN", start=2004, record=False)["verdict"] == "INCONCLUSIVE"


def test_enough_decisions_never_inconclusive(isolated):
    r = lab.run("trend200", "SYN", start=2004, record=False)
    assert r["power"]["unseen_decisions"] >= 8 and r["verdict"] in ("PASS", "FAIL")


def test_buyhold_stays_baseline(isolated):
    assert lab.run("buyhold", "SYN", start=2004, record=False)["verdict"] == "BASELINE"


def test_robust_deterministic_and_shaped(isolated):
    from mt.app import robust
    a = robust.run("trend200", "SYN", start=2004, paths=40, data=(isolated, np.full(len(isolated["adj"]), 0.02 / 252)))
    b = robust.run("trend200", "SYN", start=2004, paths=40, data=(isolated, np.full(len(isolated["adj"]), 0.02 / 252)))
    assert a == b
    assert a["label"].startswith("Robustness (synthetic reshuffles of real history, not a forecast)")
    assert set(a["synthetic"]) == {"20", "60"} and a["seed"] == 20261206
    s = a["synthetic"]["20"]
    assert s["model_cagr"]["p5"] <= s["model_cagr"]["p50"] <= s["model_cagr"]["p95"]
    assert 0 <= s["p_beat"] <= 1 and sum(s["gap_hist"]["counts"]) == 40
    assert s["decisions_median"] > 0            # signal re-run on every path: a trend rule must switch on synthetic data
    assert isinstance(a["rule"]["robust"], bool)


def test_robust_seed_changes_paths_and_cap(isolated):
    from mt.app import robust
    dat = (isolated, np.zeros(len(isolated["adj"])))
    a = robust.run("trend200", "SYN", start=2004, paths=20, data=dat)
    c = robust.run("trend200", "SYN", start=2004, paths=20, data=dat, seed=1)
    assert a["synthetic"]["20"]["model_cagr"] != c["synthetic"]["20"]["model_cagr"]
    with pytest.raises(lab.MTError):
        robust.run("trend200", "SYN", start=2004, paths=robust.MAX_PATHS + 1, data=dat)


def test_robust_endpoint_and_cache(srv):
    st, j = jget(srv, "/api/robust?model=trend200&sym=SYN&start=2004&paths=20")
    assert st == 200 and j["ok"], j
    assert j["data"]["paths"] == 20 and "rule" in j["data"]
    st, j2 = jget(srv, "/api/robust?model=trend200&sym=SYN&start=2004&paths=20")
    assert j2["data"] == j["data"]
    st, j3 = jget(srv, "/api/robust")
    assert j3["ok"] is False


# ---------------------------------------------------------------- native window (pywebview fully mocked; no GUI)
def test_native_dry_run_reports_backend(monkeypatch, capsys):
    from mt.app import native
    monkeypatch.setattr(native, "backend", lambda: ("cocoa", "system WKWebView"))
    server.serve(dry_run=True)
    assert "pywebview/cocoa" in capsys.readouterr().out


def test_native_dry_run_reports_fallback(monkeypatch, capsys):
    from mt.app import native

    def boom():
        raise native.NativeUnavailable("no toolkit")
    monkeypatch.setattr(native, "backend", boom)
    server.serve(dry_run=True)
    out = capsys.readouterr().out
    assert "no toolkit" in out and "fall back" in out


def test_serve_uses_native_window_and_quits_with_it(monkeypatch):
    from mt.app import native
    # This test checks window routing, not background workers. Keep them from
    # leaking into later tests that temporarily replace cache paths and clocks.
    monkeypatch.setenv("MT_NO_PREWARM", "1")
    monkeypatch.setenv("MT_NO_AUTOLOG", "1")
    seen = {}
    monkeypatch.setattr(native, "open_window", lambda url, storage_path=None: seen.setdefault("url", url))
    monkeypatch.setattr(server, "launch_window", lambda url: seen.setdefault("browser", url))
    server.serve(port=0)
    assert seen["url"].startswith("http://127.0.0.1:") and "browser" not in seen


def test_serve_falls_back_to_browser_with_one_line_reason(monkeypatch, capsys):
    from mt.app import native

    def boom(url, storage_path=None):
        raise native.NativeUnavailable("pywebview is not usable")
    monkeypatch.setattr(native, "open_window", boom)
    seen = {}
    monkeypatch.setattr(server, "launch_window", lambda url: seen.setdefault("browser", url))

    class T:   # the serve thread is "dead" at once so the fallback loop ends
        def __init__(self, *a, **k): pass
        def start(self): pass
        def is_alive(self): return False
    monkeypatch.setattr(server.threading, "Thread", T)
    server.serve(port=0)
    assert "browser" in seen and "Native window unavailable: pywebview is not usable" in capsys.readouterr().out


def test_serve_browser_flag_skips_native(monkeypatch):
    from mt.app import native
    monkeypatch.setattr(native, "open_window", lambda *a, **k: pytest.fail("native used"))
    seen = {}
    monkeypatch.setattr(server, "launch_window", lambda url: seen.setdefault("b", url))

    class T:
        def __init__(self, *a, **k): pass
        def start(self): pass
        def is_alive(self): return False
    monkeypatch.setattr(server.threading, "Thread", T)
    server.serve(port=0, browser=True)
    assert "b" in seen


def test_native_open_window_wraps_failures(monkeypatch):
    import sys
    import types
    from mt.app import native
    wv = types.ModuleType("webview")
    wv.create_window = lambda *a, **k: types.SimpleNamespace(events=types.SimpleNamespace(shown=[]))

    def start(*a, **k):
        raise RuntimeError("no gui")
    wv.start = start
    monkeypatch.setitem(sys.modules, "webview", wv)
    monkeypatch.setattr(native, "backend", lambda: ("gtk", "x"))
    with pytest.raises(native.NativeUnavailable, match="no gui"):
        native.open_window("http://127.0.0.1:1/")


def test_icons_present():
    from mt.app import native
    for n in ("icon.svg", "icon-1024.png", "icon.icns", "icon.ico"):
        assert (native.ICON_DIR / n).stat().st_size > 500


def test_spy_qqq_benchmarks_present():
    r = lab.run("trend200", "SYN", start=2004, record=False)
    for per in ("develop", "unseen", "full"):
        s = r["stats"][per]
        for k in ("spy_cagr_pct", "spy_max_dd_pct", "excess_vs_spy_pt", "qqq_cagr_pct", "qqq_max_dd_pct", "excess_vs_qqq_pt"):
            assert isinstance(s[k], float)
        assert abs(s["excess_vs_spy_pt"] - (s["cagr_pct"] - s["spy_cagr_pct"])) < 1e-9
    assert r["after_tax"]["spy_cagr_pct"] < r["stats"]["full"]["spy_cagr_pct"]
    assert r["after_tax"]["qqq_cagr_pct"] is not None
    assert len(r["series"]["spy"]) == len(r["series"]["equity"]) and r["series"]["spy"][0] == 1.0


def test_spy_failure_is_a_warning(monkeypatch):
    d = _series()
    def ld(sym, cash):
        if sym == "SPY":
            raise lab.MTError("offline")
        return d, None
    monkeypatch.setattr(lab, "load_data", ld)
    r = lab.run("trend200", "SYN", start=2004, cash="zero", record=False)
    assert r["series"]["spy"] is None and any("SPY benchmark unavailable" in w for w in r["warnings"])
    assert "spy_cagr_pct" not in r["stats"]["unseen"] and r["stats"]["unseen"]["qqq_cagr_pct"] is not None


# ---------------------------------------------------------------- forecast record (forward ledger)
def test_forward_empty_ledger(srv):
    st, j = jget(srv, "/api/forward")
    d = j["data"]
    assert st == 200 and d["n_issued"] == 0 and d["n_scored"] == 0 and d["first_scorable"] is None
    assert d["by_week"] == [] and d["by_symbol"] == [] and d["min_show"] == 10


def test_forward_scored_hit_rates(isolated, srv):
    d = isolated
    ents = []
    for i in range(20):  # 20 issue dates, h=5, all scorable
        y = float(np.log(d["close"][i + 5] / d["close"][i]))
        wide = i < 18  # 18 of 20 inside both bands: 90% band hits 18/20
        lo, hi = (y - 0.01, y + 0.01) if wide else (y + 0.01, y + 0.02)
        q = {"p05": lo, "p25": lo if i < 10 else y + 0.005, "p50": y, "p75": hi, "p95": hi}
        ents.append({"symbol": "SYN", "h": 5, "as_of": str(d["dates"][i]), "price": float(d["close"][i]), "q_logret": q,
                     "base_q_logret": q, "p_up": 0.5, "base_p_up": 0.5})
    ents.append({"symbol": "SYN", "h": 5, "as_of": str(d["dates"][-1]), "price": 1.0, "q_logret": q, "base_q_logret": q, "p_up": 0.5, "base_p_up": 0.5})
    P.ledger_path().parent.mkdir(parents=True, exist_ok=True)
    P.ledger_path().write_text("\n".join(json.dumps(e) for e in ents) + "\n")
    monkey = server.P.load_series
    server.P.load_series = lambda s: d
    try:
        st, j = jget(srv, "/api/forward")
    finally:
        server.P.load_series = monkey
    r = j["data"]
    assert r["n_issued"] == 21 and r["n_scored"] == 20
    assert r["hit90"]["k"] == 18 and r["hit90"]["pct"] == 90.0 and r["hit90_word"]["word"] == "calibrated"
    assert r["by_symbol"][0]["symbol"] == "SYN" and r["by_symbol"][0]["n"] == 20
    assert sum(w["n"] for w in r["by_week"]) == 20
    assert r["first_scorable"] == str(np.busday_offset(str(d["dates"][0]), 5))


def test_cached_serves_last_good_with_warning_when_fn_raises():
    from mt.core import MTError
    key = ("quote", ("ZZZ",))
    server._cache.pop(key, None)
    assert server.cached(key, lambda: [{"symbol": "ZZZ", "price": 1.5}], 0) == [{"symbol": "ZZZ", "price": 1.5}]

    def boom():
        raise MTError("Yahoo down")
    got = server.cached(key, boom, 0)
    assert got[0]["price"] == 1.5 and got[0]["stale"] and "stale: Yahoo unreachable, data saved" in got[0]["stale_warning"]
    assert server.envelope(got)["stale"] is True
    k2 = ("s1",)
    server.cached(k2, lambda: {"v": 1, "warnings": []}, 0)
    d = server.cached(k2, boom, 0)
    assert d["v"] == 1 and d["warnings"][0].startswith("stale: Yahoo unreachable, data saved")
    with pytest.raises(MTError):
        server.cached(("bars", "NEVER", "1y"), boom, 0)


def test_autolog_fills_ledger_and_survives_bad_symbol(tmp_path, monkeypatch):
    """The app logs forecasts itself (the forward record must not stay empty); one failing ticker does not stop the rest."""
    import numpy as np
    from mt import predict as P
    from mt.app import server as S
    from mt.core import MTError
    monkeypatch.setenv("MT_DATA", str(tmp_path))
    rng = np.random.default_rng(1)
    n = 800
    dates = np.datetime64("2023-01-02", "D") + np.arange(n).astype("timedelta64[D]")
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))

    def fake(sym):
        if sym == "BAD":
            raise MTError("no data for BAD")
        return {"symbol": sym, "dates": dates, "close": close.copy(), "adj": close.copy(), "meta": {}, "warnings": [], "retrieved_utc": "x"}
    monkeypatch.setattr(P, "load_series", fake)
    st = S.autolog_once(["QQQ", "BAD", "SPY"])
    assert st["new"] == 2, st["errors"]
    assert st["new"] == 2 and len(st["errors"]) == 1 and "BAD" in st["errors"][0]
    assert {e["symbol"] for e in P.read_ledger()} == {"QQQ", "SPY"}
    assert S.autolog_once(["QQQ", "SPY"])["new"] == 0   # idempotent per symbol/as_of/h


# ---------------------------------------------------------------- mt next calibration panel (/api/next)
def _next_status(n, ic=0.02, t=2.5, hr=0.55):
    return {"n_logged": n + 1, "n_scored_days": n, "market_direction": "no skill (base rate)", "as_of": "2026-12-09", "source": "x", "warnings": [],
            "cumulative": {"n_days": n, "mean_ic": ic, "ic_t": t, "hit_rate": hr, "hit_n": 10 * n, "days_to_60": max(0, 60 - n)}}


def test_next_calibration_unproven_below_60_days():
    d = server.next_calibration(_next_status(18))
    assert d["tag"] == "UNPROVEN until 60 scored days" and d["proven"] is False and d["verdict"] is None
    assert d["days_to_go"] == 42 and d["hit_rate_pct"] == 55.0 and d["tradeable"] is False


def test_next_calibration_measured_only_at_60_days():
    assert server.next_calibration(_next_status(59))["tag"].startswith("UNPROVEN")
    d = server.next_calibration(_next_status(60, ic=0.02, t=2.5))
    assert d["tag"] == "MEASURED" and d["proven"] and "positive rank IC" in d["verdict"] and "NOT tradeable" in d["verdict"]
    assert "no edge" in server.next_calibration(_next_status(60, ic=-0.01, t=-0.4))["verdict"]
    assert "below 2" in server.next_calibration(_next_status(61, ic=0.01, t=1.1))["verdict"]


def test_next_endpoint_graceful_without_data(srv):
    st, j = jget(srv, "/api/next")
    d = j["data"]
    assert st == 200 and j["ok"] and d["has_data"] is False and d["n_scored_days"] == 0 and d["tag"].startswith("UNPROVEN")


def test_next_endpoint_reads_track_file(srv):
    P.ledger_path()                      # creates the data dir
    from mt import next as NX
    NX.track_path().write_text(json.dumps({"retrieved_utc": "t", "as_of": "2026-12-09", "days": [],
                                           "cumulative": {"n_days": 12, "mean_ic": 0.01, "ic_t": 0.9, "hit_rate": 0.5, "hit_n": 60,
                                                          "days_to_60": 48, "verdict": "x"}}))
    NX.ledger_path().write_text(json.dumps({"as_of": "2026-12-08", "scores": {"AAA": 0.1}}) + "\n")
    server._cache.clear()
    st, j = jget(srv, "/api/next")
    d = j["data"]
    assert st == 200 and d["n_scored_days"] == 12 and d["days_to_go"] == 48 and d["tag"].startswith("UNPROVEN")


def test_next_endpoint_error_is_not_cached(monkeypatch):
    """An unreadable ledger raises (the panel shows the error with Retry) and is not cached as 'no data' for 30 minutes."""
    from mt import next as NX
    real = NX.status

    def locked():
        raise OSError("ledger locked")
    monkeypatch.setattr(NX, "status", locked)
    with pytest.raises(OSError):
        server.ep_next({})
    assert not any(k[0] == "next" for k in server._cache)
    monkeypatch.setattr(NX, "status", real)
    assert server.ep_next({})["has_data"] is False        # the retry reads the (empty) isolated ledger


# ---------------------------------------------------------------- web nav: rail, digit keys, G chords, palette and help agree (static, offline)
def test_web_nav_rail_keys_chords_and_help_agree():
    import re
    from pathlib import Path
    static = Path(server.STATIC)
    page = (static / "index.html").read_text(encoding="utf-8")
    js = (static / "app.js").read_text(encoding="utf-8")
    rail = re.findall(r'data-sec="(\w+)" data-view="(\w+)">', page)                   # the rail: main sections only, in order, with their default view
    secs = re.findall(r"\{ id: '(\w+)', views: \[(.*?)\] \}", re.search(r"const SECTIONS = \[(.*?)\];", js).group(1))
    secs = [(i, re.findall(r"'(\w+)'", v)) for i, v in secs]
    views = re.findall(r"'(\w+)'", re.search(r"const VIEWS = \[(.*?)\];", js).group(1))
    hidden = re.findall(r"'(\w+)'", re.search(r"const HIDDEN = \[(.*?)\];", js).group(1))
    go = dict(re.findall(r"(\w+): '(\w+)'", re.search(r"const GO = \{(.*?)\};", js).group(1)))  # chord letter -> view
    fn = re.search(r"const VIEW_FN = \{(.*?)\};", js).group(1)
    n = len(views)
    assert [s for s, _ in rail] == [i for i, _ in secs] and [d for _, d in rail] == [v[0] for _, v in secs]   # rail = SECTIONS, each opens its first view
    flat = [v for _, vs in secs for v in vs]
    assert sorted(flat) == sorted(views + hidden) and len(set(flat)) == len(flat)              # every view lives in exactly one section (sub-tab)
    assert "id=\"subtabs\"" in page and "prefers-reduced-motion" in (static / "app.css").read_text(encoding="utf-8")
    digits = "".join(str(i) for i in range(1, n + 1))
    assert f"'{digits}'.includes(k)" in js and f"VIEWS['{digits}'.indexOf(k)]" in js             # digit keys switch views
    assert "1234567890" not in js                                                              # 0 stays free: the Globe resets its view on 0
    assert set(go.values()) >= set(views + hidden) and len(set(go.values())) == len(go)        # every view has one chord, no chord twice
    assert go["e"] == "check" and "check: checkView" in fn and f"'1 – {n}'" in js and f">1 – {n}</div>" in js   # Trade check: G E, key n; help sheet and Keys panel say so
    assert set(views + hidden) <= set(re.findall(r"(\w+)(?=:|,|\s*$)", fn))                    # every routable view has a renderer
    assert "panel('p-cal'" in js and "mount('p-cal', (a) => (a || api)('/api/next'), calibrationView)" in js   # Calibration stays in Forecast


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("mock", [False, True])
def test_web_quote_cache_isolated_and_stale_per_symbol(mock):
    script = """
import assert from 'node:assert/strict';
const mock = process.argv[1] === 'mock';
globalThis.location = {search: mock ? '?mock=1' : ''};
const key = mock ? 'mosaic.qc.mock' : 'mosaic.qc.live';
let savedKey;
globalThis.setTimeout = fn => queueMicrotask(fn);
globalThis.localStorage = {
  getItem: k => JSON.stringify({rows: {A: {price: k === key ? 10 : 999}}}),
  setItem: k => { savedKey = k; },
};
const {getQuotes, peekQuote} = await import('./quotes.js');
assert.equal(peekQuote('A').price, 10);
assert.equal(peekQuote('A').stale, true);
const fresh = async () => ({data: [{symbol:'A', price:11}, {symbol:'B', price:12}]});
await getQuotes(fresh, ['A','B']);
assert.equal(savedKey, key);
assert.equal(peekQuote('A').stale, false);
await getQuotes(async () => {throw Error('offline')}, ['A'], {force:true});
assert.equal(peekQuote('A').stale, true);
assert.equal(peekQuote('B').stale, false);
await getQuotes(async () => ({data:[{symbol:'B', price:13, warnings:['STALE: delayed']}]}), ['A','B'], {force:true});
assert.equal(peekQuote('A').price, 11);
assert.equal(peekQuote('A').stale, true);
assert.equal(peekQuote('B').stale, true);
for (const flag of [{offline:123}, {stale:true}]) {
  await getQuotes(async () => ({...await fresh(), ...flag}), ['A']);
  assert.equal(peekQuote('A').stale, true);
}
await getQuotes(fresh, ['A']);
assert.equal(peekQuote('A').stale, false);
"""
    mode = "mock" if mock else "live"
    subprocess.run(["node", "--input-type=module", "-e", script, mode], cwd=server.STATIC, check=True, timeout=15)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_web_forecast_preserves_dated_closes_and_handles_missing_history():
    script = """
import assert from 'node:assert/strict';
import {fanSeries} from './fan.js';
const d = {as_of:'2026-12-04', price:100, horizon_days:2, fan:{days:[1,2], p50:[101,102]}};
const mixed = fanSeries(d, {dates:['2026-12-04','2026-12-07','2026-12-03'], close:[98,110,97]});
assert.deepEqual(mixed.actual, [97,98,null,null]);
assert.deepEqual(mixed.arr('p50'), [null,100,101,102]);
assert.match(mixed.warning, /98.00.*100.00/);
const prior = fanSeries(d, {dates:['2026-12-03'], close:[97]});
assert.deepEqual(prior.actual, [97,null,null,null]);
assert.match(prior.warning, /2026-12-03/);
for (const bars of [undefined, {dates:[],close:[]}]) {
  const empty = fanSeries(d, bars);
  assert.deepEqual(empty.xs, [0,1,2]);
  assert.deepEqual(empty.arr('p50'), [100,101,102]);
  assert.ok(!empty.hasHistory && empty.warning);
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=server.STATIC, check=True, timeout=15)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_web_chart_ticks_roll_december_into_next_year():
    script = """
import assert from 'node:assert/strict';
globalThis.document = {documentElement: {dataset: {}, style: {}}};
globalThis.window = {};
globalThis.getComputedStyle = () => ({getPropertyValue: () => ''});
const {Chart} = await import('./charts.js');
const labels = [];
const ctx = new Proxy({fillText: (s, x, y) => { if (y === 311) labels.push(s); }},
                      {get: (obj, k) => obj[k] ?? (() => {})});
const chart = Object.assign(Object.create(Chart.prototype), {
  ctx, w: 700, h: 320, o: {xKind:'time', showX:true, padR:56, yFmt:String},
  data: {x:[Date.UTC(2025,11,16), Date.UTC(2026,11,4)], series:[]}
});
chart.layout();
chart.draw();
assert.deepEqual(labels, ['2026', "Mar '26", "May '26", "Jul '26", "Sep '26", "Nov '26"]);
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=server.STATIC, check=True, timeout=15)


def test_tradecheck_uses_cash_once_and_flags_stale_quotes(monkeypatch):
    positions = {"holdings": {"origin": "holdings.json"}, "positions": [],
                 "totals": {"value": 10000, "cash": 10000}}
    monkeypatch.setattr(server, "ep_positions", lambda q: positions)
    monkeypatch.setattr(server, "ep_quote", lambda q: [{"price": 100, "stale": True}])
    order = {"symbol": "NVDA", "shares": "5", "hold_days": "400"}
    result = server.ep_tradecheck(order)
    assert result["price"] is None and result["pct_of_account"] is None
    assert result["overall"] != "PASS" and any("stale" in w.lower() for w in result["warnings"])
    typed = server.ep_tradecheck({**order, "price": "100"})
    assert typed["overall"] == "PASS" and typed["account_usd"] == 10000 and typed["pct_of_account"] == 5
    positions["warnings"] = ["stale: Yahoo unreachable, data saved yesterday"]
    assert server.ep_tradecheck({**order, "price": "100"})["overall"] == "WARN"


def test_chart_preserves_feed_staleness_and_source(monkeypatch):
    from mt import market
    meta = {"mt_stale_as_of": "yesterday", "mt_source": "test feed"}
    monkeypatch.setattr(market, "bars", lambda *a, **kw: (meta, []))
    env = server.envelope(server.ep_bars({"sym": "TEST"}))
    assert env["stale"] and env["source"] == "test feed"


def test_static_gzip_etag_304(srv):
    import gzip
    st, h, b = call(srv, "/app.js", headers={"Accept-Encoding": "gzip"})
    assert st == 200 and h["Content-Encoding"] == "gzip" and h["ETag"] and h["Cache-Control"] == "no-cache"
    assert b"import" in gzip.decompress(b)
    st, h2, b2 = call(srv, "/app.js", headers={"If-None-Match": h["ETag"]})
    assert st == 304 and b2 == b""
    st, h3, b3 = call(srv, "/app.js")   # no Accept-Encoding: plain bytes
    assert st == 200 and "Content-Encoding" not in h3 and b"import" in b3
