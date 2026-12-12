"""Where mt keeps things, per OS, plus the small file helpers that must behave the same on Windows.

  config  watchlist.json, holdings.json, config.json          env MT_CONFIG
            Windows %APPDATA%\\mosaic-terminal       macOS/Linux ~/.config/mosaic-terminal
  data    trials.jsonl, forecast_ledger.jsonl, ...  env MT_DATA
            Windows %LOCALAPPDATA%\\mosaic-terminal  macOS/Linux ~/.local/share/mosaic-terminal
  cache   HTTP + computed caches                     env MT_CACHE
            Windows %LOCALAPPDATA%\\mosaic-terminal\\cache   macOS/Linux ~/.cache/mosaic-terminal
  mosaic home (Mosaic project folder)  env MOSAIC_HOME, then `mosaic_home` in config.json, then
            macOS/Linux /mnt/project-files, Windows <data>\\mosaic-home (normally absent: the arms/S1 doc panels
            then say "not found" instead of failing).

`config.json` (user config dir, never the repo): {"contact": "you@example.com", "mosaic_home": "D:\\\\Mosaic"}.
Everything is computed on call (not import) so env changes and tests apply; `compute_dirs` is pure for tests.
This module is the one place allowed to spell POSIX locations and to branch on the OS for paths."""
import contextlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath, PureWindowsPath

APP = "mosaic-terminal"
POSIX_MOSAIC_HOME = "/mnt/project-files"


def is_windows():
    return os.name == "nt" or sys.platform == "win32"


def compute_dirs(nt, env, home):
    """Pure: -> dict(config, data, cache, mosaic_home) of Pure paths for the given OS flag, env mapping and home string."""
    P = PureWindowsPath if nt else PurePosixPath
    h = P(home)

    def pick(name, default):
        v = env.get(name)
        return P(v) if v else default
    if nt:
        roam = P(env.get("APPDATA") or (h / "AppData" / "Roaming")) / APP
        local = P(env.get("LOCALAPPDATA") or (h / "AppData" / "Local")) / APP
        cfg, data, cache = pick("MT_CONFIG", roam), pick("MT_DATA", local), pick("MT_CACHE", local / "cache")
        mhome = P(env["MOSAIC_HOME"]) if env.get("MOSAIC_HOME") else local / "mosaic-home"
    else:
        cfg = pick("MT_CONFIG", h / ".config" / APP)
        data = pick("MT_DATA", h / ".local" / "share" / APP)
        cache = pick("MT_CACHE", h / ".cache" / APP)
        mhome = P(env["MOSAIC_HOME"]) if env.get("MOSAIC_HOME") else P(POSIX_MOSAIC_HOME)
    return {"config": cfg, "data": data, "cache": cache, "mosaic_home": mhome}


def _dirs():
    return compute_dirs(is_windows(), os.environ, str(Path.home()))


def config_dir():
    return Path(str(_dirs()["config"]))


def data_dir():
    return Path(str(_dirs()["data"]))


def cache_dir():
    return Path(str(_dirs()["cache"]))


LEDGER_FILES = ("forecast_ledger.jsonl", "screen_ledger.jsonl", "next_ledger.jsonl", "trials.jsonl")


def legacy_data_dirs():
    """Older / alternative locations a ledger may live in (macOS Application Support, a bare dotfolder, XDG override)."""
    h = Path.home()
    c = [h / "Library" / "Application Support" / APP, h / f".{APP}", h / ".local" / "share" / APP]
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        c.append(Path(xdg) / APP)
    cur = data_dir()
    out = []
    for d in c:
        if d != cur and d not in out:
            out.append(d)
    return out


def ensure_data_dir():
    """Create the data folder (0700 where supported) and, once, copy ledgers found only in a legacy location. Never
    overwrites or deletes anything; a copy is made only when the current folder lacks that file. -> list of copied files."""
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(d, 0o700)
    if os.environ.get("MT_DATA"):          # explicit location: never reach into the user's real folders
        return []
    copied = []
    for old in legacy_data_dirs():
        for name in LEDGER_FILES:
            src, dst = old / name, d / name
            if src.is_file() and not dst.exists():
                try:
                    atomic_write_text(dst, read_text(src))
                    copied.append(str(src))
                except OSError:
                    pass
    return copied


def config_file():
    return config_dir() / "config.json"


# ---------------------------------------------------------------- user config file
def read_config():
    """-> dict from config.json ({} when absent or unreadable; a broken file never stops a command)."""
    try:
        d = json.loads(read_text(config_file()))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_config(updates):
    """Merge `updates` (None value deletes the key) into config.json atomically; -> the new dict."""
    cur = read_config()
    for k, v in updates.items():
        if v is None:
            cur.pop(k, None)
        else:
            cur[k] = v
    atomic_write_text(config_file(), json.dumps(cur, indent=2, sort_keys=True) + "\n")
    return cur


def contact():
    """SEC User-Agent contact: env MT_CONTACT first, then config.json `contact`, else None."""
    v = (os.environ.get("MT_CONTACT") or "").strip() or str(read_config().get("contact") or "").strip()
    return v or None


def mosaic_home():
    """Mosaic project folder: env MOSAIC_HOME, then config.json `mosaic_home`, then the per-OS default."""
    if not os.environ.get("MOSAIC_HOME"):
        v = read_config().get("mosaic_home")
        if v:
            return Path(os.path.expanduser(str(v)))
    return Path(str(_dirs()["mosaic_home"]))


# ---------------------------------------------------------------- file helpers (Windows-safe)
def _retry(fn, tries=6, base=0.03):
    """Windows raises PermissionError (sharing violation) when another handle (antivirus, a second mt, a reader) has
    the file open at that instant; retry briefly. Other OSErrors propagate."""
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(base * (i + 1))


def read_text(path):
    """UTF-8 read tolerant of a BOM (PowerShell 5 writes one) and of a sharing violation."""
    return _retry(lambda: Path(path).read_text(encoding="utf-8-sig"))


def atomic_write_text(path, text):
    """Write temp file in the same folder, then os.replace (atomic on POSIX and Windows). LF newlines on every OS
    (newline='' disables translation, so cache/ledger files are byte-identical across platforms). If the replace
    keeps failing (target held open) fall back to an in-place write rather than lose data."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            with contextlib.suppress(OSError):
                os.fsync(fh.fileno())
        try:
            _retry(lambda: os.replace(tmp, p))
        except PermissionError:
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)


@contextlib.contextmanager
def file_lock(path):
    """Best-effort advisory lock on `<path>.lock` (msvcrt on Windows, fcntl elsewhere); no-op if neither exists."""
    lp = Path(str(path) + ".lock")
    lp.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lp, "a+b")
    locked = False
    try:
        try:
            if is_windows():
                import msvcrt
                fh.seek(0)
                for i in range(50):
                    try:
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError:
                        time.sleep(0.05)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                locked = True
        except (ImportError, OSError):
            pass
        yield
    finally:
        try:
            if locked:
                if is_windows():
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except (ImportError, OSError):
            pass
        fh.close()


def append_text(path, text):
    """Append UTF-8 text with LF newlines (JSONL ledgers), under a lock, creating the folder."""
    p = Path(path)
    if p.parent == data_dir():
        ensure_data_dir()
    p.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(p):
        _retry(lambda: _append(p, text))


def _append(p, text):
    with open(p, "a", encoding="utf-8", newline="") as fh:
        fh.write(text)
        fh.flush()
        with contextlib.suppress(OSError):
            os.fsync(fh.fileno())
