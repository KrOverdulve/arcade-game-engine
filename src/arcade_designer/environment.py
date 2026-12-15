"""The game's own Python environment: ``.venv`` in the game folder, with arcade.

PyCharm uses a virtual environment it finds in the project folder, and the
designer runs previews and games with it too (:func:`scaffold.project_python`),
so both always run the same Python. A new game gets one straight away; creating
it needs the internet for ``pip install`` and takes about half a minute.
"""

import sys
from pathlib import Path

from .scaffold import ARCADE_REQUIREMENT

VENV = ".venv"


def base_python() -> str:
    """The real interpreter behind the designer (not the designer's own virtual environment)."""
    return getattr(sys, "_base_executable", None) or sys.executable


def venv_python(folder: Path) -> Path:
    venv = Path(folder) / VENV
    return venv / "Scripts" / "python.exe" if sys.platform == "win32" else venv / "bin" / "python"


def setup_steps(folder: Path) -> list[tuple[str, str, list[str]]]:
    """(what, program, arguments) for each step: make .venv, then install arcade into it."""
    folder = Path(folder)
    return [
        (f"Creating {VENV} in {folder.name}", base_python(), ["-m", "venv", str(folder / VENV)]),
        (f"Installing {ARCADE_REQUIREMENT} (this needs the internet)", str(venv_python(folder)),
         ["-m", "pip", "install", "--disable-pip-version-check", ARCADE_REQUIREMENT]),
    ]
