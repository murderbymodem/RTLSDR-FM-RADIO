"""Add the radio to the desktop's application menu.

This also gives it its icon: on Wayland, desktops such as Plasma find a window's icon
through the installed launcher whose name matches the app.
"""

import os
import re
import sys
from pathlib import Path

from . import __version__, plasma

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


def picture():
    """The app's icon as SVG text, in the desktop's accent colour like the rest of the app, and that colour."""
    colours = plasma.scheme()
    accent = colours["highlight"]
    svg = ICON.read_text(encoding="utf-8")
    for drawn, shade in (("#1b9b70", 1), ("#147353", 0.74), ("#0e513a", 0.52)):
        svg = svg.replace(drawn, "#%02x%02x%02x" % tuple(round(int(accent[k : k + 2], 16) * shade) for k in (1, 3, 5)))
    if not plasma.is_dark(accent):  # white wouldn't show up well
        svg = svg.replace("#fcfcfc", colours["highlighted"])
    return svg, accent


def _install_picture():
    """Save the icon for the menu, and return its name."""
    svg, accent = picture()
    folder = _share() / "icons/hicolor/scalable/apps"
    folder.mkdir(parents=True, exist_ok=True)
    # Plasma remembers pictures by name, so one that looks different needs another name.
    path = folder / f"fmradio-icon-{accent[1:]}.svg"
    path.write_text(svg, encoding="utf-8")
    for old in (folder / f"{APP_ID}.svg", *folder.glob("fmradio-antenna*.svg"), *folder.glob("fmradio-icon-*.svg")):
        if old != path:
            old.unlink(missing_ok=True)
    return path.stem


def _age(version):
    """Something to compare versions by. A beta, such as 0.12.0b3, comes before its release."""
    parts = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:b(\d+))?", version)
    return tuple(int(p) if p else 1_000_000 for p in parts.groups()) if parts else (0,)


def repair():
    """Keep an installed launcher current.

    It is pointed here if it starts an older AppImage than this, or something since deleted. Its icon follows the
    desktop's accent colour.
    """
    try:
        entry = _entry().read_text(encoding="utf-8")
        command = re.search(r'^Exec="([^"]*)"', entry, re.M)
        version = re.search(r"^X-FMRadio-Version=(.*)$", entry, re.M)  # missing before 0.12.0b3
        age = _age(version[1] if version else "")
        older = _appimage() and age < _age(__version__)
        if command and (older or not Path(command[1].replace("%%", "%")).exists()):
            install()
        elif command and age <= _age(__version__) and f"-{picture()[1][1:]}\n" not in entry:
            _entry().write_text(re.sub(r"^Icon=.*$", f"Icon={_install_picture()}", entry, flags=re.M), encoding="utf-8")
    except OSError:
        pass  # not installed, or not ours to change


def install():
    """Write the launcher and icon for this user, and return the launcher's path."""
    entry = _entry()
    entry.parent.mkdir(parents=True, exist_ok=True)
    name = _install_picture()
    entry.write_text(
        "[Desktop Entry]\nType=Application\nName=FM Radio\nGenericName=Radio\n"
        "Comment=Listen to FM radio with an RTL-SDR dongle\n"
        f"Exec={_command()}\nIcon={name}\nCategories=AudioVideo;Audio;Tuner;\n"
        f"StartupWMClass={APP_ID}\nTerminal=false\nX-FMRadio-Version={__version__}\n",
        encoding="utf-8",
    )
    return entry
