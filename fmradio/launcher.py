"""Add the radio to the desktop's application menu.

This also gives it its icon: on Wayland, desktops such as Plasma find a window's icon
through the installed launcher whose name matches the app.
"""

import os
import re
import sys
from pathlib import Path

APP_ID = "fmradio"
ICON = Path(__file__).with_name("icon.svg")


def _appimage():
    """The AppImage we are running from, if any. (Programs started by another one inherit its variables.)"""
    inside = os.environ.get("APPDIR")
    if inside and Path(__file__).is_relative_to(inside):
        return os.environ.get("APPIMAGE")
    return None


def _command():
    script = Path(sys.argv[0]).absolute()
    parts = [str(script)] if script.name == APP_ID else [sys.executable, "-m", "fmradio"]
    if _appimage():
        parts = [_appimage()]
    # Quoting rules of the Desktop Entry Specification.
    escaped = (part.replace("\\", "\\\\\\\\").replace('"', '\\\\"').replace("`", "\\\\`").replace("$", "\\\\$") for part in parts)
    return " ".join(f'"{part}"' for part in escaped).replace("%", "%%")


def _share():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def _entry():
    return _share() / f"applications/{APP_ID}.desktop"


def _picture():
    return _share() / f"icons/hicolor/scalable/apps/{APP_ID}.svg"


def repair():
    """Keep an installed launcher current: its icon, and what it starts if that has since been deleted."""
    try:
        command = re.search(r'^Exec="([^"]*)"', _entry().read_text(encoding="utf-8"), re.M)
        if command and not Path(command[1].replace("%%", "%")).exists():
            install()
        elif command and _picture().read_bytes() != ICON.read_bytes():
            _picture().write_bytes(ICON.read_bytes())
    except OSError:
        pass  # not installed, or not ours to change


def install():
    """Write the launcher and icon for this user, and return the launcher's path."""
    picture = _picture()
    entry = _entry()
    for path in (picture, entry):
        path.parent.mkdir(parents=True, exist_ok=True)
    picture.write_bytes(ICON.read_bytes())
    entry.write_text(
        "[Desktop Entry]\nType=Application\nName=FM Radio\nGenericName=Radio\n"
        "Comment=Listen to FM radio with an RTL-SDR dongle\n"
        f"Exec={_command()}\nIcon={APP_ID}\nCategories=AudioVideo;Audio;Tuner;\n"
        f"StartupWMClass={APP_ID}\nTerminal=false\n",
        encoding="utf-8",
    )
    return entry
