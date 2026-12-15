"""The designer's copy of arcade's colour names must match the arcade games use."""

import pytest

from arcade_designer.arcade_colors import COLORS


def test_colour_table_matches_arcade():
    color = pytest.importorskip("arcade.color")
    actual = {name: tuple(value) for name in dir(color) if name.isupper()
              and isinstance(value := getattr(color, name), tuple) and len(value) == 4}
    assert COLORS == actual, "arcade's colours changed: regenerate src/arcade_designer/arcade_colors.py"
    assert list(COLORS) == list(actual)  # the same order: the first exact match names a colour
