"""Small helpers for the editor: colours, key names and opening files in PyCharm."""

import ast
import glob
import os
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices


# ---------------------------------------------------------------- colours


@cache
def arcade_colors() -> dict[str, tuple[int, int, int, int]]:
    import arcade.color

    return {name: tuple(value) for name in dir(arcade.color) if name.isupper()
            and isinstance(value := getattr(arcade.color, name), tuple) and len(value) == 4}


def parse_color(expression: str | None) -> QColor | None:
    """``arcade.color.YELLOW`` or ``(255, 255, 0)`` -> QColor; None when the designer cannot tell."""
    if not expression:
        return None
    expression = expression.strip()
    if expression.startswith("arcade.color."):
        value = arcade_colors().get(expression.removeprefix("arcade.color."))
        return QColor(*value) if value else None
    try:
        value = ast.literal_eval(expression)
    except (ValueError, SyntaxError):
        return None
    if isinstance(value, tuple) and len(value) in (3, 4) and all(isinstance(v, int) and 0 <= v <= 255 for v in value):
        return QColor(*value)
    return None


def color_expression(color: QColor) -> str:
    """The most readable code for a colour: an arcade.color name when one matches exactly."""
    rgba = (color.red(), color.green(), color.blue(), color.alpha())
    for name, value in arcade_colors().items():
        if value == rgba:
            return f"arcade.color.{name}"
    if color.alpha() == 255:
        return f"({rgba[0]}, {rgba[1]}, {rgba[2]})"
    return str(rgba)


@cache
def _pil_names() -> dict[tuple[int, int, int], str]:
    from PIL import ImageColor

    names: dict[tuple[int, int, int], str] = {}
    for name in sorted(ImageColor.colormap, key=lambda n: (len(n), n)):  # prefer short names: "red"
        rgb = ImageColor.getrgb(name)[:3]
        names.setdefault(rgb, name)
    return names


def pil_color(color: QColor) -> str:
    """A Pillow colour string: a name when one matches exactly ("red"), else "#rrggbb"."""
    rgb = (color.red(), color.green(), color.blue())
    return _pil_names().get(rgb, color.name())


def parse_pil_color(value: str | None) -> QColor | None:
    if not value:
        return None
    from PIL import ImageColor

    try:
        return QColor(*ImageColor.getrgb(value)[:3])
    except ValueError:
        return None


# ---------------------------------------------------------------- keys


COMMON_KEYS = (
    ["LEFT", "RIGHT", "UP", "DOWN", "SPACE", "ENTER", "ESCAPE", "TAB", "BACKSPACE", "DELETE"]
    + [chr(c) for c in range(ord("A"), ord("Z") + 1)]
    + [f"KEY_{n}" for n in range(10)]
    + [f"F{n}" for n in range(1, 13)]
)
MOUSE_BUTTONS = ["MOUSE_BUTTON_LEFT", "MOUSE_BUTTON_RIGHT", "MOUSE_BUTTON_MIDDLE"]


@cache
def key_names() -> list[str]:
    import arcade.key

    available = {name for name in dir(arcade.key) if name.isupper() and not name.startswith(("MOD_", "MOTION_"))}
    common = [k for k in COMMON_KEYS if k in available]
    return common + sorted(available - set(common))


def qt_key_to_arcade(key: int, text: str) -> str | None:
    """Translate a key the student presses in the binding dialog to an arcade.key name."""
    from PySide6.QtCore import Qt

    special = {
        Qt.Key.Key_Left: "LEFT", Qt.Key.Key_Right: "RIGHT", Qt.Key.Key_Up: "UP", Qt.Key.Key_Down: "DOWN",
        Qt.Key.Key_Space: "SPACE", Qt.Key.Key_Return: "ENTER", Qt.Key.Key_Enter: "ENTER",
        Qt.Key.Key_Escape: "ESCAPE", Qt.Key.Key_Tab: "TAB", Qt.Key.Key_Backspace: "BACKSPACE",
        Qt.Key.Key_Delete: "DELETE", Qt.Key.Key_Shift: "LSHIFT", Qt.Key.Key_Control: "LCTRL",
        Qt.Key.Key_Alt: "LALT",
    }
    if key in special:
        return special[key]
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
        return f"F{key - Qt.Key.Key_F1 + 1}"
    if text and text.isascii() and text.isalpha():
        return text.upper()
    if text and text.isdigit():
        return f"KEY_{text}"
    return None


# ---------------------------------------------------------------- opening code


def find_pycharm() -> list[str] | None:
    """The command that starts PyCharm, or None when it cannot be found."""
    for name in ("pycharm", "charm", "pycharm64"):
        if path := shutil.which(name):
            return [path]
    if sys.platform == "darwin":
        apps = sorted(glob.glob("/Applications/PyCharm*.app") + glob.glob(os.path.expanduser("~/Applications/PyCharm*.app")))
        if apps:
            return ["open", "-na", apps[-1], "--args"]
    if sys.platform == "win32":
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")]
        for root in roots:
            found = sorted(glob.glob(os.path.join(root, "JetBrains", "PyCharm*", "bin", "pycharm64.exe"))
                           + glob.glob(os.path.join(root, "Programs", "PyCharm*", "bin", "pycharm64.exe")))
            if found:
                return [found[-1]]
    return None


def pycharm_arguments(project: Path, path: Path | None = None, line: int | None = None) -> list[str]:
    """PyCharm's arguments to open ``project`` as a project, then ``path`` at ``line`` inside it.

    PyCharm opens a folder as a project (and creates its .idea the first time); a file
    given after it opens in that project's window, not in whatever project is in front.
    """
    arguments = [str(project)]
    if path is not None and Path(path) != Path(project):
        arguments += (["--line", str(line)] if line else []) + [str(path)]
    return arguments


def open_in_editor(project: Path, path: Path | None = None, line: int | None = None) -> None:
    """Open the game's folder as a PyCharm project, and a file of it at a line.

    Without PyCharm the file (or the folder) opens in the system's default application.
    """
    command = find_pycharm()
    if command:
        subprocess.Popen([*command, *pycharm_arguments(project, path, line)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path or project)))
