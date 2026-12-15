"""The game's own Python environment: ``.venv`` in the game folder, with arcade.

PyCharm uses a virtual environment it finds in the project folder, and the
designer runs previews and games with it too (:func:`scaffold.project_python`),
so both always run the same Python. A new game gets one straight away; creating
it needs the internet for ``pip install`` and takes about half a minute.
"""

import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .processes import NO_WINDOW
from .scaffold import ARCADE_REQUIREMENT

VENV = ".venv"
MIN_VERSION = (3, 10)  # what arcade needs
PREFERRED = ("3.13", "3.12", "3.11", "3.10")
PYTHON_VARIABLE = "ARCADE_DESIGNER_PYTHON"  # a Python to use, when the designer cannot find the right one
NO_PYTHON = ("The designer cannot find Python on this computer. Install Python 3.13 from python.org "
             "(on Windows: tick \"Add python.exe to PATH\"), then start the designer again.")

# The designer as a standalone app (PyInstaller) has no Python of its own that games can use.
FROZEN = bool(getattr(sys, "frozen", False))


def base_python() -> str | None:
    """The Python to make a game's .venv with; None when there is none on this computer."""
    if FROZEN:
        return system_python()
    return getattr(sys, "_base_executable", None) or sys.executable


def designer_python() -> str | None:
    """The Python for a game folder without a venv of its own: the designer's, or (as an app) the computer's."""
    return system_python() if FROZEN else sys.executable


@functools.cache
def system_python() -> str | None:
    """A Python installed on this computer, recent enough for arcade, newest preferred."""
    for candidate in _candidates():
        found = _check(candidate)
        if found:
            return found
    return None


def _candidates() -> list[list[str]]:
    candidates: list[list[str]] = []
    if os.environ.get(PYTHON_VARIABLE):
        candidates.append([os.environ[PYTHON_VARIABLE]])
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        for version in PREFERRED:
            candidates.append(["py", f"-{version}"])
            candidates.append([str(local / "Programs" / "Python" / f"Python{version.replace('.', '')}" / "python.exe")])
        candidates.append(["python"])
        return candidates
    # A Mac app does not get the terminal's PATH, so also look where the installers put Python.
    folders = ["/Library/Frameworks/Python.framework/Versions/{v}/bin", "/opt/homebrew/bin", "/usr/local/bin",
               str(Path.home() / ".pyenv" / "shims"), "/usr/bin"]
    for version in PREFERRED:
        on_path = shutil.which(f"python{version}")
        if on_path:
            candidates.append([on_path])
        candidates.extend([folder.format(v=version) + f"/python{version}"] for folder in folders)
    on_path = shutil.which("python3")
    if on_path and on_path != "/usr/bin/python3":  # Apple's stub asks to install developer tools
        candidates.append([on_path])
    return candidates


def _check(command: list[str]) -> str | None:
    """The interpreter's full path, if it runs and is recent enough."""
    if len(command) == 1 and os.sep in command[0] and not Path(command[0]).is_file():
        return None
    if len(command) == 1 and os.sep not in command[0] and shutil.which(command[0]) is None:
        return None
    if command[0] == "py" and shutil.which("py") is None:
        return None
    try:
        result = subprocess.run([*command, "-c", "import sys; print(sys.version_info >= %r); print(sys.executable)"
                                 % (MIN_VERSION,)], capture_output=True, text=True, timeout=15, **NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = result.stdout.split("\n")
    if result.returncode != 0 or len(lines) < 2 or lines[0].strip() != "True":
        return None
    return lines[1].strip() or None


def venv_python(folder: Path) -> Path:
    venv = Path(folder) / VENV
    return venv / "Scripts" / "python.exe" if sys.platform == "win32" else venv / "bin" / "python"


def setup_steps(folder: Path) -> list[tuple[str, str, list[str]]]:
    """(what, program, arguments) for each step: make .venv, then install arcade into it."""
    folder = Path(folder)
    base = base_python()
    if base is None:
        raise RuntimeError(NO_PYTHON)
    return [
        (f"Creating {VENV} in {folder.name}", base, ["-m", "venv", str(folder / VENV)]),
        (f"Installing {ARCADE_REQUIREMENT} (this needs the internet)", str(venv_python(folder)),
         ["-m", "pip", "install", "--disable-pip-version-check", ARCADE_REQUIREMENT]),
    ]
