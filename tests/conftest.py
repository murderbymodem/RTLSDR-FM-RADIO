import os
from pathlib import Path

# A virtual 1080p screen; Qt's default one is too small to click everything on.
os.environ.setdefault("QT_QPA_PLATFORM", f"offscreen:configfile={Path(__file__).with_name('screen.json')}")
