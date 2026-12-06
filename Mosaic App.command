#!/bin/bash
# Double-click to open the Mosaic desktop app (run Install-Mac.command once first).
# Keep this window open while you use the app; close it to quit.
cd "$(dirname "$0")" || exit 1
if [ ! -x ./.venv/bin/mosaic ]; then
  echo "Mosaic is not installed yet. Double-click Install-Mac.command first."
  read -r -p "Press Enter to close this window. " _
  exit 1
fi
./.venv/bin/python -m mt app "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo
  echo "Mosaic app stopped (code $status). Try:  mosaic doctor"
  read -r -p "Press Enter to close this window. " _
fi
exit "$status"
