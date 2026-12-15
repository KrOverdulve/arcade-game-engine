"""Create the starter project in a folder the student chose."""

import json
import shutil
from datetime import datetime
from importlib import resources
from pathlib import Path
from string import Template

from . import gitrepo

CONFIG_FILE = ".arcade_designer.json"
CONFIG_VERSION = 1
FONT_FILE = "DejaVuSans.ttf"

STARTER_FILES = ("game_model.py", "game_view.py", "game_controller.py")


class ScaffoldError(Exception):
    pass


VENV_FOLDERS = ("venv", ".venv")
ARCADE_REQUIREMENT = "arcade==4.0.0.dev7"


def project_python(folder: Path) -> Path | None:
    """The Python of the game: ``"python"`` in the config file, else the folder's own venv.

    PyCharm makes a virtual environment called venv or .venv in the project folder;
    running the game with that Python means the designer and PyCharm always agree.
    None means: no venv, use the designer's own Python.
    """
    folder = Path(folder)
    try:
        configured = read_config(folder).get("python")
    except (OSError, ValueError):
        configured = None
    if configured:
        return Path(configured)
    for name in VENV_FOLDERS:
        for candidate in (folder / name / "bin" / "python", folder / name / "Scripts" / "python.exe"):
            if candidate.is_file():
                return candidate
    return None


def is_initialized(folder: Path) -> bool:
    return (folder / CONFIG_FILE).is_file()


def read_config(folder: Path) -> dict:
    return json.loads((folder / CONFIG_FILE).read_text(encoding="utf-8"))


def adopt_project(folder: Path) -> Path:
    """Mark a folder with existing code as a designer project, without generating anything."""
    folder = Path(folder)
    if is_initialized(folder):
        raise ScaffoldError(f"{folder} already contains a designer project ({CONFIG_FILE}).")
    config = {"version": CONFIG_VERSION, "created": datetime.now().isoformat(timespec="seconds"), "adopted": True}
    path = folder / CONFIG_FILE
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


def render_template(template_name: str, **values: object) -> str:
    text = resources.files("arcade_designer.templates").joinpath(template_name).read_text(encoding="utf-8")
    return Template(text).substitute(values)


def init_project(
    folder: Path,
    *,
    title: str = "My Game",
    width: int = 800,
    height: int = 600,
    background: str = "WHITE",
) -> list[Path]:
    """Write the starter code, the font and the marker file. Returns the files written.

    Refuses to run twice, and never overwrites a file that already exists.
    """
    folder = Path(folder)
    if is_initialized(folder):
        raise ScaffoldError(f"{folder} already contains a designer project ({CONFIG_FILE}).")
    if '"' in title or "\\" in title:
        raise ScaffoldError("The window title cannot contain \" or \\.")

    existing = [name for name in STARTER_FILES if (folder / name).exists()]
    if existing:
        raise ScaffoldError(f"These files already exist and would be overwritten: {', '.join(existing)}")

    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    values = {"title": title, "width": width, "height": height, "background": background}
    for name in STARTER_FILES:
        path = folder / name
        path.write_text(render_template(f"{name}.tmpl", **values), encoding="utf-8")
        written.append(path)

    assets = folder / "assets"
    assets.mkdir(exist_ok=True)
    data = resources.files("arcade_designer.data")
    for name in (FONT_FILE, "DejaVuSans-LICENSE.txt"):
        target = assets / name
        if not target.exists():
            with resources.as_file(data.joinpath(name)) as source:
                shutil.copyfile(source, target)
            written.append(target)

    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("".join(f"{entry}\n" for entry in gitrepo.IGNORED), encoding="utf-8")
        written.append(ignore)

    config = {
        "version": CONFIG_VERSION,
        "created": datetime.now().isoformat(timespec="seconds"),
        "main": "game_controller.py",
    }
    config_path = folder / CONFIG_FILE
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    written.append(config_path)
    return written
