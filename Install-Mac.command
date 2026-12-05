#!/bin/bash
# Double-click me (first time: right-click > Open). Installs Mosaic Terminal; safe to run again to update.
cd "$(dirname "$0")" || exit 1
xattr -dr com.apple.quarantine . 2>/dev/null
bash ./install.sh "$@"
status=$?
echo
if [ "$status" -ne 0 ]; then
  echo "The install did not finish. Read the message above, fix it, and double-click this file again."
fi
read -r -p "Press Enter to close this window. " _
exit "$status"
