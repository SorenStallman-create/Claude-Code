#!/usr/bin/env bash
# Removes what install.sh added: ~/.local/bin/mosaic, the PATH lines in your shell files, and <folder>/.venv.
# Keeps: this folder, uv, and your data (config and cache folders, listed at the end). Run: bash uninstall.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCH="$HOME/.local/bin/mosaic"
LMARK="# Mosaic Terminal launcher (written by install.sh)"
MARK="# >>> mosaic-terminal >>>"
MARK_END="# <<< mosaic-terminal <<<"

if [ -f "$LAUNCH" ] && grep -qF "$LMARK" "$LAUNCH"; then rm -f "$LAUNCH"; echo "Removed $LAUNCH"; fi
for f in "$HOME/Desktop/Mosaic App.command" "$HOME/Desktop/Mosaic App.desktop"; do if [ -f "$f" ] && grep -q "Mosaic App" "$f"; then rm -f "$f"; echo "Removed $f"; fi; done
for rc in .zprofile .zshrc .bashrc .bash_profile .profile; do
  f="$HOME/$rc"
  if [ -f "$f" ] && grep -qF "$MARK" "$f"; then
    tmp="$(mktemp "${TMPDIR:-/tmp}/mosaic-rc.XXXXXX")"
    awk -v s="$MARK" -v e="$MARK_END" '$0==s{skip=1; next} $0==e{skip=0; next} !skip{print}' "$f" > "$tmp"
    cat "$tmp" > "$f"; rm -f "$tmp"
    echo "Cleaned ~/$rc"
  fi
done
if [ -d "$ROOT/.venv" ]; then rm -rf "$ROOT/.venv"; echo "Removed $ROOT/.venv"; fi
echo "Kept: your settings and cache in ~/.config/mosaic-terminal, ~/.local/share/mosaic-terminal, ~/.cache/mosaic-terminal"
echo "Delete the Mosaic folder yourself to finish. Done."
