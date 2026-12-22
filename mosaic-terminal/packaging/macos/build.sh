#!/bin/bash
set -euo pipefail
export LANG=en_US.UTF-8
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PYTHON="${PYTHON:-python3}"
OUT="${AMON_OUT:-$ROOT/dist/amon-sul}"

if [[ "$(uname -s)" != Darwin ]]; then
  printf '%s\n' "Amon Sûl .app must be bundled on macOS. No app was built." >&2
  exit 2
fi
"$PYTHON" - <<'PY'
import platform, sys
if not ((3, 11) <= sys.version_info[:2] <= (3, 13)) or platform.machine() not in {"arm64", "x86_64"}:
    sys.exit("Use a macOS Python 3.11–3.13 interpreter for your target architecture.")
PY
ARCH="$("$PYTHON" -c 'import platform; print(platform.machine())')"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/amon-sul-build.XXXXXXXX")"
trap 'rm -rf -- "$WORK"' EXIT
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
APP="$OUT/Amon Sûl.app"
ZIP="$OUT/Amon-Sul-macOS-$ARCH.zip"
if [[ -e "$APP" || -e "$ZIP" ]]; then
  printf '%s\n' "Output already exists. Select a fresh AMON_OUT directory." >&2
  exit 3
fi

"$PYTHON" -m venv "$WORK/venv"
VENV="$WORK/venv/bin/python"
"$VENV" -m pip install --disable-pip-version-check --only-binary=:all: -r "$HERE/requirements-build.txt"
if [[ "${AMON_TEST:-0}" == 1 ]]; then
  "$VENV" -m pip install --disable-pip-version-check --only-binary=:all: pytest
  (cd "$ROOT" && "$VENV" -m pytest -q tests/test_amon_sul.py tests/test_amon.py)
fi
"$VENV" -m pip freeze > "$OUT/build-dependencies-$ARCH.txt"
"$VENV" -m PyInstaller --noconfirm --clean --workpath "$WORK/work" --distpath "$WORK/dist" "$HERE/amon-sul.spec"
ditto "$WORK/dist/Amon Sûl.app" "$APP"
plutil -lint "$APP/Contents/Info.plist"
test -x "$APP/Contents/MacOS/AmonSul"
codesign --verify --deep --strict "$APP"
file "$APP/Contents/MacOS/AmonSul"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
shasum -a 256 "$ZIP" > "$OUT/Amon-Sul-macOS-$ARCH.sha256"
printf '%s\n' "Built $ZIP (ad hoc signed, not notarized)."
