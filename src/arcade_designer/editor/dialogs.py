"""Dialogs for adding game objects, properties, methods and event bindings."""

import keyword
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QSpinBox, QWidget)

from .. import naming
from ..analyzer import Project, Role
from .support import MOUSE_BUTTONS, key_names, qt_key_to_arcade

BASIC_TYPES = ["int", "float", "bool", "str", "list[int]", "list[str]"]
DEFAULT_VALUES = {"int": "0", "float": "0.0", "bool": "False", "str": '""'}


class _Dialog(QDialog):
    """A form with OK/Cancel and a red line for the first problem; OK only works when valid."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.form = QFormLayout(self)
        self.error = QLabel()
        self.error.setStyleSheet("color: #b00020")
        self.error.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

    def finish_layout(self) -> None:
        self.form.addRow(self.error)
        self.form.addRow(self.buttons)
        self.validate()

    def problem(self) -> str | None:
        return None

    def validate(self) -> None:
        message = self.problem()
        self.error.setText(message or "")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(message is None)


class GameObjectDialog(_Dialog):
    def __init__(self, project: Project, parent: QWidget | None = None):
        super().__init__("New game object", parent)
        self.project = project
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Player, Enemy, Ball")
        self.width_box = _spin(100)
        self.height_box = _spin(100)
        self.fill = QCheckBox("Fill the window (match parent)")
        self.fill.setToolTip("As big as the window, in its middle. It keeps filling the window "
                             "when you change the window's size in the designer.")
        self.fill.toggled.connect(self._fill_toggled)
        self.classes = QLabel()
        self.form.addRow("Name", self.name)
        self.form.addRow("", self.fill)
        self.form.addRow("Width (pixels)", self.width_box)
        self.form.addRow("Height (pixels)", self.height_box)
        self.form.addRow(self.classes)
        self.name.textChanged.connect(self.validate)
        self.finish_layout()

    def problem(self) -> str | None:
        name = self.name.text().strip()
        if not name:
            self.classes.setText("")
            return "Give the game object a name."
        module = naming.module_name(name)
        view_module = naming.module_name(naming.view_class_name(name))
        self.classes.setText(f"Creates {name} in {module}.py and {naming.view_class_name(name)} in {view_module}.py")
        error = naming.validate_class_name(name)
        if error:
            return error
        if name in self.project.classes or naming.view_class_name(name) in self.project.classes:
            return f"There is already a class {name}."
        for file in (f"{module}.py", f"{view_module}.py"):
            if (self.project.folder / file).exists():
                return f"{file} already exists."
        return None

    def _fill_toggled(self, on: bool) -> None:
        if on:
            self.width_box.setValue(_window_size(self.project.window.width, 800))
            self.height_box.setValue(_window_size(self.project.window.height, 600))
        self.width_box.setEnabled(not on)
        self.height_box.setEnabled(not on)

    def values(self) -> tuple[str, int, int]:
        return self.name.text().strip(), self.width_box.value(), self.height_box.value()


def _window_size(text: str | None, default: int) -> int:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return default


class PropertyDialog(_Dialog):
    def __init__(self, project: Project, class_name: str, parent: QWidget | None = None):
        super().__init__(f"New property of {class_name}", parent)
        self.project = project
        self.info = project.classes[class_name]
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. score, row, alive")
        self.type = QComboBox()
        self.type.setEditable(True)
        models = sorted(c.name for c in project.by_role(Role.MODEL) if c.name != class_name)
        self.type.addItems(BASIC_TYPES + models + [f"{m} | None" for m in models])
        self.initial = QLineEdit("0")
        self.form.addRow("Name", self.name)
        self.form.addRow("Type", self.type)
        self.form.addRow("Start value", self.initial)
        self.form.addRow(QLabel("Model properties are pure Python: no pixels or colours (rule 1)."))
        self.name.textChanged.connect(self.validate)
        self.initial.textChanged.connect(self.validate)
        self.type.currentTextChanged.connect(self._type_changed)
        self.finish_layout()

    def _type_changed(self, type_: str) -> None:
        type_ = type_.strip()
        if type_ in DEFAULT_VALUES:
            self.initial.setText(DEFAULT_VALUES[type_])
        elif type_.startswith("list["):
            self.initial.setText("[]")
        elif type_.endswith("| None"):
            self.initial.setText("None")
        elif type_ in self.project.classes:
            self.initial.setText(f"{type_}()")
        self.validate()

    def problem(self) -> str | None:
        name = self.name.text().strip()
        if not name:
            return "Give the property a name."
        if not name.isidentifier() or keyword.iskeyword(name):
            return f"{name!r} is not a valid Python name."
        if name in self.info.members or name in self.info.init_assignments:
            return f"{self.info.name} already has {name}."
        if not self.type.currentText().strip():
            return "Choose a type."
        if not self.initial.text().strip():
            return "Give a start value."
        return None

    def values(self) -> tuple[str, str, str]:
        return self.name.text().strip(), self.type.currentText().strip(), self.initial.text().strip()


class MethodDialog(_Dialog):
    def __init__(self, project: Project, class_name: str, parent: QWidget | None = None):
        super().__init__(f"New method of {class_name}", parent)
        self.info = project.classes[class_name]
        self.name = QLineEdit()
        self.params = QLineEdit()
        self.params.setPlaceholderText("e.g. steps: int")
        self.returns = QComboBox()
        self.returns.setEditable(True)
        self.returns.addItems(["", "bool", "int", "float", "str"])
        self.form.addRow("Name", self.name)
        self.form.addRow("Parameters", self.params)
        self.form.addRow("Returns", self.returns)
        self.name.textChanged.connect(self.validate)
        self.finish_layout()

    def problem(self) -> str | None:
        name = self.name.text().strip()
        if not name:
            return "Give the method a name."
        if not name.isidentifier() or keyword.iskeyword(name):
            return f"{name!r} is not a valid Python name."
        if name in self.info.methods:
            return f"{self.info.name} already has {name}()."
        return None

    def values(self) -> tuple[str, str, str | None]:
        return self.name.text().strip(), self.params.text().strip(), self.returns.currentText().strip() or None


EVENTS = {
    "Key pressed": "on_key_press",
    "Key released": "on_key_release",
    "Mouse button pressed": "on_mouse_press",
    "Mouse button released": "on_mouse_release",
    "Mouse moved": "on_mouse_motion",
    "Mouse dragged": "on_mouse_drag",
    "Every frame (on_update)": "on_update",
}
ANY_BUTTON = "(any button)"
KEY_EVENTS = ("on_key_press", "on_key_release")
BUTTON_EVENTS = ("on_mouse_press", "on_mouse_release", "on_mouse_drag")
POSITION_EVENTS = ("on_mouse_press", "on_mouse_release", "on_mouse_motion", "on_mouse_drag")


DEFAULT_TRANSLATION = "model_position"


def translation_methods(project: Project) -> list[str]:
    """Methods of the main view that can translate a mouse position: ``name(self, x, y)``."""
    view = project.classes.get(project.main_view) if project.main_view else None
    if view is None:
        return []
    return [m.name for m in view.methods.values() if len(m.param_names) == 2 and not m.name.startswith("_")]


def model_call_paths(project: Project, depth: int = 2) -> list[str]:
    """Methods the controller can call: ``reset``, ``player.move_left``, ..."""
    paths: list[str] = []
    if project.main_model is None:
        return paths

    def walk(class_name: str, prefix: str, level: int) -> None:
        info = project.classes[class_name]
        paths.extend(prefix + m for m in info.methods if not m.startswith("_"))
        if level >= depth:
            return
        for member in info.members.values():
            names = [n for n in re.findall(r"[A-Za-z_]\w*", member.type)
                     if n in project.classes and project.classes[n].role == Role.MODEL]
            if len(names) == 1 and not member.type.startswith("list"):
                walk(names[0], f"{prefix}{member.name}.", level + 1)

    walk(project.main_model, "", 0)
    return paths


class BindingDialog(_Dialog):
    def __init__(self, project: Project, parent: QWidget | None = None):
        super().__init__("Bind an event", parent)
        self.project = project
        self.event = QComboBox()
        self.event.addItems(list(EVENTS))
        self.key = QComboBox()
        self.key.setEditable(True)
        self.key.addItems(key_names())
        self.capture = QPushButton("Press a key…")
        self.capture.setCheckable(True)
        self.capture.toggled.connect(self._capture_toggled)
        key_row = QWidget()
        row = QHBoxLayout(key_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.key, 1)
        row.addWidget(self.capture)
        self.button = QComboBox()
        self.button.addItems(MOUSE_BUTTONS)
        self.position = QCheckBox("Pass the mouse position, translated by the view")
        self.position.setToolTip("x and y are pixels, which the model never sees (rule 3). "
                                 "A method of the main view turns them into the model's units first.")
        self.translate = QComboBox()
        self.translate.setEditable(True)
        self.translate.addItems(translation_methods(project) or [DEFAULT_TRANSLATION])
        self.translate.setEnabled(False)
        position_row = QWidget()
        row = QHBoxLayout(position_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.position)
        row.addWidget(QLabel(f"with {project.main_view or 'the main view'}."))
        row.addWidget(self.translate, 1)
        self.method = QComboBox()
        self.method.setEditable(True)
        self.method.addItems(model_call_paths(project))
        self.method.setCurrentText("")
        self.method.lineEdit().setPlaceholderText("choose a method, or type a new name")
        self.hint = QLabel()
        self.hint.setWordWrap(True)

        self.form.addRow("When", self.event)
        self.form.addRow("Key", key_row)
        self.form.addRow("Mouse button", self.button)
        self.form.addRow("", position_row)
        self.form.addRow("Call on the model", self.method)
        self.form.addRow(self.hint)
        self.event.currentTextChanged.connect(self._event_changed)
        self.key.currentTextChanged.connect(self.validate)
        self.method.currentTextChanged.connect(self.validate)
        self.position.toggled.connect(self.translate.setEnabled)
        self.position.toggled.connect(self.validate)
        self.translate.currentTextChanged.connect(self.validate)
        self.finish_layout()
        self._event_changed()

    @property
    def handler(self) -> str:
        return EVENTS[self.event.currentText()]

    def _event_changed(self) -> None:
        handler = self.handler
        self.form.setRowVisible(1, handler in KEY_EVENTS)
        self.form.setRowVisible(2, handler in BUTTON_EVENTS)
        self.form.setRowVisible(3, handler in POSITION_EVENTS)
        has_any = self.button.findText(ANY_BUTTON) >= 0
        if handler == "on_mouse_drag" and not has_any:
            self.button.addItem(ANY_BUTTON)
        elif handler != "on_mouse_drag" and has_any:
            self.button.removeItem(self.button.findText(ANY_BUTTON))
        self.validate()

    def _capture_toggled(self, on: bool) -> None:
        self.capture.setText("Press a key now…" if on else "Press a key…")
        if on:
            self.grabKeyboard()
        else:
            self.releaseKeyboard()

    def keyPressEvent(self, event) -> None:
        if self.capture.isChecked():
            name = qt_key_to_arcade(event.key(), event.text())
            if name:
                self.key.setCurrentText(name)
            self.capture.setChecked(False)
            return
        super().keyPressEvent(event)

    def problem(self) -> str | None:
        handler = self.handler
        if handler in KEY_EVENTS and self.key.currentText() not in key_names():
            return f"{self.key.currentText()!r} is not an arcade key."
        path = self.method.currentText().strip()
        if not path:
            return "Choose or type the model method to call."
        parts = path.split(".")
        if not all(p.isidentifier() and not keyword.iskeyword(p) for p in parts):
            return f"{path!r} is not a valid method name."
        translate = self._translate()
        if translate is not None and (not translate.isidentifier() or keyword.iskeyword(translate)):
            return f"{translate!r} is not a valid method name."
        if path in model_call_paths(self.project):
            hint = f"Calls the existing method {path}()."
        elif handler == "on_update":
            hint = (f"Creates {parts[-1]}(self, delta_time: float) -> bool in the model: "
                    "return True when something changed, so the view refreshes.")
        elif translate:
            hint = f"Creates a new method {parts[-1]}(x, y) in the model for you to fill in."
        else:
            hint = f"Creates a new method {parts[-1]}() in the model for you to fill in."
        if translate:
            view = self.project.main_view or "the main view"
            where = ("its existing" if translate in translation_methods(self.project)
                     else "a new")
            hint += (f" The controller first asks {view} to translate the pixels with {where} method "
                     f"{translate}(x, y), and passes the result in the model's units.")
        self.hint.setText(hint)
        return None

    def _translate(self) -> str | None:
        if self.handler in POSITION_EVENTS and self.position.isChecked():
            return self.translate.currentText().strip() or DEFAULT_TRANSLATION
        return None

    def values(self) -> tuple[str, str | None, str, str | None]:
        handler = self.handler
        trigger = None
        if handler in KEY_EVENTS:
            trigger = self.key.currentText()
        elif handler in BUTTON_EVENTS and self.button.currentText() != ANY_BUTTON:
            trigger = self.button.currentText()
        return handler, trigger, self.method.currentText().strip(), self._translate()


def _spin(value: int) -> QSpinBox:
    box = QSpinBox()
    box.setRange(4, 4000)
    box.setValue(value)
    box.setAlignment(Qt.AlignmentFlag.AlignRight)
    return box
