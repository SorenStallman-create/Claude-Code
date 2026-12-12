#!/usr/bin/env bash
# One-line install/update (Mac/Linux), no GitHub sign-in, git, brew or token. Paste in Terminal:
#   curl -fsSL https://raw.githubusercontent.com/sorenstallman-create/claude-code/HEAD/get-mosaic.sh | bash
# Installs into ~/Claude-Code (or updates it, keeping holdings.json and .venv), then runs `mosaic doctor`.
set -euo pipefail
REPO="${MOSAIC_REPO:-sorenstallman-create/claude-code}"
BRANCH="${MOSAIC_BRANCH:-HEAD}"   # HEAD = the repository's main (default) branch
if [ "$BRANCH" = HEAD ]; then REF=HEAD; else REF="refs/heads/$BRANCH"; fi
DEST="${MOSAIC_DIR:-$HOME/Claude-Code}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/mosaic-get.XXXXXX")"; trap 'rm -rf "$TMP"' EXIT
echo "Downloading $REPO ($BRANCH)"
curl -fsSL -m 180 -o "$TMP/m.zip" "https://codeload.github.com/$REPO/zip/$REF" || {
  echo "ERROR: download failed. If the repository is private this link cannot work; ask Claude." >&2; exit 1; }
unzip -tq "$TMP/m.zip" >/dev/null || { echo "ERROR: bad download" >&2; exit 1; }
mkdir -p "$TMP/x" "$DEST"; unzip -q "$TMP/m.zip" -d "$TMP/x"
SRC="$(find "$TMP/x" -maxdepth 1 -mindepth 1 -type d | head -n1)"
if command -v rsync >/dev/null 2>&1; then
  rsync -a --exclude=.venv --exclude=.git --exclude=holdings.json --exclude=update-branch --exclude=/data --exclude='*.local' "$SRC"/ "$DEST"/
else
  ( cd "$SRC" && tar -cf - --exclude=.venv --exclude=.git --exclude=holdings.json --exclude=update-branch --exclude=./data --exclude='*.local' . ) | ( cd "$DEST" && tar -xf - )
fi
chmod +x "$DEST"/*.sh "$DEST"/*.command 2>/dev/null || true
command -v xattr >/dev/null 2>&1 && xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
bash "$DEST/install.sh" --yes
export PATH="$HOME/.local/bin:$PATH"
echo; echo "== mosaic doctor =="
"$DEST/.venv/bin/mosaic" doctor || true
echo; echo "Done. Open a new Terminal window and type: mosaic"
