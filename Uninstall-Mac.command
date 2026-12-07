#!/bin/bash
# Double-click to remove Mosaic Terminal's command and environment (your downloaded folder is kept).
cd "$(dirname "$0")" || exit 1
bash ./uninstall.sh "$@"
read -r -p "Press Enter to close this window. " _
