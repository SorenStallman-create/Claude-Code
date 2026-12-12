"""In-app update: runs the repo's own updater (update.sh / update.ps1) in the background and keeps its log.
The updater downloads the main branch, copies it over the install folder (keeping holdings.json, .venv and
data), and reinstalls dependencies only when they changed. The running app keeps its loaded code: quit and reopen."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from mt import paths

_lock = threading.Lock()
_state = {"running": False, "started_utc": None, "finished_utc": None, "rc": None}


def repo_root():
    return Path(__file__).resolve().parents[3]


def script():
    r = repo_root()
    if os.name == "nt":
        s = r / "update.ps1"
        return (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(s)], s)
    s = r / "update.sh"
    return (["bash", str(s)], s)


def log_path():
    return paths.data_dir() / "update.log"


def status():
    cmd, s = script()
    try:
        tail = log_path().read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
    except OSError:
        tail = []
    with _lock:
        st = dict(_state)
    # a finished update replaced files on disk but this process keeps the code it loaded: always restart after success
    return {**st, "restart_required": st["rc"] == 0, "available": s.is_file(), "script": str(s), "log": tail, "log_path": str(log_path()),
            "how": "Quit Mosaic and open it again after the update finishes; your holdings and ledgers are kept."}


def start(runner=subprocess.run):
    cmd, s = script()
    if not s.is_file():
        raise FileNotFoundError(f"updater not found at {s}: this install was not made by the installer; run the install line again")
    with _lock:
        if _state["running"]:
            return status()
        _state.update(running=True, started_utc=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), finished_utc=None, rc=None)
    lp = log_path()
    lp.parent.mkdir(parents=True, exist_ok=True)

    def go():
        rc = -1
        try:
            with open(lp, "w", encoding="utf-8") as f:
                f.write(f"Mosaic update started {_state['started_utc']}\n")
                f.flush()
                rc = runner(cmd, cwd=str(repo_root()), stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            env={**os.environ, "MOSAIC_NONINTERACTIVE": "1"}).returncode
        except Exception as e:  # noqa: BLE001
            with open(lp, "a", encoding="utf-8") as f:
                f.write(f"ERROR: {e}\n")
        with _lock:
            _state.update(running=False, finished_utc=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), rc=rc)
    threading.Thread(target=go, daemon=True, name="mosaic-update").start()
    return status()


def run_foreground():
    """`mosaic update`: same updater, output to this terminal. -> exit code."""
    cmd, s = script()
    if not s.is_file():
        print(f"updater not found at {s}", file=sys.stderr)
        return 1
    return subprocess.call(cmd, cwd=str(repo_root()))
