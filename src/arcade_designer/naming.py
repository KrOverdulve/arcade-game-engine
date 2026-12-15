"""Naming conventions for generated code.

A game object called ``PlayerCharacter`` produces:

* model class ``PlayerCharacter`` in ``player_character.py``
* view class ``PlayerCharacterView`` in ``player_character_view.py``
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
    if (name in RESERVED_CLASS_NAMES or view_class_name(name) in RESERVED_CLASS_NAMES
            or name.endswith("View") and name[:-4] in RESERVED_CLASS_NAMES):
        return f"{name} is already used by the designer."
    return None


def module_name(class_name: str) -> str:
    """The file of a class, without .py: ``PlayerCharacter`` -> ``player_character``,
    ``PlayerCharacterView`` -> ``player_character_view``."""
    return snake_case(class_name)


def view_class_name(class_name: str) -> str:
    return f"{class_name}View"


def snake_case(class_name: str) -> str:
    """``PlayerCharacter`` -> ``player_character``, ``Enemy2`` -> ``enemy2``."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", class_name).lower()
