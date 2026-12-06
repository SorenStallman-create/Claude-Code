#!/usr/bin/env bash
# Mosaic Terminal installer for macOS and Linux. One step, no git, no Homebrew, no sudo, no Python needed.
#
#   bash install.sh            install or upgrade (safe to run again)
#   bash install.sh --yes      no questions (CI, scripts)
#   bash install.sh --uv       always use uv's own Python instead of a system Python
#   bash install.sh --no-path  do not touch ~/.zshrc / ~/.bashrc etc.
#
# What it does: finds Python 3.10+ (or installs `uv`, which downloads its own Python into your home folder),
# builds <this folder>/.venv, installs mosaic-terminal into it, then puts a `mosaic` command in ~/.local/bin.
set -euo pipefail

YES=0
NO_PATH=0
FORCE_UV="${MOSAIC_FORCE_UV:-0}"
for arg in "$@"; do
  case "$arg" in
    --yes|-y) YES=1 ;;
    --no-path) NO_PATH=1 ;;
    --uv) FORCE_UV=1 ;;
    -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG="$ROOT/mosaic-terminal"
VENV="$ROOT/.venv"
VPY="$VENV/bin/python"
BINDIR="$HOME/.local/bin"
MARK="# >>> mosaic-terminal >>>"
MARK_END="# <<< mosaic-terminal <<<"
OS="$(uname -s)"
export PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONUTF8=1

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  B=$'\033[1m'; G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; Z=$'\033[0m'
else
  B=""; G=""; Y=""; R=""; Z=""
fi
TOTAL=6
step() { printf '\n%s[%s/%s] %s%s\n' "$B" "$1" "$TOTAL" "$2" "$Z"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '    %sNote:%s %s\n' "$Y" "$Z" "$*"; }
die() {
  printf '\n%sERROR:%s %s\n' "$R" "$Z" "$1" >&2
  shift
  for l in "$@"; do printf '  %s\n' "$l" >&2; done
  exit 1
}

# ---------------------------------------------------------------- 1. sanity
step 1 "Checking the folder"
[ -f "$PKG/pyproject.toml" ] || die "This is not the full project folder (mosaic-terminal/pyproject.toml is missing)." \
  "If you downloaded a ZIP, extract it first, then run the installer from inside the extracted folder." \
  "On GitHub: Code > Download ZIP. Double-click the ZIP in Finder to extract it."
info "Folder: $ROOT"
# Files from a downloaded ZIP lose the executable bit and carry macOS's quarantine flag.
for f in install.sh uninstall.sh Install-Mac.command Uninstall-Mac.command Mosaic.command 'Mosaic App.command'; do
  [ -f "$ROOT/$f" ] && chmod +x "$ROOT/$f" 2>/dev/null || true
done
if [ "$OS" = "Darwin" ] && command -v xattr >/dev/null 2>&1; then
  xattr -dr com.apple.quarantine "$ROOT" 2>/dev/null || true
fi
if [ "$YES" -eq 0 ] && [ -t 0 ]; then
  printf '    This installs Mosaic Terminal into %s/.venv and adds a "mosaic" command.\n' "$ROOT"
  printf '    It needs no admin rights and changes nothing outside your home folder.\n'
  printf '    Press Enter to continue (Ctrl-C to cancel): '
  read -r _
fi

# ---------------------------------------------------------------- helpers: python / uv
py_ok() { "$1" -c 'import sys, venv, ensurepip; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; }

find_python() {
  local c p
  for c in python3.13 python3.12 python3.11 python3.10 python3 python; do
    p="$(command -v "$c" 2>/dev/null || true)"
    [ -n "$p" ] || continue
    # /usr/bin/python3 on a Mac is Apple's stub (opens an "install developer tools" popup) and is 3.9 anyway.
    if [ "$OS" = "Darwin" ] && [ "$p" = "/usr/bin/python3" ]; then continue; fi
    if py_ok "$p"; then printf '%s\n' "$p"; return 0; fi
  done
  return 1
}

find_uv() {
  local c
  for c in "$(command -v uv 2>/dev/null || true)" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
    if [ -n "$c" ] && [ -x "$c" ]; then printf '%s\n' "$c"; return 0; fi
  done
  return 1
}

ensure_uv() {
  UV="$(find_uv || true)"
  if [ -n "$UV" ]; then return 0; fi
  info "Installing uv (a small Python manager from Astral) into ~/.local/bin ..."
  local tmp
  tmp="$(mktemp "${TMPDIR:-/tmp}/uv-install.XXXXXX")"
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh -o "$tmp" || true
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$tmp" https://astral.sh/uv/install.sh || true
  fi
  if [ -s "$tmp" ]; then
    UV_NO_MODIFY_PATH=1 sh "$tmp" || true
  fi
  rm -f "$tmp"
  UV="$(find_uv || true)"
  [ -n "$UV" ] || die "Could not install uv (needs internet access to astral.sh; see the messages above)." \
    "Check your internet connection / VPN / proxy and run the installer again." \
    "Or install Python 3.10+ from https://www.python.org/downloads/ and run the installer again."
}

venv_works() { [ -x "$VPY" ] && "$VPY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; }

# Noisy tool output goes to a log file; the last lines are shown only if something fails.
LOG="$(mktemp "${TMPDIR:-/tmp}/mosaic-install.XXXXXX")"
run_logged() {
  if "$@" >>"$LOG" 2>&1; then return 0; fi
  printf '    --- last lines of %s ---\n' "$LOG" >&2
  tail -n 15 "$LOG" >&2
  return 1
}
make_venv_python() { run_logged "$1" -m venv "$VENV"; }
make_venv_uv() { ensure_uv; run_logged "$UV" venv --python 3.12 "$VENV"; }

install_pkg() {
  if "$VPY" -m pip --version >/dev/null 2>&1; then
    "$VPY" -m pip install --upgrade pip >>"$LOG" 2>&1 || true
    run_logged "$VPY" -m pip install --upgrade -e "$PKG"
  else
    ensure_uv
    run_logged "$UV" pip install --python "$VPY" --upgrade -e "$PKG"
  fi
}

# ---------------------------------------------------------------- 2. python
step 2 "Looking for Python 3.10 or newer"
MODE=python
PY=""
if [ "$FORCE_UV" = "1" ]; then
  MODE=uv; info "Using uv's own Python (--uv)."
elif PY="$(find_python)"; then
  info "Found $("$PY" --version 2>&1) at $PY"
else
  MODE=uv
  info "No suitable Python on this computer (a Mac's built-in Python is too old). That is fine:"
  info "uv will download its own private copy into your home folder. No admin rights needed."
fi

# ---------------------------------------------------------------- 3. venv
step 3 "Creating the private environment (.venv)"
if venv_works; then
  info "Reusing the existing .venv ($("$VPY" --version 2>&1))"
else
  rm -rf "$VENV"
  if [ "$MODE" = "python" ]; then
    if ! make_venv_python "$PY"; then
      warn "That Python could not make a virtual environment; switching to uv."
      rm -rf "$VENV"; MODE=uv
    fi
  fi
  if [ "$MODE" = "uv" ]; then make_venv_uv; fi
  info "Created $VENV ($("$VPY" --version 2>&1))"
fi

# ---------------------------------------------------------------- 4. install
step 4 "Installing Mosaic Terminal (a minute or two the first time)"
info "Downloading and installing packages ..."
if ! install_pkg; then
  if [ "$MODE" = "python" ]; then
    warn "pip failed; retrying with uv."
    rm -rf "$VENV"; MODE=uv; make_venv_uv; install_pkg || die "Installation failed." \
      "Check your internet connection / VPN / proxy and run the installer again (it is safe to re-run)."
  else
    die "Installation failed." "Check your internet connection / VPN / proxy and run the installer again (it is safe to re-run)."
  fi
fi
"$VPY" -c 'import mt, textual, rich, requests, numpy, pypdf' || die "Installed, but the program cannot start." "Run the installer again; if it repeats, send the text above to whoever helps you."
# Every mt command module must have loaded (a missing dependency would otherwise only show up as "invalid choice").
MT_STATUS="$("$VENV/bin/mt" --version 2>&1 || true)"
if printf '%s\n' "$MT_STATUS" | grep -q '^modules skipped: ' && ! printf '%s\n' "$MT_STATUS" | grep -q '^modules skipped: none'; then
  printf '%s\n' "$MT_STATUS" | sed 's/^/    /' >&2
  die "Installed, but some mt modules failed to load (see above)." \
    "If the message says a module is missing, your download is older than the branch: download the ZIP again and re-run the installer." \
    "Otherwise run the installer again; if it repeats, send the text above to whoever helps you."
fi
info "Installed mosaic-terminal $("$VENV/bin/mosaic" version 2>/dev/null | head -n1 | sed 's/^mosaic-terminal //')"

# ---------------------------------------------------------------- 5. launcher on PATH
step 5 "Adding the 'mosaic' command"
mkdir -p "$BINDIR"
LAUNCH="$BINDIR/mosaic"
LMARK="# Mosaic Terminal launcher (written by install.sh)"
if [ -e "$LAUNCH" ] && ! grep -qF "$LMARK" "$LAUNCH" 2>/dev/null; then
  warn "$LAUNCH already exists and is not ours; leaving it. Use $VENV/bin/mosaic instead."
else
  q="${VENV//\'/\'\\\'\'}"
  printf '#!/bin/sh\n%s\nexec '"'"'%s/bin/mosaic'"'"' "$@"\n' "$LMARK" "$q" > "$LAUNCH"
  chmod +x "$LAUNCH"
  info "Wrote $LAUNCH"
fi

PATH_NOW=1
case ":$PATH:" in *":$BINDIR:"*) ;; *) PATH_NOW=0 ;; esac
if [ "$PATH_NOW" -eq 0 ] && [ "$NO_PATH" -eq 0 ]; then
  rcs=()
  case "${SHELL:-}" in
    *zsh*) rcs=(.zprofile .zshrc) ;;
    *bash*) if [ "$OS" = "Darwin" ]; then rcs=(.bash_profile .bashrc); else rcs=(.bashrc); fi ;;
    *) if [ "$OS" = "Darwin" ]; then rcs=(.zprofile .zshrc); else rcs=(.profile); fi ;;
  esac
  for rc in "${rcs[@]}"; do
    f="$HOME/$rc"
    if [ -f "$f" ] && grep -qF "$MARK" "$f"; then continue; fi
    if [ -s "$f" ] && [ -n "$(tail -c1 "$f")" ]; then printf '\n' >> "$f"; fi
    {
      printf '%s\n' "$MARK"
      printf '%s\n' "# Added by Mosaic Terminal (install.sh); uninstall.sh removes it."
      # shellcheck disable=SC2016
      printf '%s\n' 'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac'
      printf '%s\n' "$MARK_END"
    } >> "$f"
    info "Added ~/.local/bin to your PATH in ~/$rc"
  done
elif [ "$PATH_NOW" -eq 1 ]; then
  info "\$HOME/.local/bin is already on your PATH."
fi

# The app. Mac: ~/Applications/Mosaic.app (a real bundle: Dock icon, name "Mosaic") + a Desktop link to it.
# Linux: a .desktop entry. The app opens its own native window; no browser is involved.
if [ "$OS" = "Darwin" ]; then
  APPDIR="$HOME/Applications/Mosaic.app"
  ICNS=""
  for c in "$ROOT/mosaic-terminal/mt/app/static/icon/icon.icns" "$VENV"/lib/python*/site-packages/mt/app/static/icon/icon.icns; do [ -f "$c" ] && { ICNS="$c"; break; }; done
  if mkdir -p "$APPDIR/Contents/MacOS" "$APPDIR/Contents/Resources" 2>/dev/null; then
    [ -n "$ICNS" ] && cp "$ICNS" "$APPDIR/Contents/Resources/Mosaic.icns"
    cat > "$APPDIR/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Mosaic</string>
<key>CFBundleDisplayName</key><string>Mosaic</string>
<key>CFBundleIdentifier</key><string>app.mosaic.terminal</string>
<key>CFBundleExecutable</key><string>Mosaic</string>
<key>CFBundleIconFile</key><string>Mosaic</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSMinimumSystemVersion</key><string>11.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSRequiresAquaSystemAppearance</key><false/>
</dict></plist>
PLIST
    printf '#!/bin/bash\n# Mosaic.app launcher (written by install.sh)\nexec "%s/bin/python" -m mt app "$@"\n' "$VENV" > "$APPDIR/Contents/MacOS/Mosaic"
    chmod +x "$APPDIR/Contents/MacOS/Mosaic"
    xattr -dr com.apple.quarantine "$APPDIR" 2>/dev/null || true
    touch "$APPDIR"
    info "Installed $APPDIR"
    DESK="$HOME/Desktop"
    if [ -d "$DESK" ]; then
      rm -f "$DESK/Mosaic App.command"   # replaced by the app
      if ln -sfn "$APPDIR" "$DESK/Mosaic" 2>/dev/null; then info "Put 'Mosaic' on your Desktop"; else warn "Could not write to the Desktop."; fi
    fi
  else
    warn "Could not create $APPDIR; use  mosaic app  instead."
  fi
else
  DESK="$HOME/Desktop"
  if [ -d "$DESK" ]; then
    printf '[Desktop Entry]\nType=Application\nName=Mosaic\nExec=%s/bin/python -m mt app\nTerminal=false\n' "$VENV" > "$DESK/Mosaic App.desktop" \
      && chmod +x "$DESK/Mosaic App.desktop" && info "Put 'Mosaic' on your Desktop"
  fi
fi

# ---------------------------------------------------------------- 6. finish
step 6 "Checking the result"
"$VENV/bin/mosaic" version | sed 's/^/    /'
printf '\n%sDone.%s Type  %smosaic%s  (or double-click Mosaic).\n' "$G$B" "$Z" "$B" "$Z"
if [ "$PATH_NOW" -eq 0 ]; then
  # shellcheck disable=SC2016
  printf '    Open a NEW Terminal window first so the command is found (or run: export PATH="$HOME/.local/bin:$PATH").\n'
fi
printf '    Desktop app: open "Mosaic" from ~/Applications or your Desktop, or type  mosaic app\n'
printf '    Other commands: mosaic doctor | mosaic demo | mosaic claude | mosaic update | mosaic schedule\n'
printf '    Optional (off by default): log the forward forecast ledgers every weekday after the US close:  mosaic schedule on\n'
printf '    Connect Claude Code to Mosaic (data, backtests, journal):  claude mcp add mosaic -- "%s/bin/mt" mcp\n' "$VENV"
