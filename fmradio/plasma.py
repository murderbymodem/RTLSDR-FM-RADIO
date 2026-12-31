"""What the user's Plasma desktop looks like: its colour scheme, font and icons.

Plasma's own programs get these from KDE's libraries. We read the same files, and fall
back to Breeze, Plasma's default, when they aren't there.
"""

import configparser
import os
import re
from pathlib import Path

LIGHT = {
    "window": "#eff0f1", "view": "#ffffff", "button": "#fcfcfc", "header": "#dee0e2", "text": "#232629",
    "quiet": "#707d8a", "highlight": "#3daee9", "highlighted": "#ffffff", "negative": "#da4453",
}
DARK = {
    "window": "#2a2e32", "view": "#1b1e20", "button": "#31363b", "header": "#31363b", "text": "#fcfcfc",
    "quiet": "#a1a9b1", "highlight": "#3daee9", "highlighted": "#fcfcfc", "negative": "#da4453",
}
_KEYS = {  # where a scheme keeps each of those
    "window": ("Window", "BackgroundNormal"), "view": ("View", "BackgroundNormal"), "button": ("Button", "BackgroundNormal"),
    "header": ("Header", "BackgroundNormal"), "text": ("Window", "ForegroundNormal"), "quiet": ("Window", "ForegroundInactive"),
    "highlight": ("Selection", "BackgroundNormal"), "highlighted": ("Selection", "ForegroundNormal"),
    "negative": ("Window", "ForegroundNegative"),
}


def _config():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _data():
    """Where shared data lives, the user's own first."""
    own = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    shared = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    # An AppImage may put its own folders in this list; the system's are always wanted.
    return [Path(p) for p in dict.fromkeys((str(own), *filter(None, shared.split(":")), "/usr/share"))]


def settings_files():
    """Plasma's settings, in increasing order of importance."""
    return [_config() / "kdedefaults" / "kdeglobals", _config() / "kdeglobals"]


def _read(*paths):
    parser = configparser.ConfigParser(strict=False, interpolation=None, delimiters=("=",), comment_prefixes=("#",), allow_no_value=True)
    parser.optionxform = str
    for path in paths:
        try:
            parser.read_string(path.read_text(errors="replace"))
        except (OSError, configparser.Error):
            pass
    return parser


def _colour(text):
    """Plasma writes colours as 61,174,233 or #3daee9."""
    if text and re.fullmatch(r"#[0-9a-fA-F]{6}", text.strip()):
        return text.strip().lower()
    parts = (text or "").split(",")
    if len(parts) in (3, 4) and all(p.strip().isdigit() and int(p) < 256 for p in parts):
        return "#%02x%02x%02x" % tuple(int(p) for p in parts[:3])
    return None


def is_dark(colour):
    red, green, blue = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.3 * red + 0.59 * green + 0.11 * blue < 128


def scheme():
    """The colours in use, with the keys of LIGHT."""
    settings = _read(*settings_files())
    name = settings.get("General", "ColorScheme", fallback="") or ""
    found = next((p for d in _data() if name and (p := d / "color-schemes" / f"{name}.colors").is_file()), None)
    source = _read(*([found] if found else []), *settings_files())
    colours = {key: _colour(source.get(f"Colors:{group}", entry, fallback=None)) for key, (group, entry) in _KEYS.items()}
    dark = is_dark(colours["window"]) if colours["window"] else "dark" in name.lower()
    base = DARK if dark else LIGHT
    if colours["window"] and not colours["header"]:  # older schemes have no header of their own
        colours["header"] = colours["window"]
    return {key: colours[key] or base[key] for key in base}


def font():
    """The family of the general font, or None."""
    text = _read(*settings_files()).get("General", "font", fallback="") or ""
    return text.split(",")[0].strip() or None


def icon(name, dark):
    """The SVG text of an icon from the desktop's icon theme or from Breeze, or None."""
    chosen = _read(*settings_files()).get("Icons", "Theme", fallback="") or ""
    if not re.fullmatch(r"[\w .+-]+", chosen):
        chosen = ""
    for theme in dict.fromkeys(filter(None, (chosen, "breeze-dark" if dark else "breeze", "breeze"))):
        for data in _data():
            for kind in ("actions", "status"):
                for size in ("22", "24", "symbolic"):
                    for path in (data / "icons" / theme / kind / size / f"{name}.svg", data / "icons" / theme / f"{size}x{size}" / kind / f"{name}.svg"):
                        try:
                            return path.read_text()
                        except (OSError, UnicodeDecodeError):
                            pass
    return None


def tint(svg, colour):
    """Icons made for Plasma leave their colour to the scheme, under the name ColorScheme-Text."""
    return re.sub(r"(\.ColorScheme-Text\s*\{\s*color\s*:\s*)#[0-9a-fA-F]+", rf"\g<1>{colour}", svg)
