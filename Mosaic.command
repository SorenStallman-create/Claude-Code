#!/bin/bash
# Double-click to open the Mosaic dashboard (run Install-Mac.command once first).
cd "$(dirname "$0")" || exit 1
if [ ! -x ./.venv/bin/mosaic ]; then
  echo "Mosaic is not installed yet. Double-click Install-Mac.command first."
  read -r -p "Press Enter to close this window. " _
  exit 1
fi
./.venv/bin/mosaic "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo
  echo "Mosaic stopped (code $status). Try:  mosaic doctor"
  read -r -p "Press Enter to close this window. " _
fi
exit "$status"
