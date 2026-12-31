"""Remove what the radio doesn't use, mostly the larger half of Qt."""

import shutil
import subprocess
import sys
from pathlib import Path

app = Path(sys.argv[1])
site = next((app / "usr/python/lib").glob("python3.*")) / "site-packages"
qt = site / "PySide6"
KEEP_MODULES = {"QtCore", "QtDBus", "QtGui", "QtSvg", "QtWidgets"}
KEEP_PLUGINS = {
    "platforms": ("libqwayland", "libqxcb", "libqoffscreen"),
    "platformthemes": ("libqxdgdesktopportal",),
    "imageformats": ("libqjpeg", "libqwebp", "libqsvg"),
    "iconengines": ("",), "xcbglintegrations": ("",), "wayland-shell-integration": ("",),
    "wayland-decoration-client": ("",), "wayland-graphics-integration-client": ("",),
    "platforminputcontexts": ("libcompose", "libibus"),
}


def size():
    return sum(p.lstat().st_size for p in app.rglob("*") if p.is_file()) // 1_000_000


def remove(path):
    shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink(missing_ok=True)


before = size()
for path in list(qt.iterdir()):
    name = path.name
    if name.startswith("Qt") and name != "Qt" and name.split(".")[0] not in KEEP_MODULES:
        remove(path)
    elif path.suffix == ".pyi" or name in {"include", "typesystems", "glue", "doc", "scripts"}:
        remove(path)
    elif path.is_file() and path.suffix == "" and not name.startswith("lib"):
        remove(path)  # Designer, Linguist and other tools
for path in list((qt / "Qt").iterdir()):
    if path.name not in {"lib", "plugins"}:
        remove(path)
for folder in list((qt / "Qt/plugins").iterdir()):
    wanted = KEEP_PLUGINS.get(folder.name)
    for plugin in list(folder.iterdir()):
        if wanted is None or not plugin.name.startswith(wanted):
            remove(plugin)
    if not any(folder.iterdir()):
        remove(folder)

# Keep the Qt libraries that something still here is linked to.
needed, todo = set(), [p for p in qt.rglob("*.so*") if p.parent != qt / "Qt/lib"]
libraries = {p.name: p for p in (qt / "Qt/lib").iterdir()}
while todo:
    out = subprocess.run(["ldd", todo.pop()], capture_output=True, text=True).stdout
    for name in (line.split()[0] for line in out.splitlines() if line.strip()):
        if name in libraries and name not in needed:
            needed.add(name)
            todo.append(libraries[name])
for name, path in libraries.items():
    if name not in needed:
        remove(path)

for pattern in ("pip", "pip-*", "pygments", "setuptools*"):
    for path in site.glob(pattern):
        remove(path)
for path in list(site.rglob("tests")) + list(app.rglob("__pycache__")):
    if path.is_dir():
        remove(path)
standard = site.parent
for name in ("idlelib", "tkinter", "turtledemo", "ensurepip", "test", "lib2to3", "turtle.py"):
    if (standard / name).exists():
        remove(standard / name)
for path in list(standard.glob("config-*")) + list((app / "usr/python").glob("lib/t[ck]*")) + list((app / "usr/python").glob("lib/itcl*")):
    remove(path)
for path in (app / "usr/python/share", app / "usr/python/include"):
    if path.exists():
        remove(path)
print(f"{before} MB -> {size()} MB")
