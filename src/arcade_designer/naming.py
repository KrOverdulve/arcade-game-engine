"""Naming conventions for generated code.

A game object called ``PlayerCharacter`` produces:

* model class ``PlayerCharacter`` in ``playercharacter.py``
* view class ``PlayerCharacterView`` in ``playercharacterview.py``
* attribute ``player_character`` on ``GameModel``
* local variable ``player_character_view`` in ``GameView.__init__``
"""

import keyword
import re

RESERVED_CLASS_NAMES = frozenset({"GameModel", "GameView", "GameController"})

_CLASS_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")


def validate_class_name(name: str) -> str | None:
    """Return an error message for an invalid game object name, or None when it is fine."""
    if not _CLASS_NAME.match(name):
        return "A name starts with a capital letter and contains only letters and digits, e.g. Player or Enemy2."
    if keyword.iskeyword(name):
        return f"{name} is a Python keyword."
    if name in RESERVED_CLASS_NAMES or name.endswith("View") and name[:-4] in RESERVED_CLASS_NAMES:
        return f"{name} is already used by the designer."
    return None


def module_name(class_name: str) -> str:
    """``PlayerCharacter`` -> ``playercharacter`` (the course style: tellermodel.py, cirkelview.py)."""
    return class_name.lower()


def view_class_name(class_name: str) -> str:
    return f"{class_name}View"


def snake_case(class_name: str) -> str:
    """``PlayerCharacter`` -> ``player_character``, ``Enemy2`` -> ``enemy2``."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", class_name).lower()
