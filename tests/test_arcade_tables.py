"""The standalone app has no arcade: the designer keeps its own copies of arcade's names."""

import ast
from pathlib import Path

import pytest

from arcade_designer.arcade_colors import COLORS
from arcade_designer.arcade_keys import KEYS

SOURCE = Path(__file__).parent.parent / "src" / "arcade_designer"


def test_colour_table_matches_arcade():
    color = pytest.importorskip("arcade.color")
    actual = {name: tuple(value) for name in dir(color) if name.isupper()
              and isinstance(value := getattr(color, name), tuple) and len(value) == 4}
    assert COLORS == actual, "arcade's colours changed: regenerate src/arcade_designer/arcade_colors.py"
    assert list(COLORS) == list(actual)  # the same order: the first exact match names a colour


def test_key_table_matches_arcade():
    key = pytest.importorskip("arcade.key")
    actual = tuple(sorted(n for n in dir(key) if n.isupper() and not n.startswith(("MOD_", "MOTION_"))))
    assert KEYS == actual, "arcade's keys changed: regenerate src/arcade_designer/arcade_keys.py"


def test_the_designer_never_imports_arcade():
    """The app is built without arcade and pyglet: importing them fails only in the built app."""
    found = []
    for file in SOURCE.rglob("*.py"):
        if file.name == "preview_worker.py" or "templates" in file.parts:
            continue  # these run inside the game's own Python
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            if any(n.split(".")[0] in ("arcade", "pyglet") for n in names):
                found.append(f"{file.relative_to(SOURCE)}:{node.lineno}")
    assert not found, f"arcade imported in the designer (breaks the built app): {found}"
