"""mosaic: the one command a beginner needs (stdlib only; it starts `mt` as a child process).

  mosaic                  open the dashboard (`mt ui`); falls back to --no-anim if it crashes at start, --demo if offline
  mosaic demo             dashboard on frozen demo data (no network)
  mosaic claude [args]    Claude Code with the mt-terminal plugin loaded and `mt` on PATH (never installs Claude for you)
  mosaic doctor [--verify] [--json]  checklist of everything that can go wrong, each line OK / WARN / FAIL with a one-line fix
  mosaic update           git pull --ff-only in a checkout, else the exact ZIP steps; then refresh the dependencies
  mosaic config [contact EMAIL | contact --clear]   SEC asks for a contact in the User-Agent (sent only to sec.gov)
  mosaic version          versions and paths
  mosaic <anything else>  passed to `mt` (mosaic q SPY == mt q SPY)
Respects NO_COLOR (and MT_COLOR=0/1). Output is plain ASCII so any console shows it."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CLAUDE_INSTALL = {
    "unix": "curl -fsSL https://claude.ai/install.sh | bash",
    "ps": "irm https://claude.ai/install.ps1 | iex",
    "cmd": "curl -fsSL https://claude.ai/install.cmd -o install.cmd && install.cmd && del install.cmd",
}
CLAUDE_DOCS = "https://code.claude.com/docs/en/setup"
# (name, url, user-agent kind): the same endpoints mt really calls, so a 403 here is the 403 a panel would show.
SOURCES = [("Yahoo Finance", "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1d&interval=1d", "browser"),
           ("SEC EDGAR", "https://data.sec.gov/submissions/CIK0000320193.json", "sec"),
           ("FRED", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10&cosd=2026-11-01", "browser"),
           ("Treasury.gov", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve", "browser")]
UA_BROWSER = "Mozilla/5.0 (X11; Linux x86_64) mosaic-terminal/doctor"
NET_TIMEOUT = 8.0
MIN_PY = (3, 10)
_ORIG_ENCODING = (getattr(sys.stdout, "encoding", None) or "").lower()


# ------------------------------------------------------------------ small helpers
def is_windows():
    return sys.platform == "win32"


def is_mac():
    return sys.platform == "darwin"


def repo_root():
    """<repo>: this file is <repo>/mosaic-terminal/mt/launcher.py (an editable install keeps it there)."""
    return Path(__file__).resolve().parents[2]


def plugin_dir():
    return repo_root() / "mosaic-terminal" / "plugin" / "mt-terminal"


def bin_dir():
    """Folder of the running interpreter: the venv's bin/ (Scripts\\ on Windows), where `mt` lives."""
    return Path(sys.executable).parent


def color_on(stream=None):
    stream = stream or sys.stdout
    if os.environ.get("MT_COLOR") == "0" or "NO_COLOR" in os.environ and os.environ.get("MT_COLOR") != "1":
        return False
    if os.environ.get("MT_COLOR") == "1":
        return True
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


def paint(text, code):
    return f"\033[{code}m{text}\033[0m" if color_on() else text


def _setup_stdio():
    """Never crash on a console that cannot print a path; enable ANSI on classic Windows consoles."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    if is_windows() and color_on():
        try:
            import ctypes
            k = ctypes.windll.kernel32
            h = k.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k.GetConsoleMode(h, ctypes.byref(mode)):
                k.SetConsoleMode(h, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        except Exception:
            pass


def say(msg=""):
    print(msg, flush=True)


def child_env(extra_path=None):
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PIP_DISABLE_PIP_VERSION_CHECK", "1")
    if extra_path:
        env["PATH"] = str(extra_path) + os.pathsep + env.get("PATH", "")
    return env


def run_mt(args):
    """Run `python -m mt ARGS` with this interpreter; returns its exit code."""
    try:
        return subprocess.call([sys.executable, "-m", "mt", *args], env=child_env(bin_dir()))
    except KeyboardInterrupt:
        return 130


def user_agent(kind):
    if kind == "sec":
        try:
            from mt import core
            return core.sec_user_agent()
        except Exception:
            return "mosaic-terminal/0.1 research-tool"
    return UA_BROWSER


def probe(url, kind="browser", timeout=NET_TIMEOUT):
    """-> dict(ok, status, seconds, error). ok = the host answered 2xx/3xx; status is the real HTTP code when there
    was one; error is the real exception (`ClassName: message`), never a guess. Honours proxy env vars."""
    t0 = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": user_agent(kind), "Accept": "*/*"})
    out = {"ok": False, "status": None, "seconds": 0.0, "error": None}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(256)
            out.update(ok=True, status=r.status)
    except urllib.error.HTTPError as e:
        out.update(status=e.code, error=f"HTTPError: {e.code} {e.reason}")
    except Exception as e:
        why = getattr(e, "reason", None) or e
        out["error"] = f"{type(why).__name__}: {str(why)[:80]}"
    out["seconds"] = round(time.monotonic() - t0, 1)
    return out


def reachable(url, timeout=NET_TIMEOUT, kind="browser"):
    """-> (answered, detail). Any HTTP answer, even 403, proves the host is reachable; detail has the real status."""
    r = probe(url, kind, timeout)
    if r["status"] is not None:
        return True, f"HTTP {r['status']} in {r['seconds']}s"
    return False, r["error"] or "unreachable"


def online():
    return reachable(SOURCES[0][1], timeout=3.0)[0]


def find_claude():
    """Path of the Claude Code CLI or None: PATH first, then the places its installers use."""
    p = shutil.which("claude")
    if p:
        return p
    home = Path.home()
    if is_windows():
        local, roam = os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")
        cands = [home / ".local" / "bin" / "claude.exe", home / ".claude" / "local" / "claude.exe"]
        if local:
            cands += [Path(local) / "Programs" / "claude" / "claude.exe", Path(local) / "Programs" / "Claude Code" / "claude.exe"]
        if roam:
            cands += [Path(roam) / "npm" / "claude.cmd"]
    else:
        cands = [home / ".local" / "bin" / "claude", home / ".claude" / "local" / "claude",
                 Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")]
    for c in cands:
        try:
            if c.is_file():
                return str(c)
        except OSError:
            pass
    return None


def claude_hint():
    if is_windows():
        return [f"PowerShell:  {CLAUDE_INSTALL['ps']}", f"CMD:         {CLAUDE_INSTALL['cmd']}"]
    return [f"Terminal:  {CLAUDE_INSTALL['unix']}"]


def pkg_version(name):
    try:
        from importlib import metadata
        return metadata.version(name)
    except Exception:
        return None


# ------------------------------------------------------------------ commands
def cmd_ui(args):
    plain = "--once" in args or not sys.stdout.isatty()
    args = list(args)
    if not plain and "--demo" not in args and not online():
        say(paint("No internet (Yahoo unreachable): opening the demo data. Run  mosaic  again when online.", "33"))
        args.append("--demo")
    t0 = time.monotonic()
    rc = run_mt(["ui", *args])
    if rc not in (0, 130, -2) and not plain and "--no-anim" not in args and time.monotonic() - t0 < 6:
        say(paint("The dashboard stopped at start-up; retrying without animation (run  mosaic doctor  if this repeats).", "33"))
        rc = run_mt(["ui", "--no-anim", *args])
    return rc


def cmd_demo(args):
    return cmd_ui(["--demo", *args])


def cmd_claude(args):
    exe = find_claude()
    if not exe:
        say(paint("Claude Code is not installed (mosaic never installs it for you). Official install command:", "33"))
        for ln in claude_hint():
            say("  " + ln)
        say(f"Then open a NEW terminal window and run  mosaic claude  again. Details: {CLAUDE_DOCS}")
        say("You also need a Claude account (Pro, Max, Team, Enterprise or Console); `claude` walks you through login.")
        return 1
    pd = plugin_dir()
    if not pd.is_dir():
        say(f"Plugin folder not found: {pd}\nRun the installer again from the full extracted folder.")
        return 1
    cmd = [exe, "--plugin-dir", str(pd), *args]
    try:
        return subprocess.call(cmd, env=child_env(bin_dir()))
    except KeyboardInterrupt:
        return 130
    except OSError as e:
        say(f"Could not start Claude Code ({e}). Try running  claude  on its own first.")
        return 1


def cmd_version(args):
    say(f"mosaic-terminal {pkg_version('mosaic-terminal') or 'unknown'}")
    say(f"python {sys.version.split()[0]} at {sys.executable}")
    say(f"folder {repo_root()}")
    return 0


def mask(email):
    user, _, dom = email.partition("@")
    return (user[:1] + "***@" + dom) if dom else "***"


def cmd_config(args):
    try:
        from mt import core
    except Exception as e:
        say(f"mt is not importable ({e}); run the installer again.")
        return 1
    if args[:1] == ["contact"]:
        if args[1:] == ["--clear"]:
            core.set_config("contact", None)
            say("Contact removed.")
            return 0
        if len(args) != 2 or "@" not in args[1] or "." not in args[1].split("@")[-1] or " " in args[1]:
            say("usage: mosaic config contact you@example.com   (or --clear)")
            return 2
        core.set_config("contact", args[1].strip())
        say(f"Saved contact {mask(args[1])} to {core.config_path()}")
        say("It is sent only to sec.gov as part of the User-Agent, because SEC requires it.")
        return 0
    cfg = core.get_config()
    say(f"config file: {core.config_path()}")
    say(f"SEC contact: {mask(cfg['contact']) if cfg.get('contact') else 'not set (mosaic config contact you@example.com)'}"
        + ("  [MT_CONTACT env overrides]" if os.environ.get("MT_CONTACT") else ""))
    return 0


def uv_path():
    p = shutil.which("uv")
    if p:
        return p
    for c in (Path.home() / ".local" / "bin" / ("uv.exe" if is_windows() else "uv"), Path.home() / ".cargo" / "bin" / "uv"):
        if c.is_file():
            return str(c)
    return None


def refresh_dependencies(root=None):
    """The installer's pip step: `pip install -e mosaic-terminal` (or the uv equivalent for pip-less uv venvs)."""
    pkg = str((root or repo_root()) / "mosaic-terminal")
    env = child_env()
    have_pip = subprocess.call([sys.executable, "-m", "pip", "--version"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=env) == 0
    if have_pip:
        cmd = [sys.executable, "-m", "pip", "install", "-q", "--upgrade", "-e", pkg]
    elif uv_path():
        cmd = [uv_path(), "pip", "install", "-q", "--python", sys.executable, "--upgrade", "-e", pkg]
    else:
        say("Neither pip nor uv is available here; run the installer again (Install-Mac.command / Install-Windows.bat).")
        return 1
    return subprocess.call(cmd, env=env)


def zip_steps():
    return ["No git here, so update by re-downloading:",
            "  1. On the project page click  Code > Download ZIP  and extract it.",
            "  2. Copy the extracted files over this folder (replace when asked), or just use the new folder.",
            "  3. Run the installer again (Install-Mac.command / Install-Windows.bat). It keeps your settings."]


def cmd_update(args):
    root = repo_root()
    rc = 0
    git = shutil.which("git")
    if (root / ".git").exists() and git:
        say("Updating from git (fast-forward only) ...")
        rc = subprocess.call([git, "-C", str(root), "pull", "--ff-only"])
        if rc != 0:
            say(paint("git pull failed (local changes or no network). Nothing was overwritten.", "31"))
            return rc
    else:
        for ln in zip_steps():
            say(ln)
    say("Refreshing dependencies ...")
    rc = refresh_dependencies(root)
    if rc == 0:
        say("Done. Now at mosaic-terminal " + (pkg_version("mosaic-terminal") or "?"))
    return rc


# ------------------------------------------------------------------ doctor
class Check:
    def __init__(self, status, label, detail="", fix=""):
        self.status, self.label, self.detail, self.fix = status, label, detail, fix


OK, WARN, FAIL = "OK", "WARN", "FAIL"
_CODE = {OK: "32", WARN: "33", FAIL: "1;31"}


def chk_python():
    v, path = sys.version_info, sys.executable
    if tuple(v[:2]) < MIN_PY:
        return Check(FAIL, "Python", f"{v[0]}.{v[1]}.{v[2]} at {path}", "mt needs 3.10+: run the installer again (it fetches its own Python)")
    return Check(OK, "Python", f"{v[0]}.{v[1]}.{v[2]} at {path}")


def chk_venv():
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        return Check(OK, "Virtual env", sys.prefix)
    return Check(WARN, "Virtual env", "not inside a venv", "fine if you installed on purpose; the installer uses <folder>/.venv")


def chk_packages():
    out = []
    for name, need in (("mosaic-terminal", True), ("requests", True), ("numpy", True), ("textual", True), ("rich", True)):
        v = pkg_version(name)
        if v:
            out.append(Check(OK, name, v))
        else:
            out.append(Check(FAIL if need else WARN, name, "missing", "run the installer again (re-run is safe)"))
    if is_windows():
        v = pkg_version("tzdata")
        out.append(Check(OK, "tzdata", v) if v else Check(FAIL, "tzdata", "missing (Windows has no time-zone database)", "pip install tzdata, or run the installer again"))
    return out


def chk_network():
    def one(src):
        name, url, kind = src
        r = probe(url, kind)
        label = f"Feed: {name}"
        if r["ok"]:
            return Check(OK, label, f"HTTP {r['status']} in {r['seconds']}s")
        st = r["status"]
        if st is None:
            return Check(WARN, label, r["error"] or "unreachable",
                         "check internet / VPN / proxy / firewall (set HTTPS_PROXY if you use one); `mosaic demo` works offline")
        if kind == "sec" and st in (403, 429):
            return Check(WARN, label, f"HTTP {st}: SEC refuses this User-Agent", "mosaic config contact you@example.com")
        if st == 429:
            return Check(WARN, label, "HTTP 429: rate limited", "wait a minute and run doctor again")
        return Check(WARN, label, f"HTTP {st} in {r['seconds']}s", "the source is refusing or failing; retry later, or try another network")
    with ThreadPoolExecutor(len(SOURCES)) as ex:
        return list(ex.map(one, SOURCES))


def chk_modules():
    """Every `mt` command module must import: a missing dependency or a stale download hides commands."""
    try:
        from mt import cli
        st = cli.status()
    except Exception as e:
        return Check(FAIL, "mt modules", f"{type(e).__name__}: {e}", "run the installer again")
    if not st["skipped"]:
        return Check(OK, "mt modules", f"{len(st['loaded'])} loaded (build {st['build']})")
    return Check(FAIL, "mt modules", "skipped: " + "; ".join(st["skipped"]),
                 "re-run the installer (Install-Mac.command / Install-Windows.bat); a plain name means the download is older than the branch")


def chk_terminal_size():
    try:
        if not sys.stdout.isatty():
            return Check(WARN, "Terminal size", "output is not a terminal", "run  mosaic doctor  in a real terminal window")
    except (AttributeError, ValueError):
        pass
    c, r = shutil.get_terminal_size((80, 24))
    if c >= 100 and r >= 30:
        return Check(OK, "Terminal size", f"{c}x{r}")
    return Check(WARN, "Terminal size", f"{c}x{r}", "enlarge the window to 100x30 or more (maximise it); narrower works but drops panels")


def chk_color():
    env = os.environ
    if "NO_COLOR" in env:
        return Check(WARN, "Color", "NO_COLOR is set: plain text mode", "unset NO_COLOR for the purple theme")
    ct = env.get("COLORTERM", "").lower()
    if ct in ("truecolor", "24bit") or env.get("WT_SESSION"):
        return Check(OK, "Color", "truecolor")
    term = env.get("TERM", "")
    if "256color" in term or env.get("TERM_PROGRAM") in ("Apple_Terminal", "iTerm.app", "vscode"):
        return Check(OK, "Color", f"256 colors (TERM={term or env.get('TERM_PROGRAM')}); the palette is approximated")
    return Check(WARN, "Color", f"limited (TERM={term or 'unset'})",
                 "use Windows Terminal (Windows) or Terminal/iTerm (Mac); MT_COLOR=1 forces color")


def chk_utf8():
    enc = _ORIG_ENCODING or (getattr(sys.stdout, "encoding", "") or "").lower()
    if enc.replace("_", "-") in ("utf-8", "utf8", "utf-8-sig"):
        return Check(OK, "UTF-8 output", enc)
    return Check(WARN, "UTF-8 output", enc or "unknown", "mt forces UTF-8 itself; if you see ? or boxes set PYTHONUTF8=1 (Windows: chcp 65001)")


def chk_glyphs():
    env = os.environ
    if env.get("MT_GLYPHS"):
        return Check(OK, "Glyphs", f"MT_GLYPHS={env['MT_GLYPHS']} (set by you)")
    if env.get("TERM") in ("dumb", "linux"):
        return Check(WARN, "Glyphs", f"TERM={env['TERM']} cannot draw braille", "MT_GLYPHS=ascii mosaic  (or use a graphical terminal)")
    if is_windows() and not any(env.get(k) for k in ("WT_SESSION", "TERM_PROGRAM", "MSYSTEM", "ConEmuPID", "VSCODE_PID")):
        return Check(WARN, "Glyphs", "classic Windows console: braille/blocks may show as boxes",
                     "open Windows Terminal (Start menu; built into Windows 11) or set MT_GLYPHS=blocks")
    return Check(OK, "Glyphs", "braille and block glyphs expected to render; if you see boxes set MT_GLYPHS=blocks")


def chk_claude():
    p = find_claude()
    if p:
        return Check(OK, "Claude Code", p)
    return Check(WARN, "Claude Code", "not found (optional)", claude_hint()[0].strip() + "   then: mosaic claude")


def chk_pdf():
    has_txt, has_py = bool(shutil.which("pdftotext")), bool(pkg_version("pypdf"))
    if has_txt or has_py:
        return Check(OK, "PDF text (congress)", ", ".join(n for n, f in (("pdftotext", has_txt), ("pypdf", has_py)) if f))
    return Check(WARN, "PDF text (congress)", "neither pdftotext nor pypdf", "pip install pypdf (or run the installer again)")


def chk_dirs():
    try:
        from mt import paths
        dirs = {"config": paths.config_dir(), "data": paths.data_dir(), "cache": paths.cache_dir()}
    except Exception:
        h = Path.home()
        dirs = {"config": h / ".config" / "mosaic-terminal", "cache": h / ".cache" / "mosaic-terminal"}
    out = []
    for k, d in dirs.items():
        try:
            Path(d).mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=d):
                pass
            out.append(Check(OK, f"Writable {k} dir", str(d)))
        except OSError as e:
            out.append(Check(FAIL, f"Writable {k} dir", f"{d}: {e.strerror or e}", f"fix permissions or set MT_{k.upper()} to a folder you own"))
    return out


def chk_contact():
    try:
        from mt import core
        if core.has_sec_contact():
            return Check(OK, "SEC contact", "set (sent only to sec.gov)")
    except Exception:
        pass
    return Check(WARN, "SEC contact", "not set; SEC may refuse anonymous requests (filings, insider, 13F)",
                 "mosaic config contact you@example.com")


def chk_verify():
    try:
        p = subprocess.run([sys.executable, "-m", "mt", "verify"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=240, env=child_env(bin_dir()))
    except subprocess.TimeoutExpired:
        return Check(WARN, "mt verify", "timed out after 240s", "run  mt verify  later; sources may be slow")
    except OSError as e:
        return Check(FAIL, "mt verify", str(e), "run the installer again")
    tail = (p.stdout or p.stderr or "").strip().splitlines()
    detail = tail[-1][:90] if tail else f"exit {p.returncode}"
    return Check(OK if p.returncode == 0 else FAIL, "mt verify", detail,
                 "" if p.returncode == 0 else "run  mt verify  to see which source disagrees; do not trust numbers until resolved")


def run_checks(verify=False):
    checks = []
    for fn in (chk_python, chk_venv, chk_packages, chk_modules, chk_network, chk_terminal_size, chk_color, chk_utf8, chk_glyphs,
               chk_claude, chk_pdf, chk_dirs, chk_contact):
        try:
            r = fn()
        except Exception as e:  # a broken check must not hide the others
            r = Check(FAIL, fn.__name__.replace("chk_", ""), f"check crashed: {type(e).__name__}: {e}")
        checks += r if isinstance(r, list) else [r]
    if verify:
        checks.append(chk_verify())
    return checks


def cmd_doctor(args):
    checks = run_checks(verify="--verify" in args)
    n = {st: sum(1 for c in checks if c.status == st) for st in (OK, WARN, FAIL)}
    if "--json" in args:
        import json
        say(json.dumps({"folder": str(repo_root()), "ok": n[OK], "warn": n[WARN], "fail": n[FAIL],
                        "checks": [{"status": c.status, "check": c.label, "detail": c.detail, "fix": c.fix} for c in checks]}, indent=2))
        return 1 if n[FAIL] else 0
    say(f"mosaic doctor  (folder {repo_root()})")
    for c in checks:
        say(f"[{paint(c.status.center(4), _CODE[c.status])}] {c.label:<26} {c.detail}")
        if c.status != OK and c.fix:
            say(f"       fix: {c.fix}")
    say(f"{n[OK]} ok, {n[WARN]} warn, {n[FAIL]} fail" + ("" if "--verify" in args else "   (add --verify to cross-check the data sources)"))
    return 1 if n[FAIL] else 0


# ------------------------------------------------------------------ entry
HELP = __doc__.split("Respects NO_COLOR")[0].strip()


def main(argv=None):
    _setup_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return cmd_ui([])
    cmd, rest = argv[0], argv[1:]
    table = {"ui": cmd_ui, "demo": cmd_demo, "claude": cmd_claude, "doctor": cmd_doctor, "update": cmd_update,
             "version": cmd_version, "--version": cmd_version, "-V": cmd_version, "config": cmd_config}
    if cmd in ("help", "-h", "--help"):
        say(HELP)
        return 0
    if cmd in table:
        try:
            return table[cmd](rest) or 0
        except KeyboardInterrupt:
            return 130
    return run_mt(argv)


if __name__ == "__main__":
    sys.exit(main())
