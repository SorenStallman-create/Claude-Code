"""mosaic launcher: dispatch, claude lookup, doctor checks, update logic, platform branches. Offline: no real network,
no real subprocess for claude/pip/git (all mocked)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mt import launcher as L


@pytest.fixture(autouse=True)
def quiet_env(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("MT_COLOR", raising=False)


def run(argv):
    return L.main(argv)


def test_repo_and_plugin_paths():
    root = L.repo_root()
    assert (root / "mosaic-terminal" / "pyproject.toml").is_file()
    assert L.plugin_dir().is_dir() and L.plugin_dir().name == "mt-terminal"


def test_no_args_opens_ui(monkeypatch):
    calls = []
    monkeypatch.setattr(L, "run_mt", lambda a: calls.append(a) or 0)
    monkeypatch.setattr(L, "online", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    assert run([]) == 0 and calls == [["ui"]]


def test_offline_falls_back_to_demo(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(L, "run_mt", lambda a: calls.append(a) or 0)
    monkeypatch.setattr(L, "online", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    run([])
    assert calls == [["ui", "--demo"]] and "demo" in capsys.readouterr().out.lower()


def test_ui_crash_retries_without_animation(monkeypatch):
    calls = []

    def fake(a):
        calls.append(a)
        return 1 if len(calls) == 1 else 0
    monkeypatch.setattr(L, "run_mt", fake)
    monkeypatch.setattr(L, "online", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    assert run([]) == 0
    assert calls == [["ui"], ["ui", "--no-anim"]]


def test_once_is_passed_straight_through(monkeypatch):
    calls = []
    monkeypatch.setattr(L, "run_mt", lambda a: calls.append(a) or 0)
    monkeypatch.setattr(L, "online", lambda: (_ for _ in ()).throw(AssertionError("must not probe network")))
    run(["ui", "--once", "--demo"])
    assert calls == [["ui", "--once", "--demo"]]


def test_demo_command(monkeypatch):
    calls = []
    monkeypatch.setattr(L, "run_mt", lambda a: calls.append(a) or 0)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    run(["demo"])
    assert calls == [["ui", "--demo"]]


def test_unknown_command_goes_to_mt(monkeypatch):
    calls = []
    monkeypatch.setattr(L, "run_mt", lambda a: calls.append(a) or 0)
    run(["q", "SPY", "QQQ"])
    assert calls == [["q", "SPY", "QQQ"]]


def test_version(capsys):
    assert run(["version"]) == 0
    out = capsys.readouterr().out
    assert "mosaic-terminal" in out and "python" in out


def test_help(capsys):
    assert run(["--help"]) == 0
    assert "mosaic doctor" in capsys.readouterr().out


# ---------------------------------------------------------------- claude
def test_claude_missing_prints_official_hint_and_does_not_run(monkeypatch, capsys):
    monkeypatch.setattr(L, "find_claude", lambda: None)
    monkeypatch.setattr(L.subprocess, "call", lambda *a, **k: pytest.fail("must not run anything"))
    monkeypatch.setattr(L, "is_windows", lambda: False)
    assert run(["claude"]) == 1
    out = capsys.readouterr().out
    assert "curl -fsSL https://claude.ai/install.sh | bash" in out and "never installs" in out


def test_claude_missing_windows_hint(monkeypatch, capsys):
    monkeypatch.setattr(L, "find_claude", lambda: None)
    monkeypatch.setattr(L, "is_windows", lambda: True)
    assert run(["claude"]) == 1
    out = capsys.readouterr().out
    assert "irm https://claude.ai/install.ps1 | iex" in out and "install.cmd" in out


def test_claude_runs_with_plugin_dir_and_venv_first_on_path(monkeypatch):
    seen = {}
    monkeypatch.setattr(L, "find_claude", lambda: "/x/claude")

    def fake_call(cmd, env=None):
        seen["cmd"], seen["env"] = cmd, env
        return 0
    monkeypatch.setattr(L.subprocess, "call", fake_call)
    assert run(["claude", "--continue"]) == 0
    assert seen["cmd"][0] == "/x/claude" and seen["cmd"][1] == "--plugin-dir"
    assert seen["cmd"][2] == str(L.plugin_dir()) and seen["cmd"][3:] == ["--continue"]
    assert seen["env"]["PATH"].split(os.pathsep)[0] == str(L.bin_dir())


def test_find_claude_prefers_path_then_known_locations(monkeypatch, tmp_path):
    monkeypatch.setattr(L.shutil, "which", lambda n: "/usr/bin/claude")
    assert L.find_claude() == "/usr/bin/claude"
    monkeypatch.setattr(L.shutil, "which", lambda n: None)
    monkeypatch.setattr(L.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(L, "is_windows", lambda: False)
    assert L.find_claude() is None
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    exe = tmp_path / ".local" / "bin" / "claude"
    exe.write_text("x")
    assert L.find_claude() == str(exe)


def test_find_claude_windows_locations(monkeypatch, tmp_path):
    monkeypatch.setattr(L.shutil, "which", lambda n: None)
    monkeypatch.setattr(L.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(L, "is_windows", lambda: True)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roam"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    (tmp_path / "roam" / "npm").mkdir(parents=True)
    npm = tmp_path / "roam" / "npm" / "claude.cmd"
    npm.write_text("x")
    assert L.find_claude() == str(npm)
    native = tmp_path / ".local" / "bin" / "claude.exe"
    native.parent.mkdir(parents=True)
    native.write_text("x")
    assert L.find_claude() == str(native)


# ---------------------------------------------------------------- doctor
def test_python_check_branches(monkeypatch):
    assert L.chk_python().status == L.OK
    monkeypatch.setattr(L.sys, "version_info", (3, 9, 6, "final", 0))
    c = L.chk_python()
    assert c.status == L.FAIL and "3.10" in c.fix


def test_network_check_ok_and_unreachable(monkeypatch):
    ok = {"ok": True, "status": 200, "seconds": 0.2, "error": None}
    monkeypatch.setattr(L, "probe", lambda url, kind="browser", timeout=0: dict(ok))
    assert all(c.status == L.OK for c in L.chk_network()) and len(L.chk_network()) == 4
    dead = {"ok": False, "status": None, "seconds": 4.0, "error": "TimeoutError: timed out"}
    monkeypatch.setattr(L, "probe", lambda url, kind="browser", timeout=0: dict(dead))
    cs = L.chk_network()
    assert all(c.status == L.WARN and "demo" in c.fix and "TimeoutError" in c.detail for c in cs)


def test_network_check_reports_real_http_status(monkeypatch):
    def fake(url, kind="browser", timeout=0):
        st = 403 if kind == "sec" else 429 if "yahoo" in url else 200
        return {"ok": st == 200, "status": st, "seconds": 0.1, "error": None if st == 200 else f"HTTPError: {st} x"}
    monkeypatch.setattr(L, "probe", fake)
    by = {c.label: c for c in L.chk_network()}
    assert "mosaic config contact" in by["Feed: SEC EDGAR"].fix and "403" in by["Feed: SEC EDGAR"].detail
    assert "429" in by["Feed: Yahoo Finance"].detail and by["Feed: FRED"].status == L.OK


def test_probe_returns_real_exception_and_status(monkeypatch):
    import urllib.error

    def refused(req, timeout=0):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))
    monkeypatch.setattr(L.urllib.request, "urlopen", refused)
    r = L.probe("https://x.example")
    assert r["ok"] is False and r["status"] is None and r["error"].startswith("ConnectionRefusedError")

    def forbidden(req, timeout=0):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
    monkeypatch.setattr(L.urllib.request, "urlopen", forbidden)
    r = L.probe("https://x.example", "sec")
    assert r["status"] == 403 and "403" in r["error"]


def test_sec_probe_uses_configured_contact_user_agent(monkeypatch):
    monkeypatch.setenv("MT_CONTACT", "me@example.org")
    assert L.user_agent("sec").endswith("me@example.org") and "mosaic" in L.user_agent("browser")


def test_modules_check(monkeypatch):
    from mt import cli
    monkeypatch.setattr(cli, "status", lambda: {"loaded": ["a", "b"], "skipped": [], "build": "x"})
    assert L.chk_modules().status == L.OK
    monkeypatch.setattr(cli, "status", lambda: {"loaded": ["a"], "skipped": ["predict (ModuleNotFoundError: No module named 'numpy')"], "build": "x"})
    c = L.chk_modules()
    assert c.status == L.FAIL and "numpy" in c.detail


def test_doctor_json(monkeypatch, capsys):
    import json
    monkeypatch.setattr(L, "run_checks", lambda verify=False: [L.Check(L.OK, "A", "fine"), L.Check(L.WARN, "B", "meh", "do this")])
    assert run(["doctor", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["ok"] == 1 and d["warn"] == 1 and d["checks"][1] == {"status": "WARN", "check": "B", "detail": "meh", "fix": "do this"}


def test_reachable_treats_http_error_as_reachable(monkeypatch):
    import urllib.error

    def boom(req, timeout=0):
        raise urllib.error.HTTPError("u", 403, "forbidden", {}, None)
    monkeypatch.setattr(L.urllib.request, "urlopen", boom)
    ok, detail = L.reachable("https://www.sec.gov/x")
    assert ok and "403" in detail

    def dead(req, timeout=0):
        raise urllib.error.URLError("no route")
    monkeypatch.setattr(L.urllib.request, "urlopen", dead)
    assert L.reachable("https://x")[0] is False


def test_color_check(monkeypatch):
    for k in ("COLORTERM", "WT_SESSION", "TERM", "TERM_PROGRAM"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.delenv("NO_COLOR")
    assert L.chk_color().status == L.WARN
    monkeypatch.setenv("COLORTERM", "truecolor")
    assert L.chk_color().status == L.OK
    monkeypatch.delenv("COLORTERM")
    monkeypatch.setenv("WT_SESSION", "x")
    assert L.chk_color().status == L.OK
    monkeypatch.delenv("WT_SESSION")
    monkeypatch.setenv("TERM", "xterm-256color")
    assert L.chk_color().status == L.OK
    monkeypatch.setenv("NO_COLOR", "1")
    assert L.chk_color().status == L.WARN


def test_glyph_check_windows_classic_console(monkeypatch):
    for k in ("WT_SESSION", "TERM_PROGRAM", "MSYSTEM", "ConEmuPID", "VSCODE_PID", "MT_GLYPHS", "TERM"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(L, "is_windows", lambda: True)
    c = L.chk_glyphs()
    assert c.status == L.WARN and "Windows Terminal" in c.fix
    monkeypatch.setenv("WT_SESSION", "1")
    assert L.chk_glyphs().status == L.OK
    monkeypatch.setattr(L, "is_windows", lambda: False)
    monkeypatch.delenv("WT_SESSION")
    monkeypatch.setenv("TERM", "dumb")
    assert L.chk_glyphs().status == L.WARN


def test_utf8_check(monkeypatch):
    monkeypatch.setattr(L, "_ORIG_ENCODING", "utf-8")
    assert L.chk_utf8().status == L.OK
    monkeypatch.setattr(L, "_ORIG_ENCODING", "cp1252")
    assert L.chk_utf8().status == L.WARN


def test_pdf_check(monkeypatch):
    monkeypatch.setattr(L.shutil, "which", lambda n: None)
    monkeypatch.setattr(L, "pkg_version", lambda n: None)
    assert L.chk_pdf().status == L.WARN
    monkeypatch.setattr(L, "pkg_version", lambda n: "1.0" if n == "pypdf" else None)
    c = L.chk_pdf()
    assert c.status == L.OK and "pypdf" in c.detail


def test_packages_check_windows_needs_tzdata(monkeypatch):
    monkeypatch.setattr(L, "pkg_version", lambda n: None if n == "tzdata" else "1.0")
    monkeypatch.setattr(L, "is_windows", lambda: True)
    cs = L.chk_packages()
    assert [c for c in cs if c.label == "tzdata"][0].status == L.FAIL
    monkeypatch.setattr(L, "is_windows", lambda: False)
    assert not [c for c in L.chk_packages() if c.label == "tzdata"]
    monkeypatch.setattr(L, "pkg_version", lambda n: None if n == "textual" else "1.0")
    assert [c for c in L.chk_packages() if c.label == "textual"][0].status == L.FAIL


def test_dirs_check_reports_unwritable(monkeypatch, tmp_path):
    f = tmp_path / "afile"
    f.write_text("x")
    monkeypatch.setenv("MT_CACHE", str(f / "sub"))      # a file where a folder is needed
    monkeypatch.setenv("MT_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    cs = L.chk_dirs()
    assert any(c.status == L.FAIL and "cache" in c.label for c in cs)
    assert any(c.status == L.OK and "config" in c.label for c in cs)


def test_contact_check(monkeypatch, tmp_path):
    monkeypatch.setenv("MT_CONFIG", str(tmp_path))
    monkeypatch.delenv("MT_CONTACT", raising=False)
    assert L.chk_contact().status == L.WARN
    monkeypatch.setenv("MT_CONTACT", "a@b.co")
    assert L.chk_contact().status == L.OK


def test_doctor_output_and_exit_code(monkeypatch, capsys):
    ok = L.Check(L.OK, "A", "fine")
    warn = L.Check(L.WARN, "B", "meh", "do this")
    monkeypatch.setattr(L, "run_checks", lambda verify=False: [ok, warn])
    assert run(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "[ OK ] A" in out and "[WARN] B" in out and "fix: do this" in out and "1 ok, 1 warn, 0 fail" in out
    monkeypatch.setattr(L, "run_checks", lambda verify=False: [L.Check(L.FAIL, "C", "bad", "fix it")])
    assert run(["doctor"]) == 1


def test_doctor_survives_a_crashing_check(monkeypatch):
    monkeypatch.setattr(L, "probe", lambda url, kind="browser", timeout=0: {"ok": True, "status": 200, "seconds": 0.1, "error": None})

    def broken():
        return 1 / 0
    broken.__name__ = "chk_venv"
    monkeypatch.setattr(L, "chk_venv", broken)
    cs = L.run_checks()
    assert any(c.label == "venv" and c.status == L.FAIL and "crashed" in c.detail for c in cs)
    assert len(cs) > 10


def test_doctor_verify_flag_runs_mt_verify(monkeypatch):
    class P:
        returncode, stdout, stderr = 0, "all good\nverify: 11/11 OK\n", ""
    monkeypatch.setattr(L.subprocess, "run", lambda *a, **k: P())
    c = L.chk_verify()
    assert c.status == L.OK and "11/11" in c.detail
    P.returncode = 1
    assert L.chk_verify().status == L.FAIL

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("mt", 1)
    monkeypatch.setattr(L.subprocess, "run", slow)
    assert L.chk_verify().status == L.WARN


# ---------------------------------------------------------------- update
def test_update_in_git_checkout(monkeypatch, tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(L, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(L.shutil, "which", lambda n: "/usr/bin/git")
    calls = []
    monkeypatch.setattr(L.subprocess, "call", lambda cmd, **k: calls.append(cmd) or 0)
    monkeypatch.setattr(L, "refresh_dependencies", lambda root=None: 0)
    assert run(["update"]) == 0
    assert calls == [["/usr/bin/git", "-C", str(tmp_path), "pull", "--ff-only"]]


def test_update_git_failure_stops(monkeypatch, tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(L, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(L.shutil, "which", lambda n: "/usr/bin/git")
    monkeypatch.setattr(L.subprocess, "call", lambda cmd, **k: 1)
    monkeypatch.setattr(L, "refresh_dependencies", lambda root=None: pytest.fail("must not continue"))
    assert run(["update"]) == 1


def test_update_without_git_prints_zip_steps(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(L, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(L, "refresh_dependencies", lambda root=None: 0)
    assert run(["update"]) == 0
    out = capsys.readouterr().out
    assert "Download ZIP" in out and "installer again" in out


def test_refresh_uses_pip_else_uv(monkeypatch, tmp_path):
    seen = []

    def fake_call(cmd, **k):
        seen.append(cmd)
        return 1 if cmd[1:4] == ["-m", "pip", "--version"] else 0
    monkeypatch.setattr(L.subprocess, "call", fake_call)
    monkeypatch.setattr(L, "uv_path", lambda: "/u/uv")
    assert L.refresh_dependencies(tmp_path) == 0
    assert seen[-1][:3] == ["/u/uv", "pip", "install"] and seen[-1][-1].endswith("mosaic-terminal")
    seen.clear()
    monkeypatch.setattr(L.subprocess, "call", lambda cmd, **k: seen.append(cmd) or 0)
    assert L.refresh_dependencies(tmp_path) == 0
    assert seen[-1][1:4] == ["-m", "pip", "install"]
    monkeypatch.setattr(L.subprocess, "call", lambda cmd, **k: 1)
    monkeypatch.setattr(L, "uv_path", lambda: None)
    assert L.refresh_dependencies(tmp_path) == 1


# ---------------------------------------------------------------- config
def test_config_contact_roundtrip(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MT_CONFIG", str(tmp_path))
    monkeypatch.delenv("MT_CONTACT", raising=False)
    assert run(["config", "contact", "nope"]) == 2
    assert run(["config", "contact", "me@example.org"]) == 0
    out = capsys.readouterr().out
    assert "me@example.org" not in out and "m***@example.org" in out   # never echoes the full address
    assert run(["config"]) == 0
    assert "me@example.org" not in capsys.readouterr().out
    assert run(["config", "contact", "--clear"]) == 0


# ---------------------------------------------------------------- misc
def test_color_policy(monkeypatch):
    class S:
        def isatty(self):
            return True
    monkeypatch.delenv("NO_COLOR")
    assert L.color_on(S()) is True
    monkeypatch.setenv("NO_COLOR", "1")
    assert L.color_on(S()) is False
    monkeypatch.setenv("MT_COLOR", "1")
    assert L.color_on(S()) is True
    monkeypatch.setenv("MT_COLOR", "0")
    assert L.color_on(S()) is False


def test_child_env_sets_utf8_and_path():
    e = L.child_env(Path("/venv/bin"))
    assert e["PYTHONUTF8"] == "1" and e["PATH"].startswith(os.fspath(Path("/venv/bin")) + os.pathsep)


def test_pyproject_entry_points_and_deps():
    tomllib = pytest.importorskip("tomllib")   # Python 3.11+
    d = tomllib.loads((L.repo_root() / "mosaic-terminal" / "pyproject.toml").read_text())
    assert d["project"]["scripts"]["mosaic"] == "mt.launcher:main" and d["project"]["scripts"]["mt"] == "mt.cli:main"
    deps = " ".join(d["project"]["dependencies"])
    for need in ("numpy", "textual", "rich", "pypdf", "tzdata; platform_system == 'Windows'", "requests"):
        assert need in deps
    assert "pytest" in d["project"]["optional-dependencies"]["test"]
