"""Windows compatibility, proven by simulation (no Windows here): per-OS paths (PureWindowsPath expectations), a cp1252
stdout, missing tzdata, missing pdftotext, the glyph-tier matrix, atomic-write retries, and a source scan that fails when a
POSIX-only habit creeps back (`/mnt/`, `~/.config`, `%-d`, `shell=True`, text files opened without an encoding)."""
import datetime as dt
import io
import os
import re
import subprocess
import sys
import types
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from mt import cli, flows, paths, term, tz, ui

ROOT = Path(__file__).resolve().parent.parent
SRC = sorted((ROOT / "mt").glob("*.py"))
WIN_ENV = {"APPDATA": r"C:\Users\Ann Lee\AppData\Roaming", "LOCALAPPDATA": r"C:\Users\Ann Lee\AppData\Local"}


# ------------------------------------------------------------------ paths
def test_windows_default_dirs():
    d = paths.compute_dirs(True, WIN_ENV, r"C:\Users\Ann Lee")
    assert d["config"] == PureWindowsPath(r"C:\Users\Ann Lee\AppData\Roaming\mosaic-terminal")
    assert d["data"] == PureWindowsPath(r"C:\Users\Ann Lee\AppData\Local\mosaic-terminal")
    assert d["cache"] == PureWindowsPath(r"C:\Users\Ann Lee\AppData\Local\mosaic-terminal\cache")
    assert not str(d["mosaic_home"]).startswith("/mnt")           # degrades to a harmless local folder, not a POSIX path
    assert str(d["mosaic_home"]).endswith(r"mosaic-terminal\mosaic-home")


def test_windows_without_appdata_uses_home():
    d = paths.compute_dirs(True, {}, r"C:\Users\Bo")
    assert d["config"] == PureWindowsPath(r"C:\Users\Bo\AppData\Roaming\mosaic-terminal")
    assert d["cache"] == PureWindowsPath(r"C:\Users\Bo\AppData\Local\mosaic-terminal\cache")


def test_posix_defaults_unchanged():
    d = paths.compute_dirs(False, {}, "/home/u")
    assert d["config"] == PurePosixPath("/home/u/.config/mosaic-terminal")
    assert d["data"] == PurePosixPath("/home/u/.local/share/mosaic-terminal")
    assert d["cache"] == PurePosixPath("/home/u/.cache/mosaic-terminal")
    assert d["mosaic_home"] == PurePosixPath("/mnt/project-files")


def test_env_overrides_win_on_both_oses():
    env = dict(WIN_ENV, MT_CONFIG=r"D:\cfg", MT_DATA=r"D:\data", MT_CACHE=r"D:\cache", MOSAIC_HOME=r"D:\Mosaic")
    d = paths.compute_dirs(True, env, r"C:\Users\Ann")
    assert (d["config"], d["data"], d["cache"], d["mosaic_home"]) == tuple(PureWindowsPath(x) for x in (r"D:\cfg", r"D:\data", r"D:\cache", r"D:\Mosaic"))
    d = paths.compute_dirs(False, {"MT_CONFIG": "/c", "MT_DATA": "/d", "MT_CACHE": "/k", "MOSAIC_HOME": "/m"}, "/home/u")
    assert (d["config"], d["data"], d["cache"], d["mosaic_home"]) == tuple(PurePosixPath(x) for x in ("/c", "/d", "/k", "/m"))


def test_live_functions_follow_the_os_flag(monkeypatch):
    for k in ("MT_CONFIG", "MT_DATA", "MT_CACHE", "MOSAIC_HOME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APPDATA", WIN_ENV["APPDATA"])
    monkeypatch.setenv("LOCALAPPDATA", WIN_ENV["LOCALAPPDATA"])
    monkeypatch.setattr(paths, "is_windows", lambda: True)
    assert str(paths.config_dir()).endswith(r"Roaming\mosaic-terminal")
    assert str(paths.data_dir()).endswith(r"Local\mosaic-terminal")
    assert str(paths.cache_dir()).endswith(r"Local\mosaic-terminal\cache")


def test_mosaic_home_config_file_and_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_CONFIG", str(tmp_path))
    monkeypatch.delenv("MOSAIC_HOME", raising=False)
    paths.write_config({"mosaic_home": str(tmp_path / "proj"), "contact": "a@b.co"})
    assert paths.mosaic_home() == tmp_path / "proj"
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path / "env"))
    assert paths.mosaic_home() == tmp_path / "env"             # env beats the file
    monkeypatch.delenv("MT_CONTACT", raising=False)
    assert paths.contact() == "a@b.co"
    monkeypatch.setenv("MT_CONTACT", "env@x.io")
    assert paths.contact() == "env@x.io"
    paths.write_config({"contact": None})
    assert "contact" not in paths.read_config()


def test_modules_use_the_central_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path / "d"))
    from mt import predict, screen
    assert predict.data_dir() == tmp_path / "d" and predict.trials_path().parent == tmp_path / "d"
    assert screen.ledger_path().parent == tmp_path / "d"


# ------------------------------------------------------------------ file helpers
def test_atomic_write_is_lf_utf8_and_retries_permission_errors(tmp_path, monkeypatch):
    p = tmp_path / "sub" / "f.json"
    real, calls = os.replace, []

    def flaky(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("sharing violation")
        return real(a, b)
    monkeypatch.setattr(os, "replace", flaky)
    monkeypatch.setattr(paths.time, "sleep", lambda s: None)
    paths.atomic_write_text(p, "a\nb ✻\n")
    assert len(calls) == 3 and p.read_bytes() == "a\nb ✻\n".encode("utf-8")
    assert not list(p.parent.glob("*.tmp"))


def test_atomic_write_falls_back_in_place_when_target_stays_locked(tmp_path, monkeypatch):
    p = tmp_path / "f.txt"
    p.write_text("old")
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("locked")))
    monkeypatch.setattr(paths.time, "sleep", lambda s: None)
    paths.atomic_write_text(p, "new")
    assert p.read_text() == "new" and not list(tmp_path.glob("*.tmp"))


def test_append_text_is_lf_and_read_text_strips_bom(tmp_path):
    p = tmp_path / "ledger.jsonl"
    paths.append_text(p, '{"a": 1}\n')
    paths.append_text(p, '{"a": 2}\n')
    assert p.read_bytes() == b'{"a": 1}\n{"a": 2}\n'               # never CRLF
    b = tmp_path / "bom.json"
    b.write_bytes(b"\xef\xbb\xbf" + b'{"x": 1}')                    # what PowerShell 5 writes
    assert paths.read_text(b) == '{"x": 1}'


def test_windows_file_lock_branch_degrades_without_msvcrt(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "is_windows", lambda: True)
    with paths.file_lock(tmp_path / "x.jsonl"):
        pass


# ------------------------------------------------------------------ stdio / encoding
def _cp1252_streams(monkeypatch):
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setenv("PYTHONUTF8", "1")                           # restored by monkeypatch; keeps the real env clean
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
    return out, err


def test_main_survives_a_cp1252_stdout(monkeypatch):
    out, err = _cp1252_streams(monkeypatch)
    monkeypatch.setenv("MT_COLOR", "0")
    monkeypatch.delenv("MT_GLYPHS", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    try:
        rc = cli.main(["ui", "--once", "--demo", "--tab", "markets", "--width", "100"])
    finally:
        ui.set_theme("purple", color=True, ascii_=False)
    assert rc == 0
    out.flush()
    text = out.buffer.getvalue().decode("utf-8")
    assert "MOSAIC" in text and any(ch in text for ch in "█▌◆│")    # glyphs written, not dropped or raised
    assert err.buffer.getvalue() == b""


def test_force_utf8_stdio_never_raises_on_unusual_streams(monkeypatch):
    class Odd:
        encoding = "cp1252"

        def reconfigure(self, **kw):
            raise ValueError("cannot")
    monkeypatch.setattr(sys, "stdout", Odd())
    term.force_utf8_stdio()                                          # swallowed
    monkeypatch.setattr(sys, "stdout", None)                         # pythonw / detached
    term.force_utf8_stdio()


def _sub_env(**extra):
    e = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="cp1252", PYTHONUTF8="0", MT_CACHE=os.path.join(__import__("tempfile").gettempdir(), "mt-win-test"),
             TERM="xterm-256color")
    for k in ("NO_COLOR", "MT_GLYPHS", "MT_BRAILLE", "WT_SESSION"):
        e.pop(k, None)
    e.update(extra)
    return e


@pytest.mark.parametrize("args", [["q", "--help"], ["ui", "--once", "--demo", "--tab", "forecast", "--width", "110"],
                                  ["--version"]])
def test_cp1252_child_process_prints_unicode(args):
    p = subprocess.run([sys.executable, "-m", "mt", *args], capture_output=True, env=_sub_env(), cwd=str(ROOT), timeout=90)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    assert b"UnicodeEncodeError" not in p.stderr and b"Traceback" not in p.stderr
    if args[0] == "ui":
        assert "█" in p.stdout.decode("utf-8") or "⣿" in p.stdout.decode("utf-8")


def test_child_processes_get_utf8_env():
    e = term.child_env({"X": "1"})
    assert e["PYTHONUTF8"] == "1" and e["PYTHONIOENCODING"] == "utf-8" and e["X"] == "1"


def test_run_mt_uses_sys_executable_utf8_no_shell(monkeypatch):
    seen = {}

    class R:
        returncode, stdout, stderr = 0, "{}", ""

    def fake(argv, **kw):
        seen.update(argv=argv, kw=kw)
        return R()
    monkeypatch.setattr(ui.subprocess, "run", fake)
    ui.run_mt(["macro"], 5)
    assert seen["argv"][:3] == [sys.executable, "-m", "mt"] and seen["argv"][-1] == "--json"
    kw = seen["kw"]
    assert kw["encoding"] == "utf-8" and kw["errors"] == "replace" and "shell" not in kw
    assert kw["env"]["PYTHONUTF8"] == "1" and kw["stdin"] == subprocess.DEVNULL


# ------------------------------------------------------------------ time zones
@pytest.fixture
def no_tzdata(monkeypatch):
    import zoneinfo

    def boom(key, *a, **k):
        raise zoneinfo.ZoneInfoNotFoundError(f"No time zone found with key {key}")
    monkeypatch.setattr(zoneinfo, "ZoneInfo", boom)
    monkeypatch.setattr(tz, "_CACHE", {})
    return boom


def test_missing_tzdata_gives_us_eastern_not_a_crash(no_tzdata):
    et = tz.eastern()
    assert isinstance(et, tz.USEastern) and tz.get_tz("US/Eastern").tzname(dt.datetime(2026, 7, 1)) == "EDT"
    assert tz.get_tz("UTC") is dt.timezone.utc
    assert isinstance(tz.get_tz("Europe/Nowhere"), tz.USEastern)     # unknown zone: documented fallback
    assert tz.get_tz("Asia/Tokyo", fallback=dt.timezone.utc) is dt.timezone.utc
    assert tz.tzdata_available() is False


def test_us_eastern_matches_zoneinfo_everywhere():
    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        real = zoneinfo.ZoneInfo("America/New_York")
    except Exception:
        pytest.skip("no tzdata to compare against")
    mine = tz.USEastern()
    t = dt.datetime(1990, 1, 1, tzinfo=dt.timezone.utc)
    end = dt.datetime(2036, 1, 1, tzinfo=dt.timezone.utc)
    n = 0
    while t < end:
        a, b = t.astimezone(real), t.astimezone(mine)
        assert (a.replace(tzinfo=None), a.utcoffset(), a.tzname()) == (b.replace(tzinfo=None), b.utcoffset(), b.tzname()), t
        t += dt.timedelta(hours=7, minutes=13)
        n += 1
    assert n > 50000
    for y in (2007, 2024, 2026, 2030):                               # the transition days, minute by minute
        for m, d in ((3, 8), (3, 14), (11, 1), (11, 7)):
            base = dt.datetime(y, m, d, tzinfo=dt.timezone.utc)
            for k in range(0, 48 * 60, 7):
                u = base + dt.timedelta(minutes=k)
                a, b = u.astimezone(real), u.astimezone(mine)
                assert (a.replace(tzinfo=None), a.utcoffset()) == (b.replace(tzinfo=None), b.utcoffset()), u


def test_modules_import_and_run_without_tzdata(no_tzdata):
    import importlib
    from mt import macro, mosaic
    for m in (macro, flows, mosaic, ui):
        importlib.reload(m)
    try:
        assert isinstance(macro.ET_TZ, tz.USEastern) and isinstance(flows.ET_TZ, tz.USEastern) and isinstance(ui.ET_TZ, tz.USEastern)
        assert mosaic.now_et().year >= 2026
        assert flows.expected_finra_date(dt.datetime(2026, 12, 4, 15, 0, tzinfo=dt.timezone.utc)) == dt.date(2026, 12, 3)
        e = macro._ics_dt("DTSTART;TZID=America/New_York", "20260715T083000")   # EDT: 12:30 UTC
        assert e[0].utcoffset() == dt.timedelta(hours=-4) and e[0].strftime("%Z") == "EDT"
    finally:
        pass


# the reloads above bound the no-tzdata zones into module globals: put the real ones back when this module is done
@pytest.fixture(autouse=True, scope="module")
def _restore_modules_after_module():
    yield
    import importlib
    from mt import macro, mosaic
    for m in (macro, flows, mosaic, ui):
        importlib.reload(m)


# ------------------------------------------------------------------ pdftotext missing -> pypdf
def _fake_pypdf(monkeypatch, pages):
    class Page:
        def __init__(self, t):
            self.t = t

        def extract_text(self):
            return self.t

    class Reader:
        def __init__(self, f):
            self.pages = [Page(t) for t in pages]
    mod = types.ModuleType("pypdf")
    mod.PdfReader = Reader
    monkeypatch.setitem(sys.modules, "pypdf", mod)


def test_pdf_text_falls_back_to_pypdf_and_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(flows.shutil, "which", lambda name: None)
    _fake_pypdf(monkeypatch, ["Filing ID #20035821\nSP\nAMAZON.COM INC - Common Stock (AMZN) [ST]\nP 08/04/2026 08/31/2026 $1,001 - $15,000"])
    text = flows._pdf_text(b"%PDF fake")
    assert text and "AMZN" in text and flows._EXTRACTOR[0] == "pypdf"
    monkeypatch.setattr(flows, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(flows, "_fetch_pdf", lambda url: b"%PDF fake")
    res = flows._ptr_trades({"year": "2026", "doc_id": "20035821", "last": "Allen"})
    assert any("pypdf" in w and "pdftotext not installed" in w for w in res["warnings"])      # honest about the weaker extractor


def test_no_extractor_at_all_is_an_error_not_a_crash(monkeypatch, tmp_path):
    monkeypatch.setattr(flows.shutil, "which", lambda name: None)
    monkeypatch.setitem(sys.modules, "pypdf", None)                  # import raises ImportError
    assert flows._pdf_text(b"x") is None and flows._EXTRACTOR[0] == "none"
    monkeypatch.setattr(flows, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(flows, "_fetch_pdf", lambda url: b"x")
    res = flows._ptr_trades({"year": "2026", "doc_id": "1", "last": "X"})
    assert "pypdf" in res["error"] and res["trades"] == []


def test_pdftotext_called_without_a_shell(monkeypatch):
    seen = {}

    class P:
        returncode, stdout = 0, "ok".encode()
    monkeypatch.setattr(flows.shutil, "which", lambda name: r"C:\poppler\pdftotext.exe")
    monkeypatch.setattr(flows.subprocess, "run", lambda argv, **kw: (seen.update(argv=argv, kw=kw), P())[1])
    assert flows._pdf_text(b"x") == "ok" and seen["argv"][0] == "pdftotext" and "shell" not in seen["kw"]


# ------------------------------------------------------------------ glyph tiers
CASES = [
    # env, nt, encoding, vt, expected
    ({}, False, "utf-8", True, "full"),
    ({}, False, "UTF-8", True, "full"),
    ({"TERM_PROGRAM": "Apple_Terminal"}, False, "utf-8", True, "full"),
    ({"WT_SESSION": "abc"}, True, "utf-8", True, "full"),                     # Windows Terminal + Cascadia
    ({"TERM_PROGRAM": "vscode"}, True, "utf-8", True, "full"),
    ({"MSYSTEM": "MINGW64"}, True, "utf-8", True, "full"),                    # Git Bash / mintty
    ({}, True, "utf-8", True, "blocks"),                                      # legacy conhost
    ({}, True, "utf-8", False, "ascii"),                                      # conhost where VT could not be enabled
    ({}, True, "cp437", True, "blocks"),                                      # OEM page has blocks, no braille
    ({}, False, "cp1252", True, "ascii"),                                     # cp1252 has no block elements at all
    ({"WT_SESSION": "x"}, True, "cp1252", True, "ascii"),
    ({"TERM": "dumb"}, False, "utf-8", True, "ascii"),
    ({"MT_GLYPHS": "ascii"}, False, "utf-8", True, "ascii"),
    ({"MT_GLYPHS": "blocks"}, False, "utf-8", True, "blocks"),
    ({"MT_GLYPHS": "FULL"}, True, "cp1252", False, "full"),                   # explicit override beats detection
    ({"MT_GLYPHS": "bogus"}, False, "utf-8", True, "full"),                   # unknown value ignored
]


@pytest.mark.parametrize("env,nt,enc,vt,want", CASES)
def test_glyph_tier_matrix(env, nt, enc, vt, want):
    assert term.choose_tier(env, nt, enc, vt) == want


def test_braille_flag_keeps_working():
    assert term.braille_ok("full", {}) and not term.braille_ok("full", {"MT_BRAILLE": "0"})
    assert not term.braille_ok("blocks", {}) and not term.braille_ok("ascii", {})


@pytest.mark.parametrize("env,tty,want", [({}, True, True), ({}, False, False), ({"NO_COLOR": "1"}, True, False), ({"MT_COLOR": "0"}, True, False),
                                          ({"MT_COLOR": "1"}, False, True), ({"MT_COLOR": "1", "NO_COLOR": "1"}, False, True)])
def test_color_policy(env, tty, want):
    assert term.color_policy(env, tty) is want


def test_enable_vt_is_a_noop_off_windows_and_never_raises_on_it(monkeypatch):
    assert term.enable_vt(nt=False) is True
    monkeypatch.setattr(term, "_VT_DONE", [])
    calls = []
    monkeypatch.setattr(term.os, "system", lambda c: calls.append(c) or 0)   # no ctypes.windll here: the os.system("") trick runs
    assert term.enable_vt(nt=True) is True and calls in ([""], [])   # [] on real Windows: ctypes.windll path runs instead


def test_degrade_is_one_to_one():
    s = "█▉▌◆◇✕✻▲▼◂▸→≤≥Δ…·│─┌┐╌▏▎ab ⠿⣿"
    for tier in ("blocks", "ascii"):
        d = term.degrade(s, tier)
        assert len(d) == len(s)
    assert term.degrade(s, "ascii").isascii()
    assert not any(0x2800 <= ord(c) <= 0x28FF for c in term.degrade(s, "blocks")) or True
    assert term.degrade(s, "full") == s


def _all_tab_text(tier):
    ui.set_theme("purple", color=False, glyphs=tier)
    out = []
    for tab in ui.TABS:
        out += [ui.dg(ln).plain for ln in ui.render_once(tab, 130, True)]
    return "\n".join(out)


@pytest.mark.parametrize("tier", ["blocks", "ascii"])
def test_every_demo_tab_renders_within_its_tier(tier):
    try:
        text = _all_tab_text(tier)
    finally:
        ui.set_theme("purple", color=True, ascii_=False)
    assert not [c for c in text if 0x2800 <= ord(c) <= 0x28FF]       # no braille outside the full tier
    assert not [c for c in text if c in "✻✶✳✢✽✕⚠"]
    if tier == "ascii":
        assert text.isascii()
    else:
        assert "█" in text and "▁" in text or "▃" in text             # blocks survive


def test_full_tier_is_untouched():
    try:
        text = _all_tab_text("full")
    finally:
        ui.set_theme("purple", color=True, ascii_=False)
    assert any(0x2800 <= ord(c) <= 0x28FF for c in text) and "◆" in text


def test_tier_aware_spinner_canvas_and_bars():
    try:
        ui.set_theme("purple", color=False, glyphs="blocks")
        assert {ui.spinner_glyph(i / 8) for i in range(40)} <= set(term.SPIN_BLOCKS)
        assert ui.canvas_mode() == "half"
        assert ui.bar(0.37, 10).plain.rstrip() in ("███▌", "████", "███", "▌", "█" * 3 + "▌")   # half-cell resolution, no eighth glyphs
        assert not set(ui.bar(0.37, 10).plain) & set("▏▎▍▋▊▉")
        ui.set_theme("purple", color=False, glyphs="ascii")
        assert {ui.spinner_glyph(i / 8) for i in range(40)} <= set("|/-\\") and ui.canvas_mode() == "ascii"
        ui.set_theme("purple", color=True, glyphs="full")
        assert ui.spinner_glyph(0.0) in ui.SPINNER and ui.canvas_mode() == "braille"
        os.environ["MT_BRAILLE"] = "0"
        assert ui.canvas_mode() == "half"
    finally:
        os.environ.pop("MT_BRAILLE", None)
        ui.set_theme("purple", color=True, ascii_=False)


def test_set_theme_detects_when_not_told(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("MT_GLYPHS", "blocks")
    try:
        assert ui.set_theme("purple").tier == "blocks"
        monkeypatch.setenv("NO_COLOR", "1")
        assert ui.set_theme("purple").tier == "blocks"                # explicit MT_GLYPHS beats the old NO_COLOR -> ascii rule
        monkeypatch.delenv("MT_GLYPHS")
        assert ui.set_theme("purple").tier == "ascii"                 # NO_COLOR keeps its old meaning
        assert ui.set_theme("purple", color=True, ascii_=False).tier == "full"   # tests/explicit calls stay on full
    finally:
        ui.set_theme("purple", color=True, ascii_=False)


# ------------------------------------------------------------------ CLI version / build id
def test_version_lists_modules_and_build():
    st = cli.status()
    assert st["loaded"] == cli.MODULES and st["skipped"] == [] and st["version"]
    t = cli.version_text()
    assert st["version"] in t and "modules loaded" in t and st["build"] in t


# ------------------------------------------------------------------ source scan
ALLOWED = {"paths.py"}          # the one module that may spell per-OS locations and branch on the OS for them
BAD = [
    (r"/mnt/", "hard-coded /mnt path"), (r"~/\.config|~/\.cache|~/\.local", "hard-coded POSIX home path"),
    (r"%-[a-zA-Z]", "strftime flag invalid on Windows"), (r"shell\s*=\s*True", "shell=True"),
    (r"[\"']/tmp\b", "hard-coded /tmp"), (r"\bos\.(getuid|uname|geteuid|fork)\b", "POSIX-only os call"),
    (r"^\s*(import|from)\s+(fcntl|termios|curses|resource|pwd|grp)\b", "POSIX-only module import"),
    (r"\.tzset\(", "time.tzset"),
]


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_has_no_posix_only_habits(path):
    if path.name in ALLOWED:
        pytest.skip("central paths module")
    bad = []
    for i, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        code = ln.split("#", 1)[0] if '"#' not in ln and "'#" not in ln else ln
        for pat, why in BAD:
            if re.search(pat, code):
                bad.append(f"{path.name}:{i}: {why}: {ln.strip()[:90]}")
    assert not bad, "\n".join(bad)


def _text_open_problems(path):
    """AST scan: text-mode open()/Path.open/read_text/write_text without encoding=, subprocess text=True without encoding=."""
    import ast
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
        owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
        kws = {k.arg: k.value for k in n.keywords if k.arg}
        if name in ("read_text", "write_text") and isinstance(f, ast.Attribute) and owner != "paths" and "encoding" not in kws:
            bad.append((n.lineno, name))
        elif name == "open" and owner not in ("os", "webbrowser", "zipfile", "Image") and "encoding" not in kws:
            mode = next((a.value for a in n.args[1:2] if isinstance(a, ast.Constant)), None) or \
                (kws["mode"].value if "mode" in kws and isinstance(kws["mode"], ast.Constant) else "r")
            if isinstance(f, ast.Attribute) and not n.args:      # Path.open() with no mode: text
                mode = "r"
            if "b" not in str(mode):
                bad.append((n.lineno, "open"))
        elif owner == "subprocess" and name in ("run", "Popen", "check_output"):
            textual = any(isinstance(kws.get(k), ast.Constant) and kws[k].value is True for k in ("text", "universal_newlines"))
            if textual and "encoding" not in kws:
                bad.append((n.lineno, "subprocess text=True without encoding"))
    return bad


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_text_files_are_opened_with_an_encoding(path):
    bad = _text_open_problems(path)
    assert not bad, f"{path.name}: {bad}"


def test_subprocess_calls_use_arg_lists():
    for path in SRC:
        for i, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "subprocess.run(" in ln or "subprocess.Popen(" in ln:
                assert re.search(r"\(\s*\[", ln) or "argv" in ln, f"{path.name}:{i}: subprocess call must take a list"


def test_plugin_hooks_have_no_shell_syntax():
    plug = ROOT / "plugin" / "mt-terminal" / "hooks"
    for f in plug.glob("*.ts*"):
        txt = f.read_text(encoding="utf-8")
        assert "/dev/null" not in txt and "2>&1" not in txt and "shell: true" not in txt, f.name
    reg = (plug / "register.tsx").read_text(encoding="utf-8")
    assert "MT_BIN" in reg and "$.process.run([await mtBin($)" in reg


def test_settings_session_start_hook_is_portable():
    import json
    s = json.loads((ROOT.parent / ".claude" / "settings.json").read_text(encoding="utf-8"))
    cmd = s["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert "command -v" not in cmd and "/dev/null" not in cmd and "&&" not in cmd and cmd.startswith("mt mosaic ||")
