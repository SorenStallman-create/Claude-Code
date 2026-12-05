#!/bin/bash
# Double-click me (first time: right-click > Open). Fetches the latest Mosaic Terminal and installs it over this folder.
cd "$(dirname "$0")" || exit 1
xattr -dr com.apple.quarantine . 2>/dev/null
bash ./update.sh "$@"
status=$?
echo
[ "$status" -ne 0 ] && echo "The update did not finish. Read the message above and double-click this file again."
read -r -p "Press Enter to close this window. " _
exit "$status"
