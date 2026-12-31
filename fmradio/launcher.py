"""Add the radio to the desktop's application menu.

This also gives it its icon: on Wayland, desktops such as Plasma find a window's icon
through the installed launcher whose name matches the app.
"""

import os
import sys
from pathlib import Path

APP_ID = "fmradio"
ICON = Path(__file__).with_name("icon.svg")


def _command():
    script = Path(sys.argv[0]).absolute()
    parts = [str(script)] if script.name == APP_ID else [sys.executable, "-m", "fmradio"]
    # Quoting rules of the Desktop Entry Specification.
    escaped = (part.replace("\\", "\\\\\\\\").replace('"', '\\\\"').replace("`", "\\\\`").replace("$", "\\\\$") for part in parts)
    return " ".join(f'"{part}"' for part in escaped).replace("%", "%%")


def install():
    """Write the launcher and icon for this user, and return the launcher's path."""
    share = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    picture = share / f"icons/hicolor/scalable/apps/{APP_ID}.svg"
    entry = share / f"applications/{APP_ID}.desktop"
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
