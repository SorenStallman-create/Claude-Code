"""Smoke an actual signed-for-loading bundle on a macOS runner or a local Mac."""
from pathlib import Path
import platform
import json
import subprocess
import sys
import time
from tempfile import TemporaryDirectory


def main():
    if sys.platform != "darwin" or len(sys.argv) != 2:
        raise SystemExit("Usage on macOS: python3 native_smoke.py '/path/to/Amon Sûl.app'")
    app = Path(sys.argv[1])
    executable = app / "Contents" / "MacOS" / "AmonSul"
    if not executable.is_file():
        raise SystemExit("No native app executable is present.")
    print(f"macOS {platform.mac_ver()[0]} / {platform.machine()}", flush=True)
    with TemporaryDirectory(prefix="amon-sul-native-smoke-") as tmp:
        evidence = Path(tmp) / "native-evidence.txt"
        timed_out = False
        began = time.time()
        try:
            result = subprocess.run(
                ["/usr/bin/open", "-n", "-W", "--stdout", str(Path(tmp) / "native-output.txt"),
                 "--stderr", str(Path(tmp) / "native-error.txt"), str(app),
                 "--args", "--native-smoke", "--smoke-result", str(evidence)],
                capture_output=True, text=True, timeout=48, check=False,
            )
        except subprocess.TimeoutExpired:
            timed_out = True
        lines = evidence.read_text(encoding="utf-8").splitlines() if evidence.exists() else []
        for line in lines:
            print(line)
        if not timed_out:
            print(result.stdout, end="")
            print(result.stderr, end="", file=sys.stderr)
        if timed_out or not lines or "AMON_SUL_NATIVE_SMOKE_OK" not in lines:
            for name in ("native-output.txt", "native-error.txt"):
                captured = Path(tmp) / name
                if captured.exists():
                    log = captured.read_text(encoding="utf-8", errors="replace")
                    print(log if len(log) <= 9600 else log[:4800] + "\n[…]" + log[-4800:])
            # Collect only the named CI preview's fresh crash reason and frames.
            # This is not a broad crash report or a read of unrelated app logs.
            reports = Path.home() / "Library" / "Logs" / "DiagnosticReports"
            for _ in range(3):
                candidates = sorted((p for p in reports.glob("AmonSul*.ips")
                                     if p.stat().st_mtime >= began - 1),
                                    key=lambda p: p.stat().st_mtime, reverse=True)
                if candidates:
                    _, _, body = candidates[0].read_text(encoding="utf-8", errors="replace").partition("\n")
                    try:
                        report = json.loads(body)
                        print({key: report.get(key) for key in ("exception", "termination", "asi")})
                        thread = report.get("threads", [])[report.get("faultingThread", 0)]
                        print("Faulting symbols:", [frame.get("symbol") for frame in thread.get("frames", [])[:18]])
                    except (ValueError, KeyError, IndexError):
                        pass
                    break
                time.sleep(.4)
            raise SystemExit("Finder-style launch did not verify the expected bundle and rendered WKWebView.")



if __name__ == "__main__":
    main()
