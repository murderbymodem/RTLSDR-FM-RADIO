"""Add the radio to the desktop's application menu.

This also gives it its icon: on Wayland, desktops such as Plasma find a window's icon
through the installed launcher whose name matches the app.
"""

import os
import re
import sys
from pathlib import Path

from . import __version__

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
    # Not simply "fmradio", as it was once: Plasma remembers pictures by name, and would go on showing the old one.
    return _share() / "icons/hicolor/scalable/apps/fmradio-antenna.svg"


def _age(version):
    """Something to compare versions by. A beta, such as 0.12.0b3, comes before its release."""
    parts = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:b(\d+))?", version)
    return tuple(int(p) if p else 1_000_000 for p in parts.groups()) if parts else (0,)


def repair():
    """Point an installed launcher here if it starts an older AppImage than this, or something since deleted."""
    try:
        entry = _entry().read_text(encoding="utf-8")
        command = re.search(r'^Exec="([^"]*)"', entry, re.M)
        version = re.search(r"^X-FMRadio-Version=(.*)$", entry, re.M)  # missing before 0.12.0b3
        older = _appimage() and _age(version[1] if version else "") < _age(__version__)
        if command and (older or not Path(command[1].replace("%%", "%")).exists()):
            install()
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
        f"Exec={_command()}\nIcon={picture.stem}\nCategories=AudioVideo;Audio;Tuner;\n"
        f"StartupWMClass={APP_ID}\nTerminal=false\nX-FMRadio-Version={__version__}\n",
        encoding="utf-8",
    )
    picture.with_name(f"{APP_ID}.svg").unlink(missing_ok=True)  # from earlier versions
    return entry
