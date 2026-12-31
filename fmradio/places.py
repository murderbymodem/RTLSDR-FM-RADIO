"""Folders that may be on the network, such as smb://nas/music.

KDE's network shares aren't ordinary folders: only KDE programs see them. Its kio-fuse
service lends them a real path, but a different one after each login. So the address is what
we remember, and we ask for the path each time.
"""

import os
import re
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtDBus import QDBusConnection, QDBusMessage

PATIENCE = 45  # seconds; a sleeping server takes a while, and the desktop may ask for a password


def address(place):
    """What to remember for a chosen folder: a path, or a URL without any password. "" if it's neither."""
    place = place.strip()
    mounted = re.match(r".*/kio-fuse-[^/]+/([a-z][a-z0-9+.-]*)/([^/]+)(/.*)?$", place)
    if mounted:
        url = QUrl()
        url.setScheme(mounted[1])
        url.setAuthority(mounted[2])
        url.setPath(mounted[3] or "/")
    elif "://" in place:
        url = QUrl(place)
        if not url.isValid():
            return ""
        if url.isLocalFile():
            return url.toLocalFile()
        if not url.host():
            return ""
    else:
        path = os.path.expanduser(place)
        return os.path.normpath(path) if os.path.isabs(path) else ""
    if url.password():
        url.setUserInfo(url.userName())
    # Encoded, so that a # or % in a folder's name survives the round trip.
    return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


def _mount(url):
    call = QDBusMessage.createMethodCall(
        "org.kde.KIOFuse", "/org/kde/KIOFuse", "org.kde.KIOFuse.VFS", "mountUrl")
    call.setArguments([url])
    # Not a blocking call: that would hold Python's lock and silence the radio meanwhile.
    pending = QDBusConnection.sessionBus().asyncCall(call, PATIENCE * 1000)
    deadline = time.monotonic() + PATIENCE + 5
    while not pending.isFinished():
        if time.monotonic() > deadline:
            raise OSError("the network folder didn't respond")
        time.sleep(0.02)
    if pending.isError():
        error = pending.error()
        if "ServiceUnknown" in error.name() or "Disconnected" in error.name():
            raise OSError("network folders need the kio-fuse package")
        raise OSError("can't connect to the network folder")
    return Path(pending.reply().arguments()[0])


def open_folder(place):
    """A real path for this address. Slow for network folders. Raises OSError if it can't be reached."""
    return _mount(place) if "://" in place else Path(place)


def check(place):
    """Raise OSError unless files can be saved here."""
    folder = open_folder(place)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".fmradio-") as file:
        file.write(b"test")
        file.flush()
        os.fsync(file.fileno())
