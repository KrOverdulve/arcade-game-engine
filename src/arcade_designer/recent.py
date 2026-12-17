"""The game folders the designer opened recently, newest first, kept between sessions.

They are stored in a small JSON file in the user's settings folder (``ARCADE_DESIGNER_SETTINGS``
points elsewhere, which the tests use).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MAX_RECENT = 10
SETTINGS_VARIABLE = "ARCADE_DESIGNER_SETTINGS"


def settings_folder() -> Path:
    if os.environ.get(SETTINGS_VARIABLE):
        return Path(os.environ[SETTINGS_VARIABLE])
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Arcade Designer"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Arcade Designer"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "arcade-designer"


def _file() -> Path:
    return settings_folder() / "recent.json"


def _save(folders: list[Path]) -> None:
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        _file().write_text(json.dumps([str(f) for f in folders], indent=2), encoding="utf-8")
    except OSError:
        pass  # not remembering is no reason to stop the student


def recent_folders() -> list[Path]:
    """The remembered folders that still exist, newest first."""
    try:
        names = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(names, list):
        return []
    return [Path(n) for n in names if isinstance(n, str) and Path(n).is_dir()][:MAX_RECENT]


def last_folder() -> Path | None:
    folders = recent_folders()
    return folders[0] if folders else None


def remember(folder: Path) -> None:
    folder = Path(folder).resolve()
    _save([folder] + [f for f in recent_folders() if f != folder][:MAX_RECENT - 1])


def forget(folder: Path | None = None) -> None:
    """Forget one folder, or all of them."""
    _save([] if folder is None else [f for f in recent_folders() if f != Path(folder).resolve()])
