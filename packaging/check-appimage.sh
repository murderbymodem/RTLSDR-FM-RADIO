#!/bin/bash
# Starts an AppImage with a simulated dongle and no screen, and checks that it is still running a little later.
set -uo pipefail

image="$(realpath "$1")"
log="$(mktemp)"
home="$(mktemp -d)"
HOME="$home" XDG_CONFIG_HOME="$home" QT_QPA_PLATFORM=offscreen \
    timeout 15 "$image" --appimage-extract-and-run --demo > "$log" 2>&1
code=$?
cat "$log"
if [ "$code" != 124 ] || grep -q "Traceback" "$log"; then  # 124: timeout had to stop it
    echo "It didn't keep running (exit code $code)."
    exit 1
fi
echo "It runs."
