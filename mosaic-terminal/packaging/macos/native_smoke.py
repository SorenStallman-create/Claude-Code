"""Smoke an actual signed-for-loading bundle on a macOS runner or a local Mac."""
from pathlib import Path
import platform
import subprocess
import sys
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
        try:
            result = subprocess.run(
                ["/usr/bin/open", "-n", "-W", str(app), "--args", "--native-smoke", "--smoke-result", str(evidence)],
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
            raise SystemExit("Finder-style launch did not verify the expected bundle and rendered WKWebView.")



if __name__ == "__main__":
    main()
