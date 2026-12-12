"""mosaic schedule: launchd plist, crontab line, schtasks command, the offline `run` job (mt calls mocked), ledger dedupe.
No network, no real launchctl/schtasks/crontab."""
import datetime as dt
import json
import plistlib
import shlex
import subprocess
import sys

import numpy as np
import pytest

from mt import launcher as L
from mt import paths, tz
from mt import predict as P
from mt import screen as S


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("MT_COLOR", raising=False)
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MT_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("MT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(L.Path, "home", classmethod(lambda cls: tmp_path / "home"))


NY = {"days": [1, 2, 3, 4, 5], "hour": 16, "minute": 40, "tz": "EST"}
ARGV = ["/venv/bin/python", "-m", "mt.launcher", "schedule", "run"]


# ---------------------------------------------------------------- schedule maths
def test_local_schedule_new_york_is_16_40_mon_fri():
    s = L.local_schedule(ref=dt.date(2026, 12, 7), local_tz=tz.eastern())
    assert (s["hour"], s["minute"], s["days"]) == (16, 40, [1, 2, 3, 4, 5])


def test_local_schedule_other_zones_convert_and_shift_days():
    s = L.local_schedule(ref=dt.date(2026, 12, 7), local_tz=tz.get_tz("Europe/London"))
    assert (s["hour"], s["minute"], s["days"]) == (21, 40, [1, 2, 3, 4, 5])
    s = L.local_schedule(ref=dt.date(2026, 12, 7), local_tz=tz.get_tz("Asia/Tokyo"))      # 06:40 JST the NEXT day
    assert (s["hour"], s["minute"], s["days"]) == (6, 40, [2, 3, 4, 5, 6])
    s = L.local_schedule(ref=dt.date(2026, 7, 6), local_tz=tz.get_tz("Europe/London"))    # summer: EDT is UTC-4, BST is UTC+1
    assert (s["hour"], s["minute"]) == (21, 40)


def test_next_run_skips_weekend():
    fri_evening = dt.datetime(2026, 12, 4, 17, 0)
    assert L.next_run(NY, fri_evening) == dt.datetime(2026, 12, 7, 16, 40)
    assert L.next_run(NY, dt.datetime(2026, 12, 7, 9, 0)) == dt.datetime(2026, 12, 7, 16, 40)


# ---------------------------------------------------------------- plist
def test_plist_is_valid_xml_with_all_five_weekdays(tmp_path):
    raw = L.build_plist(NY, ARGV, tmp_path / "o.log", tmp_path / "e.log", {"MT_DATA": "/d"})
    assert raw.startswith(b"<?xml")
    d = plistlib.loads(raw)
    assert d["Label"] == "com.mosaic.terminal.log" and d["RunAtLoad"] is False
    assert d["ProgramArguments"] == ARGV
    assert d["StartCalendarInterval"] == [{"Weekday": w, "Hour": 16, "Minute": 40} for w in (1, 2, 3, 4, 5)]
    assert d["StandardOutPath"].endswith("o.log") and d["StandardErrorPath"].endswith("e.log")
    assert d["EnvironmentVariables"]["MT_DATA"] == "/d" and d["EnvironmentVariables"]["PYTHONUTF8"] == "1"


def test_plist_never_carries_contact_or_secrets(monkeypatch):
    monkeypatch.setenv("MT_CONTACT", "me@example.com")
    monkeypatch.setenv("MT_DATA", "/x")
    assert L._passthrough_env() == {"MT_DATA": "/x", "MT_CONFIG": paths.config_dir().as_posix(), "MT_CACHE": paths.cache_dir().as_posix()} \
        or "MT_CONTACT" not in L._passthrough_env()


def test_read_plist_schedule_roundtrip(tmp_path):
    p = tmp_path / "x.plist"
    p.write_bytes(L.build_plist({"days": [7, 1], "hour": 6, "minute": 5}, ARGV, "o", "e"))
    assert L.read_plist_schedule(p) == {"days": [1, 7], "hour": 6, "minute": 5, "tz": "local"}
    assert L.read_plist_schedule(tmp_path / "missing.plist") is None


def test_on_mac_writes_plist_and_bootstraps(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(L, "is_mac", lambda: True)
    monkeypatch.setattr(L, "is_windows", lambda: False)
    monkeypatch.setattr(L, "local_schedule", lambda *a, **k: {**NY, "et_label": "16:40 New York time"})
    monkeypatch.setattr(L, "_run_quiet", lambda cmd: calls.append(cmd) or (0, ""))
    assert L.main(["schedule", "on"]) == 0
    out = capsys.readouterr().out
    pl = L.plist_path()
    assert pl.is_file() and plistlib.loads(pl.read_bytes())["ProgramArguments"][0] == sys.executable
    assert any(c[:2] == ["launchctl", "bootstrap"] and c[2].startswith("gui/") and c[3] == str(pl) for c in calls)
    assert "Limitation" in out and "daylight" in out and "16:40" in out
    assert (paths.data_dir()).is_dir()


def test_on_mac_falls_back_to_launchctl_load(monkeypatch):
    calls = []

    def fake(cmd):
        calls.append(cmd)
        return (1, "boom") if cmd[1] == "bootstrap" else (0, "")
    monkeypatch.setattr(L, "is_mac", lambda: True)
    monkeypatch.setattr(L, "_run_quiet", fake)
    assert L.main(["schedule", "on"]) == 0
    assert ["launchctl", "load", "-w", str(L.plist_path())] in calls


def test_off_mac_unloads_and_removes(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(L, "is_mac", lambda: True)
    monkeypatch.setattr(L, "_run_quiet", lambda cmd: calls.append(cmd) or (0, ""))
    L.plist_path().parent.mkdir(parents=True)
    L.plist_path().write_bytes(b"x")
    assert L.main(["schedule", "off"]) == 0
    assert not L.plist_path().exists() and calls[0][:2] == ["launchctl", "bootout"]
    assert "OFF" in capsys.readouterr().out
    assert L.main(["schedule", "off"]) == 0 and "not installed" in capsys.readouterr().out


# ---------------------------------------------------------------- cron / schtasks
def test_cron_line():
    line = L.cron_lines(NY, ARGV, "/d/o.log")
    assert line == "40 16 * * 1-5 /venv/bin/python -m mt.launcher schedule run >> /d/o.log 2>&1"
    shifted = L.cron_lines({"days": [2, 3, 4, 5, 6], "hour": 6, "minute": 40}, ARGV, "/d/o.log")
    assert shifted.startswith("40 6 * * 2,3,4,5,6 ")
    sun = L.cron_lines({"days": [7, 1], "hour": 1, "minute": 0}, ["/p y/python", "-m", "x%"], "/d/o.log")
    assert sun.startswith("0 1 * * 0,1 ") and "'/p y/python'" in sun and "x\\%" in sun


def test_schtasks_command():
    cmd = L.schtasks_create(NY, [r"C:\Users\Ann Lee\.venv\Scripts\python.exe", "-m", "mt.launcher", "schedule", "run"])
    assert cmd[:2] == ["schtasks", "/Create"]
    assert cmd[cmd.index("/TN") + 1] == "MosaicTerminalLog"
    assert cmd[cmd.index("/SC") + 1] == "WEEKLY" and cmd[cmd.index("/D") + 1] == "MON,TUE,WED,THU,FRI"
    assert cmd[cmd.index("/ST") + 1] == "16:40" and "/F" in cmd and "/RU" not in cmd and "/RP" not in cmd
    tr = cmd[cmd.index("/TR") + 1]
    assert tr.startswith('"C:\\Users\\Ann Lee\\.venv\\Scripts\\python.exe" -m mt.launcher schedule run')
    shifted = L.schtasks_create({"days": [2, 3, 4, 5, 6], "hour": 6, "minute": 5}, ARGV)
    assert shifted[shifted.index("/D") + 1] == "TUE,WED,THU,FRI,SAT" and shifted[shifted.index("/ST") + 1] == "06:05"
    assert "schtasks /Create" in subprocess.list2cmdline(cmd)


def test_on_linux_prints_crontab_line_and_does_not_edit(monkeypatch, capsys):
    monkeypatch.setattr(L, "is_mac", lambda: False)
    monkeypatch.setattr(L, "is_windows", lambda: False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(L, "_run_quiet", lambda cmd: pytest.fail("must not run anything: " + str(cmd)))
    assert L.main(["schedule", "on"]) == 0
    out = capsys.readouterr().out
    line = [x for x in out.splitlines() if "mt.launcher schedule run" in x and "* *" in x][0].strip()
    assert shlex.split(line)[5] == sys.executable and "schedule.out.log" in line
    assert "Limitation" in out


def test_on_windows_runs_schtasks(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(L, "is_mac", lambda: False)
    monkeypatch.setattr(L, "is_windows", lambda: True)
    monkeypatch.setattr(L, "_run_quiet", lambda cmd: calls.append(cmd) or (0, ""))
    assert L.main(["schedule", "on"]) == 0
    assert calls[0][:2] == ["schtasks", "/Create"] and "Limitation" in capsys.readouterr().out
    monkeypatch.setattr(L, "_run_quiet", lambda cmd: (1, "ERROR: Access is denied"))
    assert L.main(["schedule", "on"]) == 1 and "schtasks /Create" in capsys.readouterr().out


# ---------------------------------------------------------------- the job
def fake_mt(monkeypatch, handler):
    calls = []

    def cap(args, timeout):
        calls.append(list(args))
        return handler(list(args))
    monkeypatch.setattr(L, "mt_capture", cap)
    monkeypatch.setattr(L, "SCHED_RETRY_DELAYS", (0, 0))
    return calls


def ok_handler(args):
    if args[:2] == ["forecast", "log"]:
        return 0, json.dumps({"entries": [{"symbol": args[2], "as_of": "2026-12-04", "new": True}]}), ""
    if args[:2] == ["screen", "log"]:
        return 0, json.dumps({"ledger": {"logged": True}}), ""
    if args[:2] == ["next", "log"]:
        return 0, json.dumps({"ledger": {"logged": True}}), ""
    if args[1:2] == ["score"]:
        return 0, json.dumps({"n_matured": 3, "n_pending": 9}), ""
    raise AssertionError(args)


def test_symbols_from_holdings_and_watchlist(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "holdings.json").write_text(json.dumps({"QQQ": 6, "qld": 10, "cost": {"QQQ": 1000}, "cash": 50, "entry_date": "2026-11-02",
                                                   "note": "x", "ZERO": 0, "FLAG": True}), encoding="utf-8")
    (cfg / "watchlist.json").write_text(json.dumps(["nvda", "SPY", "AAPL", 5]), encoding="utf-8")
    assert L.sched_symbols() == ["SPY", "QQQ", "IWM", "QLD", "NVDA", "AAPL"]


def test_symbols_without_config_files():
    assert L.sched_symbols() == ["SPY", "QQQ", "IWM"]


def test_run_happy_path_writes_summary_line(monkeypatch, capsys):
    calls = fake_mt(monkeypatch, ok_handler)
    assert L.main(["schedule", "run"]) == 0
    kinds = [c[:2] for c in calls]
    assert kinds == [["forecast", "log"]] * 3 + [["screen", "log"], ["next", "log"], ["forecast", "score"], ["screen", "score"], ["next", "score"]]
    assert [c[2] for c in calls[:3]] == ["SPY", "QQQ", "IWM"]
    line = L.last_run_line()[1]
    assert "status=ok" in line and "forecast_logged=3new/0have" in line and "forecast_matured=3" in line and "screen_pending=9" in line
    assert "as_of=2026-12-04" in line and line in capsys.readouterr().out
    assert L.last_run_line()[0] is not None and L.age_text(L.last_run_line()[0]).endswith("ago")


def test_run_network_error_retries_then_exits_zero_without_crashing(monkeypatch, capsys):
    slept = []
    calls = fake_mt(monkeypatch, lambda a: (1, "", "MTError: Yahoo Finance: connection timed out (DNS failure)"))
    monkeypatch.setattr(L.time, "sleep", lambda s: slept.append(s))
    assert L.main(["schedule", "run"]) == 0
    assert len(calls) == 3 and all(c[:2] == ["forecast", "log"] and c[2] == "SPY" for c in calls)    # 3 tries, then stop (offline)
    out = capsys.readouterr().out
    assert "status=offline" in out and "next scheduled run" in out
    assert "status=offline" in L.last_run_line()[1]


def test_run_bad_ticker_does_not_stop_others(monkeypatch):
    def h(a):
        if a[:2] == ["forecast", "log"] and a[2] == "QQQ":
            return 1, "", "MTError: no price data for QQQ"
        return ok_handler(a)
    calls = fake_mt(monkeypatch, h)
    res = L.schedule_run(sleep=lambda s: None)
    assert res["status"] == "partial" and res["forecast_new"] == 2 and len(res["errors"]) == 1
    assert len([c for c in calls if c[:2] == ["forecast", "log"]]) == 3         # no retry of a non-network error
    assert res["forecast_matured"] == 3


def test_run_survives_unexpected_exception(monkeypatch, capsys):
    monkeypatch.setattr(L, "schedule_run", lambda *a, **k: 1 / 0)
    assert L.main(["schedule", "run"]) == 0
    assert "unexpected ZeroDivisionError" in capsys.readouterr().out


def test_run_uses_this_interpreter(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, "{}", "")
    monkeypatch.setattr(L.subprocess, "run", fake_run)
    L.mt_capture(["forecast", "score"], 5)
    assert seen["cmd"] == [sys.executable, "-m", "mt", "forecast", "score"]

    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 5)
    monkeypatch.setattr(L.subprocess, "run", boom)
    rc, _, err = L.mt_capture(["screen", "log"], 5)
    assert rc != 0 and L.is_network_error(err)


# ---------------------------------------------------------------- status / doctor
def test_status_and_doctor_line(monkeypatch, capsys):
    monkeypatch.setattr(L, "is_mac", lambda: True)
    monkeypatch.setattr(L, "is_windows", lambda: False)
    c = L.chk_schedule()
    assert c.status == L.OK and "not installed" in c.detail and "mosaic schedule on" in c.detail
    L.plist_path().parent.mkdir(parents=True)
    L.plist_path().write_bytes(L.build_plist(NY, ARGV, "o", "e"))
    paths.append_text(L.sched_log_path(), (dt.datetime.now().astimezone() - dt.timedelta(hours=3)).isoformat(timespec="seconds") + " status=ok x=1\n")
    c = L.chk_schedule()
    assert c.status == L.OK and "installed" in c.detail and "3 h ago" in c.detail
    assert L.main(["schedule", "status"]) == 0
    out = capsys.readouterr().out
    assert "INSTALLED" in out and "Next run:" in out and "status=ok" in out and "Ledgers:" in out
    paths.append_text(L.sched_log_path(), (dt.datetime.now().astimezone() - dt.timedelta(days=9)).isoformat(timespec="seconds") + " status=ok\n")
    assert L.chk_schedule().status == L.WARN


def test_doctor_includes_schedule_line(monkeypatch):
    monkeypatch.setattr(L, "probe", lambda url, kind="browser", timeout=0: {"ok": True, "status": 200, "seconds": 0.1, "error": None})
    assert any(c.label == "Daily ledger job" for c in L.run_checks())


def test_help_mentions_schedule(capsys):
    assert L.main(["--help"]) == 0
    assert "mosaic schedule on|off|status|run" in capsys.readouterr().out
    assert L.main(["schedule", "bogus"]) == 2


# ---------------------------------------------------------------- ledger dedupe (what makes a daily re-run safe)
def _series(n=1300, seed=3):
    r = np.random.default_rng(seed).normal(0.0003, 0.01, n)
    dates = np.busday_offset(np.datetime64("2018-01-01"), np.arange(n), roll="forward")
    return P.make_series(dates, 100 * np.cumprod(1 + r), symbol="DEDUP")


def test_forecast_ledger_logs_one_origin_once():
    d = _series()
    _, n1 = P.log_forecast(d, 21)
    _, n2 = P.log_forecast(d, 21)
    _, n3 = P.log_forecast(P.slice_series(d, 1290), 21)           # a different origin does append
    assert (n1, n2, n3) == (True, False, True) and len(P.read_ledger()) == 2


def test_screen_ledger_logs_one_origin_once():
    scr = {"as_of": "2026-12-04", "universe": "U", "weights": {"mom": 1.0}, "skill": {"tag": "NO-EDGE OOS"},
           "_all_rows": [{"symbol": "AAA", "rank": 1, "score": 1.0}, {"symbol": "BBB", "rank": 2, "score": -1.0}]}
    _, n1 = S.log_ranking(scr, 5)
    _, n2 = S.log_ranking(scr, 5)
    assert n1 and not n2 and len(S.read_ledger()) == 1
    S.log_ranking({**scr, "as_of": "2026-12-07"}, 5)
    assert len(S.read_ledger()) == 2
