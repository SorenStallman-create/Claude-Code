"""Smoke an actual signed-for-loading bundle on a macOS runner or a local Mac."""
import os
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
    with TemporaryDirectory(prefix="amon-sul-native-smoke-") as home:
        env = dict(os.environ, HOME=home)
        try:
            result = subprocess.run([str(executable), "--native-smoke"], env=env, capture_output=True,
                                    text=True, timeout=35, check=False)
        except subprocess.TimeoutExpired as exc:
            raise SystemExit("WKWebView smoke timed out; native launch is unverified.") from exc
    print(f"macOS {platform.mac_ver()[0]} / {platform.machine()}")
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    if result.returncode or "AMON_SUL_NATIVE_SMOKE_OK" not in result.stdout.splitlines():
        raise SystemExit("WKWebView did not confirm the real About view; native launch is unverified.")


if __name__ == "__main__":
    main()
