# Software in the AppImage

FM Radio itself is under the MIT licence. The AppImage also contains the following. Nothing is modified, only unused parts left out.
Because librtlsdr is under the GPL, the AppImage as a whole may be shared under the terms of the
GPL, version 2 or later.

| Software | Licence | Source |
|---|---|---|
| librtlsdr 2.0.3 | GPL-2.0-or-later | https://gitea.osmocom.org/sdr/rtl-sdr (tag v2.0.3) |
| libusb 1.0.27 | LGPL-2.1-or-later | https://github.com/libusb/libusb/releases/tag/v1.0.27 |
| Qt 6 and PySide6 | LGPL-3.0 | https://code.qt.io/cgit/pyside/pyside-setup.git and https://download.qt.io/official_releases/qt/ |
| lameenc (with LAME) | LGPL-3.0-or-later | https://github.com/chrisstaite/lameenc |
| Python 3.12 | PSF-2.0 | https://github.com/astral-sh/python-build-standalone |
| NumPy | BSD-3-Clause | https://github.com/numpy/numpy |
| shazamio | MIT | https://github.com/shazamio/ShazamIO |

Exact versions of the Python packages, including the smaller ones shazamio needs, are in
`packaging/requirements.txt`. Their own licence files are in `usr/python/lib/python3.12/site-packages`.
`packaging/build-appimage.sh` rebuilds the AppImage from these sources.

The AppImage is an ordinary filesystem: `--appimage-extract` unpacks it, so any library in it can
be replaced. `FMRADIO_LIBRTLSDR=/path/to/librtlsdr.so` uses another dongle driver.
