import functools
import os
import signal
import sys

from PySide6.QtCore import QLoggingCategory
from PySide6.QtWidgets import QApplication

from . import __version__
from .config import Config
from .radio import Radio
from .launcher import APP_ID, install, repair
from .themes import theme_for
from .ui import Window, dress


def main():
    print(f"FM Radio {__version__}", flush=True)  # so a pasted log says which version it came from
    if "--install-launcher" in sys.argv:
        print(f"Added FM Radio to your application menu: {install()}")
        return 0
    repair()
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    # Desktops complain about apps without an installed launcher; it affects nothing here.
    QLoggingCategory.setFilterRules("qt.qpa.services.warning=false")
    if "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"):
        # Use Plasma's own folder picker. Unlike Qt's, it can browse network shares.
        os.environ.setdefault("QT_QPA_PLATFORMTHEME", "xdgdesktopportal")
    app = QApplication(sys.argv)
    app.setApplicationName("FM Radio")
    app.setDesktopFileName(APP_ID)
    config = Config.load()
    dress(app, theme_for(config))
    make_radio = Radio
    if "--demo" in sys.argv:  # try the app without a dongle
        from .sim import SimulatedDongle

        make_radio = functools.partial(Radio, open_device=SimulatedDongle)
    window = Window(config, make_radio)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
