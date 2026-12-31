"""Settings and presets, kept in ~/.config/fmradio/config.json."""

import json
import locale
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


@dataclass(frozen=True)
class Region:
    label: str
    low: int  # Hz
    high: int
    step: int
    deemphasis: float
    rbds: bool  # North American genre codes and call letters


REGIONS = {
    "americas": Region("Americas", 87_900_000, 107_900_000, 200_000, 75e-6, True),
    "world": Region("Europe and elsewhere", 87_500_000, 108_000_000, 100_000, 50e-6, False),
}
_AMERICAS = {"US", "CA", "MX", "BR", "AR", "CL", "CO", "PE", "VE", "PR", "EC", "BO", "UY", "PY"}


def country():
    """Two-letter country from the system locale; US if it doesn't say."""
    name = locale.getlocale()[0] or ""
    code = name.partition("_")[2][:2].upper()
    return code if len(code) == 2 and code.isalpha() else "US"


def _path():
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "fmradio" / "config.json"


@dataclass
class Config:
    region: str = field(default_factory=lambda: "americas" if country() in _AMERICAS else "world")
    frequency: int = 98_100_000
    volume: float = 0.6
    gain: float | None = None  # dB; None is automatic
    shazam: bool = False  # identify by sound when the station sends no song
    recordings: str = ""  # folder or URL; empty means "FM Radio" in the user's music folder
    colour: str = "desktop"  # or "light", "dark"
    window: str = ""  # size and position, as Qt saves it
    presets: dict[str, str] = field(default_factory=dict)  # "98100000" -> name
    stations: list[int] = field(default_factory=list)  # from the last scan

    @classmethod
    def load(cls):
        try:
            saved = json.loads(_path().read_text())
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        config = cls(**{k: v for k, v in saved.items() if k in known})
        if config.region not in REGIONS:
            config.region = "americas"
        return config

    def save(self):
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(self), indent=2))
        temp.replace(path)
