#!/bin/bash
# Prints the notes for a version: its part of CHANGELOG.md, then how to install it.
set -euo pipefail

cd "$(dirname "$0")/.."
changes="$(awk -v heading="## $1" '$0 == heading { on = 1; next } /^## / { on = 0 } on' CHANGELOG.md)"
if [ -z "${changes//[[:space:]]/}" ]; then
    echo "CHANGELOG.md has nothing under \"## $1\"." >&2
    exit 1
fi
cat <<NOTES
![FM Radio](https://raw.githubusercontent.com/murderbymodem/RTLSDR-FM-RADIO/v$1/docs/playing.png)
$changes

## Install

Download \`FM_Radio-$1-x86_64.AppImage\`, allow it to run (in Dolphin: right-click, Properties, Permissions), and double-click it. If an earlier version is in your application menu, opening this one once updates the menu.

It needs a 64-bit Intel or AMD computer with glibc 2.34 or newer (Ubuntu 22.04, Debian 12, Fedora 35 or later). The dongle driver, librtlsdr, is included. Its source code is attached for its GPL licence; you don't need it to use the app.
NOTES
