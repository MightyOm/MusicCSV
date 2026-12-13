"""Build a standalone, double-clickable app for the OS you are running on.

    python packaging/build.py

PyInstaller cannot cross-compile: run this on Windows to get a Windows app,
on macOS for a macOS app, and on Linux for a Linux app (the GitHub Actions
workflow in .github/workflows does all three for you).

Output goes to ./dist/ :
    Windows : dist/MusicCSVExporter/MusicCSVExporter.exe   (+ MusicCSVExporter-windows.zip)
    macOS   : dist/MusicCSVExporter.app                    (+ .dmg if hdiutil is available)
    Linux   : dist/MusicCSVExporter/MusicCSVExporter       (+ MusicCSVExporter-linux.tar.gz)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
NAME = "MusicCSVExporter"
BUNDLE_ID = "com.musiccsv.exporter"


def run(cmd: list[str]) -> None:
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)


def make_icns() -> Path | None:
    """macOS needs an .icns file; build one from the iconset with Apple's iconutil."""
    icns = ROOT / "assets" / "icon.icns"
    iconset = ROOT / "assets" / "icon.iconset"
    if icns.exists():
        return icns
    if shutil.which("iconutil") and iconset.exists():
        run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)])
        return icns
    return None


def main() -> int:
    try:
        import PyInstaller  # noqa: F401  (only checking that it is installed)
    except ImportError:
        print("PyInstaller is not installed. Run:  pip install -r requirements-dev.txt")
        return 1

    for folder in (DIST, BUILD):
        shutil.rmtree(folder, ignore_errors=True)

    args = [
        sys.executable, "-m", "PyInstaller", str(ROOT / "run.py"),
        "--name", NAME,
        "--windowed",  # no console window
        "--noconfirm", "--clean",
        "--distpath", str(DIST), "--workpath", str(BUILD), "--specpath", str(BUILD),
        "--paths", str(ROOT),
        "--add-data", f"{ROOT / 'musiccsv' / 'resources'}{os.pathsep}musiccsv/resources",
        "--exclude-module", "tkinter",
    ]
    if sys.platform == "win32":
        args += ["--icon", str(ROOT / "assets" / "icon.ico")]
    elif sys.platform == "darwin":
        icns = make_icns()
        if icns:
            args += ["--icon", str(icns)]
        args += ["--osx-bundle-identifier", BUNDLE_ID]
    run(args)

    # ---- package for distribution
    if sys.platform == "win32":
        archive = shutil.make_archive(str(DIST / f"{NAME}-windows"), "zip", DIST, NAME)
    elif sys.platform == "darwin":
        app = DIST / f"{NAME}.app"
        archive = shutil.make_archive(str(DIST / f"{NAME}-macos"), "zip", DIST, f"{NAME}.app")
        if shutil.which("hdiutil"):
            dmg = DIST / f"{NAME}.dmg"
            run(["hdiutil", "create", "-volname", "MusicCSV Exporter", "-srcfolder", str(app),
                 "-ov", "-format", "UDZO", str(dmg)])
            print(f"Disk image: {dmg}")
    else:
        archive = shutil.make_archive(str(DIST / f"{NAME}-linux"), "gztar", DIST, NAME)

    print(f"\nDone. Distributable archive: {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
