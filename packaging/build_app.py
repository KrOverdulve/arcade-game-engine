"""Build the Arcade Designer as a standalone app with PyInstaller, and zip it.

    python packaging/build_app.py

Run it on the system you build for: macOS gives ``Arcade Designer.app``, Windows a folder
with ``Arcade Designer.exe``. The zip lands in ``dist/``. The app does not contain arcade:
every game has its own ``.venv`` with arcade, made with the Python installed on the computer.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "Arcade Designer"
PACKAGE = ROOT / "src" / "arcade_designer"

# Imported by nothing in the designer's own process (games use them, in their own Python).
EXCLUDE = ["arcade", "pyglet", "pymunk", "pytiled_parser", "tkinter", "pytest", "IPython", "numpy"]
# Qt parts the designer does not use: leaving them out makes the app much smaller.
QT_EXCLUDE = ["QtWebEngineCore", "QtWebEngineWidgets", "QtWebEngineQuick", "QtQml", "QtQuick", "QtQuick3D",
              "Qt3DCore", "Qt3DRender", "QtMultimedia", "QtMultimediaWidgets", "QtCharts", "QtDataVisualization",
              "QtGraphs", "QtPdf", "QtPdfWidgets", "QtBluetooth", "QtNfc", "QtPositioning", "QtLocation",
              "QtSensors", "QtSerialPort", "QtSql", "QtTest", "QtDesigner", "QtHelp", "QtOpenGL",
              "QtOpenGLWidgets", "QtRemoteObjects", "QtScxml", "QtSpatialAudio", "QtTextToSpeech",
              "QtWebChannel", "QtWebSockets", "QtHttpServer", "QtNetworkAuth", "QtSvgWidgets", "QtUiTools",
              "QtXml", "QtConcurrent", "QtStateMachine"]


def build() -> Path:
    separator = ";" if sys.platform == "win32" else ":"
    arguments = [
        sys.executable, "-m", "PyInstaller", str(ROOT / "packaging" / "launcher.py"),
        "--name", NAME, "--windowed", "--onedir", "--noconfirm", "--clean",
        "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build" / "pyinstaller"),
        "--specpath", str(ROOT / "build" / "pyinstaller"),
        "--collect-data", "arcade_designer",
        # Run as a script by the game's own Python, so it must be there as a file.
        "--add-data", f"{PACKAGE / 'preview_worker.py'}{separator}arcade_designer",
        "--osx-bundle-identifier", "nl.arcade-designer.app",
    ]
    for module in EXCLUDE:
        arguments += ["--exclude-module", module]
    for module in QT_EXCLUDE:
        arguments += ["--exclude-module", f"PySide6.{module}"]
    subprocess.run(arguments, check=True, cwd=ROOT)
    return ROOT / "dist" / (f"{NAME}.app" if sys.platform == "darwin" else NAME)


def archive(app: Path) -> Path:
    system = {"darwin": "macOS", "win32": "Windows"}.get(sys.platform, sys.platform)
    machine = platform.machine().lower().replace("x86_64", "x64").replace("amd64", "x64")
    target = ROOT / "dist" / f"Arcade-Designer-{version('arcade-designer')}-{system}-{machine}.zip"
    target.unlink(missing_ok=True)
    if sys.platform == "darwin":
        # ditto keeps the app's symlinks and permissions, which a plain zip would break.
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(app), str(target)], check=True)
    else:
        shutil.make_archive(str(target.with_suffix("")), "zip", app.parent, app.name)
    return target


if __name__ == "__main__":
    app = build()
    print(f"built {app}")
    print(f"zipped {archive(app)}")
