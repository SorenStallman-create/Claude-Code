"""mosaic: the one command a beginner needs (stdlib only; it starts `mt` as a child process).

  mosaic                  open the dashboard (`mt ui`); falls back to --no-anim if it crashes at start, --demo if offline
  mosaic demo             dashboard on frozen demo data (no network)
  mosaic app [--port N] [--browser] [--dry-run] [--vnext]   the native Mosaic app window
  mosaic amon             Amon Sul: what changed in what you own, and what it could cost you
  mosaic claude [args]    Claude Code with the mt-terminal plugin loaded and `mt` on PATH (never installs Claude for you)
  mosaic doctor [--verify] [--json]  checklist of everything that can go wrong, each line OK / WARN / FAIL with a one-line fix
  mosaic update           git pull --ff-only in a checkout, else the exact ZIP steps; then refresh the dependencies
  mosaic config [contact EMAIL | contact --clear]   SEC asks for a contact in the User-Agent (sent only to sec.gov)
  mosaic schedule on|off|status|run   log + score the forward ledgers (mt forecast / mt screen / mt next) every weekday at 16:40 New York time
                          on: macOS launchd agent (Windows: Task Scheduler; Linux: prints a crontab line); off: remove it;
                          status: installed?, next run, last run, ledger counts; run: do the job once now (never crashes, exit 0)
  mosaic version          versions and paths
  mosaic <anything else>  passed to `mt` (mosaic q SPY == mt q SPY)
Respects NO_COLOR (and MT_COLOR=0/1). Output is plain ASCII so any console shows it."""
import datetime as dt
import json
import os
import plistlib
import re
import shlex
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


def cmd_app(args):
    return run_mt(["app", *args])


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


# ------------------------------------------------------------------ schedule (forward ledgers, every weekday after the US close)
SCHED_LABEL = "com.mosaic.terminal.log"
SCHED_TASK = "MosaicTerminalLog"
SCHED_ET = (16, 40)                     # 16:40 America/New_York: 40 minutes after the close, Yahoo has the settled bar
SCHED_BASE = ["SPY", "QQQ", "IWM"]
SCHED_RETRY_DELAYS = (30, 120)          # seconds between attempts at a step that failed for a network reason
SCHED_TIMEOUT = {"forecast": 300, "screen": 1500, "next": 900}
ISO_DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
_NET_RE = re.compile(r"connection|timed? ?out|timeout|resolve|dns|network|unreachable|temporar|offline|no route|ssl|proxy|"
                     r"http (429|5\d\d)|rate limit|name or service|max retries|remote end closed", re.I)


def sched_log_path():
    from mt import paths
    return paths.data_dir() / "schedule.log"


def sched_out_paths():
    from mt import paths
    return paths.data_dir() / "schedule.out.log", paths.data_dir() / "schedule.err.log"


def sched_command():
    """The job as an argv list: this interpreter, so the scheduler uses the same environment as `mosaic`."""
    return [sys.executable, "-m", "mt.launcher", "schedule", "run"]


def local_schedule(ref=None, local_tz=None, et=SCHED_ET):
    """16:40 New York on a Monday-Friday, as the machine's local clock -> dict(days, hour, minute, tz, et_label).
    days are ISO weekdays (1=Mon .. 7=Sun) in LOCAL time (a zone far east of New York moves the run to the next day).
    One offset is used for the whole week (the week of the next Monday on/after `ref`): a clock change in that very
    week, or later in the year, is not followed (see SCHED_LIMIT)."""
    from mt import tz
    ref = ref or dt.date.today()
    mon = ref + dt.timedelta(days=(-ref.weekday()) % 7)
    t = dt.datetime(mon.year, mon.month, mon.day, et[0], et[1], tzinfo=tz.eastern())
    loc = t.astimezone(local_tz) if local_tz is not None else t.astimezone()
    shift = (loc.isoweekday() - 1) % 7
    days = [(i + shift) % 7 + 1 for i in range(5)]
    return {"days": days, "hour": loc.hour, "minute": loc.minute, "tz": loc.tzname() or "local",
            "et_label": f"{et[0]:02d}:{et[1]:02d} New York time"}


SCHED_LIMIT = ("The clock time is fixed at install: launchd/cron/Task Scheduler use your machine's local time and do not follow the "
               "US daylight-saving change if your time zone does not change on the same dates as New York's. "
               "Run  mosaic schedule on  again after a clock change (or if you travel) to re-sync.")


def build_plist(sched, argv, out_path, err_path, env=None):
    """launchd agent as bytes (XML plist). One StartCalendarInterval per weekday; not run at load."""
    d = {"Label": SCHED_LABEL, "ProgramArguments": [str(a) for a in argv],
         "StartCalendarInterval": [{"Weekday": w, "Hour": sched["hour"], "Minute": sched["minute"]} for w in sched["days"]],
         "RunAtLoad": False, "StandardOutPath": str(out_path), "StandardErrorPath": str(err_path),
         "ProcessType": "Background", "EnvironmentVariables": {"PYTHONUTF8": "1", **(env or {})}}
    return plistlib.dumps(d, fmt=plistlib.FMT_XML)


def _passthrough_env():
    """Folder overrides the user set in this shell (MT_CONFIG/MT_DATA/MT_CACHE/MOSAIC_HOME); never contact or secrets."""
    return {k: os.environ[k] for k in ("MT_CONFIG", "MT_DATA", "MT_CACHE", "MOSAIC_HOME") if os.environ.get(k)}


def cron_lines(sched, argv, log_path):
    """-> one crontab line (cron weekdays: 0 or 7 = Sunday). `%` is special in crontab and is escaped."""
    wd = sorted({w % 7 for w in sched["days"]})
    spec = "1-5" if wd == [1, 2, 3, 4, 5] else ",".join(str(w) for w in wd)
    cmd = " ".join(shlex.quote(str(a)) for a in argv) + f" >> {shlex.quote(str(log_path))} 2>&1"
    return f"{sched['minute']} {sched['hour']} * * {spec} " + cmd.replace("%", "\\%")


def schtasks_create(sched, argv, name=SCHED_TASK):
    """-> argv list for `schtasks /Create` (per-user task, runs only while you are logged on, no admin, no password)."""
    days = ",".join(ISO_DAYS[w - 1] for w in sched["days"])
    return ["schtasks", "/Create", "/TN", name, "/TR", subprocess.list2cmdline([str(a) for a in argv]), "/SC", "WEEKLY",
            "/D", days, "/ST", f"{sched['hour']:02d}:{sched['minute']:02d}", "/RL", "LIMITED", "/F"]


def plist_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{SCHED_LABEL}.plist"


def next_run(sched, now=None):
    """Next local datetime a Monday-Friday-style schedule fires after `now` (naive local)."""
    now = now or dt.datetime.now()
    for k in range(8):
        day = now.date() + dt.timedelta(days=k)
        if day.isoweekday() in sched["days"]:
            t = dt.datetime(day.year, day.month, day.day, sched["hour"], sched["minute"])
            if t > now:
                return t
    return None


def read_plist_schedule(path=None):
    """The schedule actually installed (from the plist on disk) -> dict(days, hour, minute) or None."""
    try:
        with open(path or plist_path(), "rb") as fh:
            d = plistlib.load(fh)
        ivs = d["StartCalendarInterval"]
        ivs = [ivs] if isinstance(ivs, dict) else ivs
        return {"days": sorted({7 if int(i["Weekday"]) == 0 else int(i["Weekday"]) for i in ivs}),
                "hour": int(ivs[0]["Hour"]), "minute": int(ivs[0]["Minute"]), "tz": "local"}
    except (OSError, KeyError, ValueError, IndexError, TypeError, plistlib.InvalidFileException):
        return None


# ---- the job
def mt_capture(args, timeout):
    """Run `python -m mt ARGS` quietly -> (returncode, stdout, stderr). Timeout / cannot start become a non-zero code."""
    try:
        p = subprocess.run([sys.executable, "-m", "mt", *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=child_env(bin_dir()))
        return p.returncode, p.stdout or "", p.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"
    except OSError as e:
        return 127, "", f"cannot start mt: {e}"


def is_network_error(text):
    return bool(_NET_RE.search(text or ""))


def _last_line(*texts):
    for t in texts:
        lines = [x.strip() for x in (t or "").strip().splitlines() if x.strip()]
        if lines:
            return lines[-1][:160]
    return "no output"


def _json_of(text):
    i = (text or "").find("{")
    try:
        return json.loads(text[i:]) if i >= 0 else None
    except ValueError:
        return None


def sched_symbols():
    """SPY QQQ IWM + holdings tickers (keys of holdings.json with a number as value; cost/cash/entry_date ignored) + watchlist."""
    from mt import paths
    syms = list(SCHED_BASE)
    try:
        h = json.loads(paths.read_text(paths.config_dir() / "holdings.json"))
        for k, v in (h.items() if isinstance(h, dict) else []):
            if k not in ("cost", "cash", "tbill", "note", "entry_date") and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                syms.append(str(k))
    except (OSError, ValueError):
        pass
    try:
        w = json.loads(paths.read_text(paths.config_dir() / "watchlist.json"))
        syms += [str(x) for x in w if isinstance(x, str)] if isinstance(w, list) else []
    except (OSError, ValueError):
        pass
    out = []
    for s in syms:
        s = s.strip().upper()
        if s and s not in out:
            out.append(s)
    return out


def _step(args, timeout, sleep):
    """Run one mt call; retry (SCHED_RETRY_DELAYS) only when the failure looks like the network. -> dict(ok, out, error, network)."""
    for i in range(len(SCHED_RETRY_DELAYS) + 1):
        rc, out, err = mt_capture(args, timeout)
        if rc == 0:
            return {"ok": True, "out": out, "error": None, "network": False}
        msg = _last_line(err, out)
        net = is_network_error(err + " " + out)
        if not net or i == len(SCHED_RETRY_DELAYS):
            return {"ok": False, "out": out, "error": msg, "network": net}
        sleep(SCHED_RETRY_DELAYS[i])


def _ledger_lines(name):
    from mt import paths
    try:
        return sum(1 for ln in paths.read_text(paths.data_dir() / name).splitlines() if ln.strip())
    except OSError:
        return 0


def schedule_run(sleep=time.sleep, now=None):
    """The whole job. Never raises; -> summary dict (also appended as one line to schedule.log)."""
    syms = sched_symbols()
    res = {"status": "ok", "symbols": len(syms), "forecast_new": 0, "forecast_have": 0, "screen": "skipped", "errors": [], "as_of": None}
    offline = False
    for s in syms:                       # one symbol per call: a bad ticker cannot sink the others
        r = _step(["forecast", "log", s, "--json"], SCHED_TIMEOUT["forecast"], sleep)
        if r["ok"]:
            j = _json_of(r["out"]) or {}
            for e in j.get("entries", []):
                res["forecast_new" if e.get("new") else "forecast_have"] += 1
                res["as_of"] = max(res["as_of"] or "", e.get("as_of") or "") or None
        else:
            res["errors"].append(f"forecast log {s}: {r['error']}")
            if r["network"]:
                offline = True
                break
    if not offline:
        r = _step(["screen", "log", "--json"], SCHED_TIMEOUT["screen"], sleep)
        if r["ok"]:
            led = (_json_of(r["out"]) or {}).get("ledger") or {}
            res["screen"] = "new" if led.get("logged") else "have"
        else:
            res["screen"] = "failed"
            res["errors"].append(f"screen log: {r['error']}")
            offline = r["network"]
    res["next"] = "skipped"
    if not offline:
        r = _step(["next", "log", "--json"], SCHED_TIMEOUT["next"], sleep)
        if r["ok"]:
            led = (_json_of(r["out"]) or {}).get("ledger") or {}
            res["next"] = "new" if led.get("logged") else "have"
        else:
            res["next"] = "failed"
            res["errors"].append(f"next log: {r['error']}")
            offline = r["network"]
    for key, args in (("forecast", ["forecast", "score", "--json"]), ("screen", ["screen", "score", "--json"]), ("next", ["next", "score", "--json"])):
        res[key + "_matured"] = res[key + "_pending"] = None
        if offline:
            continue
        r = _step(args, SCHED_TIMEOUT["screen" if key == "screen" else key if key == "next" else "forecast"], sleep)
        j = _json_of(r["out"]) if r["ok"] else None
        if j is not None:
            res[key + "_matured"], res[key + "_pending"] = j.get("n_matured"), j.get("n_pending")
        else:
            res["errors"].append(f"{key} score: {r['error'] or 'unreadable output'}")
            offline = offline or r["network"]
    res["forecast_entries"] = _ledger_lines("forecast_ledger.jsonl")
    res["screen_entries"] = _ledger_lines("screen_ledger.jsonl")
    res["next_entries"] = _ledger_lines("next_ledger.jsonl")
    res["status"] = "offline" if offline else ("partial" if res["errors"] else "ok")
    stamp = (now or dt.datetime.now().astimezone()).isoformat(timespec="seconds")
    q = lambda v: "?" if v is None else v  # noqa: E731
    res["line"] = (f"{stamp} status={res['status']} as_of={res['as_of'] or '?'} forecast_logged={res['forecast_new']}new/{res['forecast_have']}have "
                   f"screen_log={res['screen']} forecast_matured={q(res['forecast_matured'])} forecast_pending={q(res['forecast_pending'])} "
                   f"screen_matured={q(res['screen_matured'])} screen_pending={q(res['screen_pending'])} "
                   f"next_log={res['next']} next_matured={q(res['next_matured'])} next_pending={q(res['next_pending'])} "
                   f"entries={res['forecast_entries']}f/{res['screen_entries']}s/{res['next_entries']}n errors={len(res['errors'])}")
    try:
        from mt import paths
        paths.append_text(sched_log_path(), res["line"] + "\n")
    except Exception:
        pass
    return res


def last_run_line():
    """-> (timestamp datetime aware | None, line | None) of the last schedule.log entry."""
    try:
        from mt import paths
        lines = [x for x in paths.read_text(sched_log_path()).splitlines() if x.strip()]
    except (OSError, ImportError):
        return None, None
    if not lines:
        return None, None
    try:
        return dt.datetime.fromisoformat(lines[-1].split(" ", 1)[0]), lines[-1]
    except ValueError:
        return None, lines[-1]


def age_text(then, now=None):
    now = now or dt.datetime.now().astimezone()
    try:
        secs = (now - then).total_seconds()
    except TypeError:
        return "?"
    if secs < 90 * 60:
        return f"{max(int(secs // 60), 0)} min ago"
    if secs < 48 * 3600:
        return f"{int(secs // 3600)} h ago"
    return f"{int(secs // 86400)} days ago"


# ---- install / remove / status
def _run_quiet(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def _uid():
    return getattr(os, "getuid", lambda: 0)()


def _launchctl_unload():
    domain = f"gui/{_uid()}"
    rc, _ = _run_quiet(["launchctl", "bootout", f"{domain}/{SCHED_LABEL}"])
    if rc != 0:
        rc, _ = _run_quiet(["launchctl", "unload", str(plist_path())])
    return rc == 0


def _launchctl_load():
    rc, msg = _run_quiet(["launchctl", "bootstrap", f"gui/{_uid()}", str(plist_path())])
    if rc != 0:
        rc, msg2 = _run_quiet(["launchctl", "load", "-w", str(plist_path())])
        msg = msg2 if rc != 0 else msg
    return rc == 0, msg.strip()


def schedule_installed():
    """-> (True/False/None, where). None = cannot tell (Linux cron is never edited by mosaic)."""
    if is_mac():
        return plist_path().is_file(), str(plist_path())
    if is_windows():
        rc, _ = _run_quiet(["schtasks", "/Query", "/TN", SCHED_TASK])
        return rc == 0, f"Task Scheduler task {SCHED_TASK}"
    rc, out = _run_quiet(["crontab", "-l"])
    if rc == 0:
        return ("mt.launcher schedule run" in out), "your crontab"
    return None, "crontab"


def schedule_on():
    if not (is_mac() or is_windows() or sys.platform.startswith("linux")):
        say(f"mosaic schedule is not supported on {sys.platform}; run  mosaic schedule run  from your own scheduler.")
        return 1
    sched, argv = local_schedule(), sched_command()
    days = "-".join([ISO_DAYS[sched["days"][0] - 1], ISO_DAYS[sched["days"][-1] - 1]]).title()
    when = f"{sched['hour']:02d}:{sched['minute']:02d} {sched['tz']}"
    try:
        from mt import paths
        paths.data_dir().mkdir(parents=True, exist_ok=True)
        out, err = sched_out_paths()
    except Exception as e:
        say(f"Cannot create the mosaic data folder: {e}")
        return 1
    if is_mac():
        pl = plist_path()
        pl.parent.mkdir(parents=True, exist_ok=True)
        _launchctl_unload()                 # re-running `on` replaces a loaded agent
        pl.write_bytes(build_plist(sched, argv, out, err, _passthrough_env()))
        ok, msg = _launchctl_load()
        if not ok:
            say(paint(f"Wrote {pl} but launchctl could not load it ({msg or 'unknown error'}). Log out and in again, or run:", "33"))
            say(f"  launchctl bootstrap gui/{_uid()} {shlex.quote(str(pl))}")
            return 1
        say(f"Schedule ON: {sched['et_label']} = {when}, {days}. Agent: {pl}")
    elif is_windows():
        cmd = schtasks_create(sched, argv)
        rc, msg = _run_quiet(cmd)
        if rc != 0:
            say(paint(f"schtasks failed: {msg.strip()[:200]}", "31"))
            say("Run this yourself in a normal (non-admin) Command Prompt:\n  " + subprocess.list2cmdline(cmd))
            return 1
        say(f"Schedule ON: {sched['et_label']} = {when}, {days}. Task: {SCHED_TASK} (runs while you are logged on).")
    else:
        say("Linux: mosaic does not edit your crontab. Add this line with  crontab -e :")
        say("  " + cron_lines(sched, argv, sched_log_path().with_name("schedule.out.log")))
        say(f"({sched['et_label']} = {when}, {days})")
    say(f"Job: log forecasts (SPY QQQ IWM + your holdings + watchlist), the screen and `mt next`, then score matured entries. Summary: {sched_log_path()}")
    say("Limitation: " + SCHED_LIMIT)
    say("Run it once now to check:  mosaic schedule run     Turn off:  mosaic schedule off")
    return 0


def schedule_off():
    if is_mac():
        pl = plist_path()
        was = pl.is_file()
        _launchctl_unload()
        try:
            pl.unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            say(f"Could not remove {pl}: {e}")
            return 1
        say("Schedule OFF: agent unloaded and removed." if was else "Schedule was not installed.")
    elif is_windows():
        rc, msg = _run_quiet(["schtasks", "/Delete", "/TN", SCHED_TASK, "/F"])
        say("Schedule OFF: task removed." if rc == 0 else f"No task removed ({msg.strip()[:120]}).")
    else:
        say("Remove the mosaic line from your crontab yourself:  crontab -e   (the line contains 'mt.launcher schedule run').")
    say("Your ledgers and logs are kept.")
    return 0


def schedule_status():
    inst, where = schedule_installed()
    say(f"Schedule:   {'INSTALLED' if inst else 'not installed' if inst is False else 'unknown (cron is not read here)'}  ({where})")
    if inst:
        sched = read_plist_schedule() if is_mac() else local_schedule()
        n = next_run(sched) if sched else None
        say(f"Next run:   {n:%a %Y-%m-%d %H:%M} local" if n else "Next run:   unknown")
    else:
        say("Enable:     mosaic schedule on")
    then, line = last_run_line()
    say(f"Last run:   {line}" if line else "Last run:   never (try  mosaic schedule run )")
    if then:
        say(f"            {age_text(then)}")
    say(f"Ledgers:    {_ledger_lines('forecast_ledger.jsonl')} forecast entries, {_ledger_lines('screen_ledger.jsonl')} screen entries, {_ledger_lines('next_ledger.jsonl')} next entries "
        "(matured/pending counts are in the last-run line)")
    say(f"Log file:   {sched_log_path()}")
    return 0


def cmd_schedule(args):
    sub = args[0] if args else "status"
    if sub == "on":
        return schedule_on()
    if sub == "off":
        return schedule_off()
    if sub == "status":
        return schedule_status()
    if sub == "run":
        try:
            res = schedule_run()
            say(res["line"])
            if res["status"] == "offline":
                say("No network (or the data sources are failing): nothing was lost; the next scheduled run logs the latest close.")
            for e in res["errors"][:5]:
                say("  - " + e)
        except Exception as e:                         # a scheduler must never see a crash
            say(f"mosaic schedule run: unexpected {type(e).__name__}: {e}; will try again at the next scheduled time.")
        return 0
    say("usage: mosaic schedule on | off | status | run")
    return 2


def chk_schedule():
    """Info line: is the daily ledger job installed, and how old is its last run (OK either way; WARN only if it looks stuck)."""
    try:
        inst, where = schedule_installed()
        then, line = last_run_line()
        age = f", last run {age_text(then)}" if then else ", never run"
        if inst:
            stale = then is not None and (dt.datetime.now().astimezone() - then) > dt.timedelta(days=5)
            if stale:
                return Check(WARN, "Daily ledger job", f"installed{age}", "run  mosaic schedule run  and read the summary; re-enable with  mosaic schedule on")
            return Check(OK, "Daily ledger job", f"installed{age}")
        return Check(OK, "Daily ledger job", f"{'not installed' if inst is False else 'cron not checked'}{age} (optional: mosaic schedule on)")
    except Exception as e:
        return Check(OK, "Daily ledger job", f"could not check ({type(e).__name__})")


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
               chk_claude, chk_pdf, chk_dirs, chk_contact, chk_schedule):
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
    table = {"ui": cmd_ui, "demo": cmd_demo, "app": cmd_app, "claude": cmd_claude, "doctor": cmd_doctor, "update": cmd_update,
             "version": cmd_version, "--version": cmd_version, "-V": cmd_version, "config": cmd_config, "schedule": cmd_schedule}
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
