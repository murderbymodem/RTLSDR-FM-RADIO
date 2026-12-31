#!/bin/bash
# Builds dist/FM_Radio-VERSION-x86_64.AppImage. Needs network access, git, curl, make and Python 3.
# The result runs on any distribution with glibc 2.34 or newer (Ubuntu 22.04, Debian 12, Fedora 35).
set -euo pipefail

PYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20250818/cpython-3.12.11+20250818-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
LIBUSB_URL="https://github.com/libusb/libusb/releases/download/v1.0.27/libusb-1.0.27.tar.bz2"
RTLSDR_GIT="https://gitea.osmocom.org/sdr/rtl-sdr"
RTLSDR_TAG="v2.0.3"
TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
RUNTIME_URL="https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64"

root="$(cd "$(dirname "$0")/.." && pwd)"
work="${WORK:-$root/build/appimage}"
app="$work/AppDir"
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$root/fmradio/__init__.py")"
mkdir -p "$work" "$root/dist"
cd "$work"
rm -rf "$app" src
mkdir -p "$app/usr/lib" "$app/usr/share/licenses" src

fetch() { [ -s "$2" ] || { curl -fsSL --retry 3 -o "$2.part" "$1" && mv "$2.part" "$2"; }; }
fetch "$PYTHON_URL" python.tar.gz &
fetch "$LIBUSB_URL" libusb.tar.bz2 &
fetch "$TOOL_URL" appimagetool &
fetch "$RUNTIME_URL" runtime &
wait
sha256sum --check --quiet "$root/packaging/sources.sha256"
chmod +x appimagetool

echo "Python and packages"
tar xzf python.tar.gz && mv python "$app/usr/python"
py="$app/usr/python/bin/python3"
"$py" -m pip install -q --no-compile --disable-pip-version-check --only-binary=:all: \
    -r "$root/packaging/requirements.txt"
rm -rf "$root/build/lib"  # or files deleted since the last build would be packed again
"$py" -m pip install -q --no-compile --disable-pip-version-check --no-deps "$root"

echo "Dongle driver"
# Compiled against an old glibc, so that it runs on older systems than this one.
python3 -m venv zig && zig/bin/pip install -q --disable-pip-version-check ziglang==0.13.0
printf '#!/bin/sh\nexec "%s" -m ziglang cc -target x86_64-linux-gnu.2.28 "$@"\n' "$work/zig/bin/python" > cc
chmod +x cc
tar xjf libusb.tar.bz2 -C src
(cd src/libusb-1.0.27 && ./configure -q CC="$work/cc" --disable-static --disable-udev && make -s -j4) > libusb.log 2>&1 \
    || { tail libusb.log; exit 1; }
cp -L src/libusb-1.0.27/libusb/.libs/libusb-1.0.so.0 "$app/usr/lib/"
git -c advice.detachedHead=false clone -q --depth 1 --branch "$RTLSDR_TAG" "$RTLSDR_GIT" src/rtl-sdr
(cd src/rtl-sdr/src && "$work/cc" -O2 -fPIC -shared -DDETACH_KERNEL_DRIVER=1 -I../include \
    -I"$work/src/libusb-1.0.27/libusb" librtlsdr.c tuner_e4k.c tuner_fc0012.c tuner_fc0013.c tuner_fc2580.c tuner_r82xx.c \
    "$app/usr/lib/libusb-1.0.so.0" -lpthread -Wl,-soname,librtlsdr.so.2 -Wl,-rpath,'$ORIGIN' -o "$app/usr/lib/librtlsdr.so.2")

# The driver's licence, the GPL, asks for its source to be offered alongside.
git -C src/rtl-sdr archive --prefix="librtlsdr-${RTLSDR_TAG#v}/" -o "$root/dist/librtlsdr-${RTLSDR_TAG#v}-source.tar.gz" HEAD

echo "Trimming"
"$py" "$root/packaging/trim.py" "$app"
# The AppImage is read-only, so Python can't save compiled code later. Do it now, for a quick start.
"$py" -m compileall -q -j 0 --invalidation-mode unchecked-hash "$app/usr/python/lib"

echo "Licences"
cp "$root/LICENSE" "$app/usr/share/licenses/fmradio.txt"
cp src/rtl-sdr/COPYING "$app/usr/share/licenses/librtlsdr-GPL-2.0.txt"
cp src/libusb-1.0.27/COPYING "$app/usr/share/licenses/libusb-LGPL-2.1.txt"
cp "$root/packaging/THIRD-PARTY.md" "$app/usr/share/licenses/"

cp "$root/packaging/AppRun" "$app/AppRun" && chmod +x "$app/AppRun"
cp "$root/fmradio/icon.svg" "$app/fmradio.svg"
ln -s fmradio.svg "$app/.DirIcon"
cp "$root/packaging/fmradio.desktop" "$app/"

out="$root/dist/FM_Radio-$version-x86_64.AppImage"
ARCH=x86_64 VERSION="$version" ./appimagetool --appimage-extract-and-run --no-appstream \
    --runtime-file runtime "$app" "$out" > tool.log 2>&1 || { tail tool.log; exit 1; }
(cd "$root/dist" && sha256sum "$(basename "$out")" | tee "$(basename "$out").sha256")
ls -lh "$out"
