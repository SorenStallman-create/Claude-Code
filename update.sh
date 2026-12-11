#!/usr/bin/env bash
# Mosaic Terminal one-step updater for macOS/Linux. No git, no gh, no tokens, no Homebrew.
#
#   bash update.sh                 fetch the latest of the configured branch, copy it over this folder, reinstall if needed
#   bash update.sh --zip FILE      use a ZIP you already downloaded instead of fetching
#
# Branch: env MOSAIC_BRANCH, else the first line of ./update-branch (if present), else the default below.
# Repo:   env MOSAIC_REPO (owner/name). Other env: MOSAIC_ZIP_URL (override whole URL), MOSAIC_DOWNLOADS (fallback folder).
# Kept untouched: .venv, .git, holdings.json, update-branch, the top-level data/ folder, *.local (not mosaic-terminal/mt/app/data, which ships with the app). Your settings and ledgers
# live outside this folder (~/.config/mosaic-terminal, ~/.local/share/mosaic-terminal) and are never touched.
set -uo pipefail

DEFAULT_BRANCH="HEAD"   # HEAD = the repository's main (default) branch, where finished work is merged
DEFAULT_REPO="sorenstallman-create/claude-code"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ZIP_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --zip) ZIP_ARG="${2:-}"; shift 2 || true ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$1" >&2; shift; for l in "$@"; do printf '  %s\n' "$l" >&2; done; exit 1; }

main() {
  BRANCH="${MOSAIC_BRANCH:-}"
  if [ -z "$BRANCH" ] && [ -f "$ROOT/update-branch" ]; then BRANCH="$(head -n1 "$ROOT/update-branch" | tr -d '[:space:]')"; fi
  BRANCH="${BRANCH:-$DEFAULT_BRANCH}"
  if [ -z "${MOSAIC_BRANCH:-}" ]; then case "$BRANCH" in claude/project-thread-*) BRANCH=HEAD ;; esac; fi   # leftover update-branch on an old work branch -> default branch (merged work lives there)
  if [ "$BRANCH" = HEAD ]; then REF=HEAD; else REF="refs/heads/$BRANCH"; fi
  REPO="${MOSAIC_REPO:-$DEFAULT_REPO}"
  URL="${MOSAIC_ZIP_URL:-https://github.com/$REPO/archive/$REF.zip}"
  TMP="$(mktemp -d "${TMPDIR:-/tmp}/mosaic-update.XXXXXX")" || die "cannot create a temp folder"
  trap 'rm -rf "$TMP"' EXIT
  [ -f "$ROOT/mosaic-terminal/pyproject.toml" ] || die "$ROOT is not the project folder (mosaic-terminal/pyproject.toml missing)."
  command -v unzip >/dev/null 2>&1 || die "unzip not found (it ships with macOS)."

  say "Mosaic update: branch $BRANCH"
  OLD_VER="$(grep -E '^__version__' "$ROOT/mosaic-terminal/mt/__init__.py" 2>/dev/null | head -1 | cut -d'"' -f2)"
  OLD_PP="$(shasum "$ROOT/mosaic-terminal/pyproject.toml" 2>/dev/null | cut -d' ' -f1)"

  ZIP="$ZIP_ARG"
  if [ -z "$ZIP" ]; then
    ZIP="$TMP/latest.zip"
    say "Downloading $URL"
    CODE="$(curl -sSL -m 180 -o "$ZIP" -w '%{http_code}' "$URL" 2>/dev/null || echo 000)"
    if { [ "$CODE" != "200" ] && [ "${URL#file:}" = "$URL" ]; } || ! unzip -tq "$ZIP" >/dev/null 2>&1; then
      say "  No direct download (HTTP $CODE). The repository is probably private, so there is no public ZIP link."
      DL="${MOSAIC_DOWNLOADS:-$HOME/Downloads}"
      FOUND="$(ls -t "$DL"/[Cc]laude-[Cc]ode*.zip 2>/dev/null | head -n1 || true)"
      if [ -z "$FOUND" ]; then
        die "Could not fetch the update automatically." \
            "1. In Chrome open https://github.com/$REPO and pick the branch '$BRANCH'." \
            "2. Click Code > Download ZIP (it lands in ~/Downloads as claude-code-*.zip)." \
            "3. Run this update again: it picks up the newest claude-code*.zip in $DL by itself."
      fi
      if [ -z "$ZIP_ARG" ] && [ -n "$(find "$FOUND" -mmin +1440 2>/dev/null)" ]; then
        die "The download failed and the newest ZIP in $DL is older than 24 hours ($FOUND). Using it would install an OLD version." \
            "Download a fresh ZIP from https://github.com/$REPO (Code > Download ZIP), then run: bash update.sh --zip <that file>"
      fi
      ZIP="$FOUND"
      say "Using the newest downloaded ZIP: $ZIP ($(date -r "$ZIP" '+%Y-%m-%d %H:%M' 2>/dev/null))"
    fi
  fi
  [ -f "$ZIP" ] || die "ZIP not found: $ZIP"
  COMMIT="$(unzip -z "$ZIP" 2>/dev/null | tail -n1 | tr -d '[:space:]')"
  mkdir -p "$TMP/x" && unzip -q "$ZIP" -d "$TMP/x" || die "could not unzip $ZIP"
  SRC="$(find "$TMP/x" -maxdepth 2 -type d -name mosaic-terminal -print -quit | xargs -I{} dirname {})"
  [ -n "$SRC" ] && [ -f "$SRC/mosaic-terminal/pyproject.toml" ] || die "the ZIP does not contain mosaic-terminal/ (wrong download?)"

  say "Copying files into $ROOT (keeping holdings.json, .venv, your settings)"
  EXC=(--exclude=.venv --exclude=.git --exclude=holdings.json --exclude=update-branch --exclude=/data --exclude='*.local' --exclude=.DS_Store --exclude=node_modules)
  if command -v rsync >/dev/null 2>&1; then
    rsync -a "${EXC[@]}" "$SRC"/ "$ROOT"/ || die "rsync failed"
  else
    ( cd "$SRC" && tar -cf - --exclude=.venv --exclude=.git --exclude=holdings.json --exclude=update-branch --exclude=./data --exclude='*.local' --exclude=node_modules . ) | ( cd "$ROOT" && tar -xf - ) || die "copy failed"
  fi
  find "$ROOT" -maxdepth 1 \( -name '*.sh' -o -name '*.command' \) -exec chmod +x {} + 2>/dev/null
  command -v xattr >/dev/null 2>&1 && xattr -dr com.apple.quarantine "$ROOT" 2>/dev/null

  # BUILD in the install root (not excluded above): `mosaic doctor` and the About panel show it when there is no .git
  case "$COMMIT" in
    [0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]*) printf '%.7s\n' "$COMMIT" > "$ROOT/BUILD" ;;
    *) rm -f "$ROOT/BUILD" ;;   # browser ZIP: build unknown, never keep a stale one
  esac

  NEW_PP="$(shasum "$ROOT/mosaic-terminal/pyproject.toml" 2>/dev/null | cut -d' ' -f1)"
  if [ ! -x "$ROOT/.venv/bin/python" ] || [ "$OLD_PP" != "$NEW_PP" ]; then
    say "Dependencies changed (or first run): running the installer"
    bash "$ROOT/install.sh" --yes || die "the installer failed; read the message above and run update again."
  else
    say "Dependencies unchanged: no reinstall needed"
    # editable install: new code is live; refresh the entry point metadata cheaply
    "$ROOT/.venv/bin/python" -c 'import mt' >/dev/null 2>&1 || bash "$ROOT/install.sh" --yes
  fi

  NEW_VER="$(grep -E '^__version__' "$ROOT/mosaic-terminal/mt/__init__.py" 2>/dev/null | head -1 | cut -d'"' -f2)"
  say ""
  say "Updated: version ${OLD_VER:-?} -> ${NEW_VER:-?}, branch $BRANCH, commit ${COMMIT:-unknown (from a browser ZIP: browser ZIP)}"
  say "If Mosaic is open, quit it and start it again to run the new version."
  if [ -x "$ROOT/.venv/bin/mosaic" ]; then say ""; say "== mosaic doctor =="; "$ROOT/.venv/bin/mosaic" doctor || true; fi
  return 0
}

{ main; exit $?; }
