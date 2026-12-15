"""Side panels: hierarchy, properties, events and issues.

Panels never change code themselves: they call ``editor.run_edit(operation, ...)``
with an operation from :mod:`arcade_designer.codewriter`, and the editor reloads
everything from the code afterwards.
"""

import re
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import codewriter as cw, view_expressions
from ..analyzer import ClassInfo, Placement, Project, Role, Severity
from ..drawing import Primitive
from .canvas import primitive_mime
from .expression_field import ExpressionField
from .dialogs import MethodDialog, PropertyDialog
from .support import color_expression, parse_color, parse_pil_color, pil_color

if TYPE_CHECKING:
    from .app import MainWindow

# Selection keys, shared by the hierarchy, the canvas and the properties panel.
WINDOW = ("window", None)


def placement_key(placement: Placement) -> tuple[str, str]:
    return ("placement", placement.variable or f"line {placement.line}")


def model_key(class_name: str) -> tuple[str, str]:
    return ("model", class_name)


def shape_key(placement_selection: tuple, index: int) -> tuple:
    """A shape of a game object in the hierarchy: ("shape", variable, index)."""
    return ("shape", placement_selection[1], index)


def shape_label(primitive: Primitive) -> str:
    """``circle  radius = self.model.count * 5``: the kind, and what follows the model."""
    label = primitive.kind
    slots = primitive.slots or {}
    if "text" in slots and slots["text"].plain:
        label += f' "{slots["text"].value}"'
    bound = [f"{name} = {slot.code}" for name, slot in slots.items() if not slot.plain]
    if bound:
        label += "  " + ", ".join(bound)
    elif primitive.color("fill"):
        label += f"  {primitive.color('fill')}"
    return label


def model_class_of(project: Project, placement: Placement) -> ClassInfo | None:
    view = project.classes.get(placement.view_class)
    if view is None or "model" not in view.members:
        return None
    names = [n for n in re.findall(r"[A-Za-z_]\w*", view.members["model"].type) if n in project.classes]
    return project.classes[names[0]] if len(names) == 1 else None


# ====================================================================== hierarchy


class HierarchyPanel(QTreeWidget):
    selected = Signal(object)  # a selection key

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self._keys: dict[tuple, QTreeWidgetItem] = {}
        self._updating = False
        self.itemSelectionChanged.connect(self._on_selection)

    def show_project(self, project: Project) -> None:
        self._updating = True
        self.clear()
        self._keys.clear()

        window = self._add(None, f"Window  ({project.controller or 'no controller'})", WINDOW)
        view = self._add(window, f"{project.main_view or 'no main view'}  (main view)", None)
        for placement in project.placements:
            label = f"{placement.variable or placement.view_class}  ({placement.view_class})"
            item = self._add(view, label + ("" if placement.movable else "  \N{LOCK}"), placement_key(placement))
            if placement.computed:
                item.setToolTip(0, f"Created in a loop or if (line {placement.line}).")
            info = project.classes.get(placement.view_class)
            if placement.variable and info is not None and info.drawing is not None:
                for primitive in info.drawing.primitives:
                    shape = self._add(item, shape_label(primitive), shape_key(placement_key(placement), primitive.index))
                    shape.setToolTip(0, f"{placement.view_class}.refresh(), line {primitive.line}")

        models = self._add(None, "Model", None)
        if project.main_model:
            self._add_model(models, project, project.main_model, set())
        for info in project.by_role(Role.MODEL):
            if model_key(info.name) not in self._keys:
                self._add(models, info.name, model_key(info.name))
        self.expandAll()
        self._updating = False

    def _add_model(self, parent: QTreeWidgetItem, project: Project, name: str, seen: set[str]) -> None:
        item = self._add(parent, name, model_key(name))
        seen = seen | {name}
        for member in project.classes[name].members.values():
            for type_name in re.findall(r"[A-Za-z_]\w*", member.type):
                if type_name in project.classes and type_name not in seen and \
                        project.classes[type_name].role == Role.MODEL:
                    self._add_model(item, project, type_name, seen)

    def _add(self, parent: QTreeWidgetItem | None, text: str, key) -> QTreeWidgetItem:
        item = QTreeWidgetItem([text])
        item.setData(0, Qt.ItemDataRole.UserRole, key)
        if key is None:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            font = QFont(item.font(0))
            font.setBold(True)
            item.setFont(0, font)
        if parent is None:
            self.addTopLevelItem(item)
        else:
            parent.addChild(item)
        if key is not None:
            self._keys.setdefault(key, item)
        return item

    def select_key(self, key) -> None:
        self._updating = True
        self.clearSelection()
        if key and key[0] == "shape" and key not in self._keys:
            key = ("placement", key[1])
        if key in self._keys:
            self._keys[key].setSelected(True)
            self.scrollToItem(self._keys[key])
        self._updating = False

    def _on_selection(self) -> None:
        if self._updating:
            return
        items = self.selectedItems()
        self.selected.emit(items[0].data(0, Qt.ItemDataRole.UserRole) if items else None)


# ====================================================================== properties


SLOT_LABELS = {
    ("circle", "x"): "centre x", ("circle", "y"): "centre y",
    ("line", "x1"): "start x", ("line", "y1"): "start y", ("line", "x2"): "end x", ("line", "y2"): "end y",
}

WINDOW_SWITCH_HELP = {
    "resizable": "The player can make the window bigger or smaller.",
    "fullscreen": "The game fills the whole screen.",
    "center_window": "The window opens in the middle of the screen.",
    "vsync": "Draw in step with the screen, which avoids tearing but limits the frame rate.",
    "antialiasing": "Smooth the edges of shapes.",
    "pixel_perfect": "Leave this off. On high-DPI screens (Retina Macs, scaled Windows laptops) the game is "
                     "drawn at a smaller size in the corner of the window.",
}


class PropertiesPanel(QScrollArea):
    def __init__(self, editor: "MainWindow"):
        super().__init__()
        self.editor = editor
        self.setWidgetResizable(True)
        self.show_nothing()

    def _page(self) -> QVBoxLayout:
        # The old page may hold the field whose event (leaving it, pressing Enter) caused this
        # rebuild: deleting it now would crash inside that event, so Qt deletes it afterwards.
        old = self.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.setWidget(page)
        return layout

    def show_nothing(self) -> None:
        layout = self._page()
        label = QLabel("Select the window, a game object or a model class.")
        label.setWordWrap(True)
        layout.addWidget(label)

    def show_key(self, project: Project, key) -> None:
        if key == WINDOW:
            self.show_window(project)
        elif key and key[0] == "placement":
            placement = next((p for p in project.placements if placement_key(p) == key), None)
            self.show_placement(project, placement) if placement else self.show_nothing()
        elif key and key[0] == "model" and key[1] in project.classes:
            layout = self._page()
            self._model_section(layout, project, project.classes[key[1]])
        else:
            self.show_nothing()

    # ------------------------------------------------------------ window

    def show_window(self, project: Project) -> None:
        layout = self._page()
        layout.addWidget(_title("Window"))
        if project.controller is None:
            layout.addWidget(QLabel("No controller (arcade.Window) found."))
            return
        window = project.window
        form = QFormLayout()
        layout.addLayout(form)

        width = _number_box(window.width)
        height = _number_box(window.height)
        title = QLineEdit(_unquote(window.title) or "")
        title.setEnabled(_unquote(window.title) is not None)
        form.addRow("Width", width)
        form.addRow("Height", height)
        form.addRow("Title", title)
        width.editingFinished.connect(lambda: self._set_window(width=width.value()) if str(width.value()) != window.width else None)
        height.editingFinished.connect(lambda: self._set_window(height=height.value()) if str(height.value()) != window.height else None)
        title.editingFinished.connect(lambda: self._set_window(title=title.text()) if title.text() != _unquote(window.title) else None)

        color = parse_color(window.background)
        swatch = QPushButton(window.background or "choose…")
        if color:
            swatch.setStyleSheet(f"background: {color.name()}; color: {'black' if color.lightness() > 128 else 'white'}")
        swatch.clicked.connect(lambda: self._choose_background(color))
        form.addRow("Background", swatch)

        for name, default in cw.WINDOW_SWITCHES.items():
            code = window.options.get(name)
            box = QCheckBox()
            box.setToolTip(WINDOW_SWITCH_HELP[name])
            if code is None or code in ("True", "False"):
                box.setChecked(default if code is None else code == "True")
                box.toggled.connect(lambda on, name=name: self._set_window(options={name: on}))
            else:  # computed in code, e.g. resizable=RESIZABLE
                box.setEnabled(False)
                box.setToolTip(f"{name}={code} is computed in the code: change it there.")
            form.addRow(name, box)
        for name, value in window.options.items():
            if name not in cw.WINDOW_SWITCHES:
                form.addRow(name, QLabel(value))
        layout.addWidget(_open_button(self.editor, project.classes[project.controller].file, window.line))

    def _set_window(self, **values) -> None:
        self.editor.run_edit(cw.set_window, **values)

    def _choose_background(self, current: QColor | None) -> None:
        color = QColorDialog.getColor(current or QColor("white"), self, "Background colour")
        if color.isValid():
            self._set_window(background=color_expression(color))

    # ------------------------------------------------------------ game object

    def show_placement(self, project: Project, placement: Placement) -> None:
        layout = self._page()
        model = model_class_of(project, placement)
        layout.addWidget(_title(model.name if model else placement.view_class))
        view = project.classes.get(placement.view_class)
        layout.addWidget(QLabel(f"View: {placement.view_class}" + (f"  ({view.file.name})" if view else "")))

        form = QFormLayout()
        layout.addLayout(form)
        boxes = {}
        for name, value in (("x (centre)", placement.center_x), ("y (centre)", placement.center_y),
                            ("width", placement.width), ("height", placement.height)):
            box = _number_box(value)
            editable = placement.movable if name.startswith(("x", "y")) else placement.resizable
            box.setEnabled(editable and _is_int(value))
            if not editable:
                box.setToolTip(f"Computed in code: {value}")
            boxes[name] = box
            form.addRow(name, box)

        def changed() -> None:
            x, y = boxes["x (centre)"].value(), boxes["y (centre)"].value()
            w, h = boxes["width"].value(), boxes["height"].value()
            self.editor.apply_geometry(placement, x, y, w, h)

        for box in boxes.values():
            box.editingFinished.connect(changed)
        if not placement.movable:
            note = QLabel(f"The position is computed in code (line {placement.line}). Change it there.")
            note.setWordWrap(True)
            layout.addWidget(note)
        filling = cw.fills_window(project, placement)
        fill = QPushButton("Fills the window \N{CHECK MARK}" if filling else "Fill the window")
        fill.setToolTip("As big as the window, in its middle (match parent). It keeps filling the window "
                        "when you change the window's size here.")
        fill.setEnabled(placement.movable and placement.resizable and not filling)
        fill.clicked.connect(lambda: self.editor.run_edit(cw.fill_window, placement))
        layout.addWidget(fill)
        if project.main_view:
            layout.addWidget(_open_button(self.editor, project.classes[project.main_view].file, placement.line,
                                          "Show placement in code"))
        if view:
            layout.addWidget(_open_button(self.editor, view.file, view.methods["refresh"].line
                                          if "refresh" in view.methods else view.line, "Open the view's refresh()"))
        remove = QPushButton("Remove game object…")
        remove.setEnabled(model is not None and not placement.computed)
        remove.clicked.connect(lambda: self.editor.remove_game_object(model.name))
        layout.addWidget(remove)

        if view is not None:
            layout.addSpacing(12)
            self._drawing_section(layout, project, view.name)
        if model is not None and model.role == Role.MODEL:
            layout.addSpacing(12)
            self._model_section(layout, project, model)

    # ------------------------------------------------------------ drawing

    def _drawing_section(self, layout: QVBoxLayout, project: Project, view_class: str) -> None:
        layout.addWidget(_title("Drawing"))
        drawing = project.classes[view_class].drawing
        if drawing is None or not drawing.understood:
            note = QLabel(f"The designer does not recognise how {view_class}.refresh() draws. It needs "
                          "image = Image.new(...) or Image.open(...), draw = ImageDraw.Draw(image) and "
                          "self.texture = arcade.Texture(image).")
            note.setWordWrap(True)
            layout.addWidget(note)
            return

        picture = QHBoxLayout()
        picture.addWidget(QLabel(f"Picture: {drawing.image_file}" if drawing.image_file else "Picture: none"), 1)
        choose = QPushButton("Choose…")
        choose.clicked.connect(lambda: self._choose_picture(view_class))
        clear = QPushButton("Remove")
        clear.setEnabled(drawing.image_file is not None)
        clear.clicked.connect(lambda: self.editor.run_edit(cw.clear_image, view_class))
        picture.addWidget(choose)
        picture.addWidget(clear)
        layout.addLayout(picture)
        layout.addWidget(self._background_row(view_class, drawing))

        hint = QLabel("Drag a shape from the Shapes panel onto the sprite. Coordinates are pixels in the "
                      "sprite's image, from its top-left corner (Pillow).")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #555")
        layout.addWidget(hint)

        shapes = QListWidget()
        for primitive in drawing.primitives:
            text = f"{primitive.index + 1}. {primitive.kind}"
            if primitive.text is not None:
                text += f' "{primitive.text}"'
            if primitive.color("fill"):
                text += f"  fill {primitive.color('fill')}"
            if not primitive.editable:
                text += "  \N{LOCK} computed"
            elif any(not slot.plain for slot in primitive.slots.values()):
                text += "  = follows the model"
            item = QListWidgetItem(text)
            item.setToolTip(f"line {primitive.line}")
            shapes.addItem(item)
        shapes.setMaximumHeight(24 * min(max(len(drawing.primitives), 1), 6) + 8)
        selected = self.editor.primitive_index
        if selected is not None and selected < len(drawing.primitives):
            shapes.setCurrentRow(selected)
        shapes.currentRowChanged.connect(lambda row: self.editor.select_primitive(row if row >= 0 else None))
        shapes.itemDoubleClicked.connect(lambda item: self.editor.open_code(
            project.classes[view_class].file, drawing.primitives[shapes.row(item)].line))
        layout.addWidget(shapes)

        if selected is not None and selected < len(drawing.primitives):
            primitive = drawing.primitives[selected]
            remove = QPushButton(f"Delete this {primitive.kind}")
            remove.setToolTip("Removes its line from refresh(). Delete or Backspace on the canvas does the same; "
                              "Undo (Ctrl+Z) brings it back.")
            remove.clicked.connect(lambda: self.editor.remove_primitive(view_class, primitive.index))
            layout.addWidget(remove)
            self._primitive_editor(layout, view_class, primitive)

    def _primitive_editor(self, layout: QVBoxLayout, view_class: str, primitive: Primitive) -> None:
        form = QFormLayout()
        layout.addLayout(form)
        index = primitive.index

        def update(**values) -> None:
            self.editor.run_edit(cw.update_primitive, view_class, index, **values)

        slots = primitive.slots
        if slots is not None:
            names = view_expressions.names(self.editor.project, view_class)
            for name, slot in slots.items():
                field = ExpressionField(slot, names)
                field.committed.connect(lambda value, name=name: self.editor.run_edit(
                    cw.set_slots, view_class, index, {name: value}))
                form.addRow(SLOT_LABELS.get((primitive.kind, name), name), field)
            help_ = QLabel("Type = and an expression to make the shape follow the model, "
                           "such as = self.model.count * 5. Ctrl+Space suggests names.")
            help_.setWordWrap(True)
            help_.setStyleSheet("color: #555")
            form.addRow(help_)
        else:
            form.addRow(QLabel(f"The designer does not understand this {primitive.kind}: "
                               f"change it in the code (line {primitive.line})."))

        options = ["fill"] + ([] if primitive.kind in ("line", "text") else ["outline"])
        for name in options:
            form.addRow(name, self._color_row(primitive, name, update))
        if primitive.kind != "text":
            width = QSpinBox()
            width.setRange(0, 100)
            width.setSpecialValueText("default")
            width.setValue(primitive.width or 0)
            width.setKeyboardTracking(False)
            width.setEnabled("width" not in primitive.options or primitive.width is not None)
            width.editingFinished.connect(
                lambda: update(width=width.value() or None) if (width.value() or None) != primitive.width else None)
            form.addRow("line width", width)


    def _color_row(self, primitive: Primitive, name: str, update) -> QWidget:
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        value = primitive.color(name)
        computed = name in primitive.options and value is None
        color = parse_pil_color(value)
        button = QPushButton(value or ("computed" if computed else "none"))
        button.setEnabled(not computed)
        if color is not None:
            button.setStyleSheet(f"background: {color.name()}; color: {'black' if color.lightness() > 128 else 'white'}")

        def choose() -> None:
            chosen = QColorDialog.getColor(color or QColor("black"), self, name.capitalize())
            if chosen.isValid():
                update(**{name: pil_color(chosen)})

        button.clicked.connect(choose)
        clear = QPushButton("×")
        clear.setFixedWidth(28)
        clear.setToolTip(f"No {name}")
        clear.setEnabled(value is not None)
        clear.clicked.connect(lambda: update(**{name: None}))
        box.addWidget(button, 1)
        box.addWidget(clear)
        return row

    def _background_row(self, view_class: str, drawing) -> QWidget:
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(QLabel("Background:"))
        value = drawing.background
        color = parse_pil_color(value)
        if drawing.image_file is not None:
            text, tip = "the picture", "Remove the picture to give the sprite a background colour."
        elif not drawing.background_editable:
            text, tip = "computed", f"Image.new(..., {drawing.background_code}) is computed in the code: change it there."
        else:
            text, tip = value or "transparent", "The colour the sprite's image starts with, under its shapes."
        button = QPushButton(text)
        button.setToolTip(tip)
        button.setEnabled(drawing.background_editable)
        if color is not None:
            button.setStyleSheet(f"background: {color.name()}; color: {'black' if color.lightness() > 128 else 'white'}")

        def choose() -> None:
            chosen = QColorDialog.getColor(color or QColor("white"), self, "Background colour")
            if chosen.isValid():
                self.editor.run_edit(cw.set_background, view_class, pil_color(chosen))

        button.clicked.connect(choose)
        clear = QPushButton("×")
        clear.setFixedWidth(28)
        clear.setToolTip("Transparent")
        clear.setEnabled(drawing.background_editable and value is not None)
        clear.clicked.connect(lambda: self.editor.run_edit(cw.set_background, view_class, None))
        box.addWidget(button, 1)
        box.addWidget(clear)
        return row

    def _choose_picture(self, view_class: str) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a picture", "",
                                              "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp)")
        if path:
            from pathlib import Path

            self.editor.run_edit(cw.set_image, view_class, Path(path))

    # ------------------------------------------------------------ model

    def _model_section(self, layout: QVBoxLayout, project: Project, info: ClassInfo) -> None:
        layout.addWidget(_title(f"Model: {info.name}"))
        layout.addWidget(QLabel(info.file.name))

        table = QTableWidget(len(info.members), 3)
        table.setHorizontalHeaderLabels(["Property", "Type", "Start value"])
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        for row, member in enumerate(info.members.values()):
            for column, text in enumerate((member.name, member.type, info.init_assignments.get(member.name, ""))):
                cell = QTableWidgetItem(text)
                if column < 2 or member.name not in info.init_assignments:
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, column, cell)
        table.setMinimumHeight(60 + 28 * min(len(info.members), 8))

        def cell_changed(row: int, column: int) -> None:
            if column != 2:
                return
            name = table.item(row, 0).text()
            value = table.item(row, 2).text().strip()
            if value and value != info.init_assignments.get(name):
                self.editor.run_edit(cw.set_initial_value, info.name, name, value)

        table.cellChanged.connect(cell_changed)
        layout.addWidget(table)

        buttons = QHBoxLayout()
        add = QPushButton("Add property…")
        add.clicked.connect(lambda: self._add_property(project, info.name))
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda: self._remove_property(table, info.name))
        buttons.addWidget(add)
        buttons.addWidget(remove)
        layout.addLayout(buttons)

        layout.addWidget(QLabel("Methods"))
        methods = QListWidget()
        for method in info.methods.values():
            if method.name == "__init__":
                continue
            returns = f" -> {method.returns}" if method.returns else ""
            item = QListWidgetItem(f"{method.name}({', '.join(method.params)}){returns}")
            item.setData(Qt.ItemDataRole.UserRole, method.line)
            methods.addItem(item)
        methods.setMaximumHeight(140)
        methods.itemDoubleClicked.connect(
            lambda item: self.editor.open_code(info.file, item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(methods)
        add_method = QPushButton("Add method…")
        add_method.clicked.connect(lambda: self._add_method(project, info.name))
        layout.addWidget(add_method)
        layout.addWidget(_open_button(self.editor, info.file, info.line))

    def _add_property(self, project: Project, class_name: str) -> None:
        dialog = PropertyDialog(project, class_name, self)
        if dialog.exec():
            self.editor.run_edit(cw.add_property, class_name, *dialog.values())

    def _remove_property(self, table: QTableWidget, class_name: str) -> None:
        rows = {index.row() for index in table.selectedIndexes()}
        if len(rows) == 1:
            self.editor.run_edit(cw.remove_property, class_name, table.item(rows.pop(), 0).text())

    def _add_method(self, project: Project, class_name: str) -> None:
        dialog = MethodDialog(project, class_name, self)
        if dialog.exec():
            name, params, returns = dialog.values()
            self.editor.run_edit(cw.add_method, class_name, name, params, returns)


# ====================================================================== events


class EventsPanel(QWidget):
    def __init__(self, editor: "MainWindow"):
        super().__init__()
        self.editor = editor
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Event", "Trigger", "Calls on the model"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._open)
        layout.addWidget(self.table)
        buttons = QHBoxLayout()
        add = QPushButton("Bind event…")
        add.clicked.connect(editor.add_binding)
        remove = QPushButton("Remove binding")
        remove.clicked.connect(self._remove)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.rows: list[tuple[str, str | None, str | None, int, str, str]] = []  # + label, branch kind

    def show_project(self, project: Project) -> None:
        self.rows = []
        for handler in project.handlers.values():
            if handler.name == "on_draw":
                continue
            for branch in handler.branches:
                trigger = branch.key or branch.mouse_button
                label = trigger or (branch.condition if branch.kind != "always" else "(always)")
                if branch.kind == "else":
                    label = "(any other)"
                if branch.kind == "else":
                    trigger = None
                if branch.kind == "always" and not branch.model_calls:
                    continue  # e.g. a refresh after the if-chain: nothing to show
                for call in branch.model_calls or [None]:
                    self.rows.append((handler.name, trigger, call, branch.line, label, branch.kind))
        self.table.setRowCount(len(self.rows))
        for row, (handler, _trigger, call, _line, label, _kind) in enumerate(self.rows):
            for column, text in enumerate((handler, label, f"{call}()" if call else "-")):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self._controller_file = project.classes[project.controller].file if project.controller else None

    def _open(self, row: int, column: int) -> None:
        if self._controller_file:
            self.editor.open_code(self._controller_file, self.rows[row][3])

    def _remove(self) -> None:
        rows = {index.row() for index in self.table.selectedIndexes()}
        if len(rows) != 1:
            return
        handler, trigger, call, _line, _label, kind = self.rows[rows.pop()]
        if call is None:
            return
        if handler == "on_update" or (kind == "always" and handler in ("on_mouse_motion", "on_mouse_drag")):
            self.editor.run_edit(cw.remove_binding, handler, None, call)
        elif trigger is not None:
            self.editor.run_edit(cw.remove_binding, handler, trigger, call)
        else:
            self.editor.show_message("This part of the event handler was written by hand: change it in the code.")


# ====================================================================== issues


class IssuesPanel(QListWidget):
    def __init__(self, editor: "MainWindow"):
        super().__init__()
        self.editor = editor
        self.itemDoubleClicked.connect(self._open)

    def show_issues(self, project: Project, preview_error=None) -> int:
        self.clear()
        entries = []
        if preview_error is not None:
            path = project.folder / preview_error.file if preview_error.file else None
            entries.append(("error", f"Running the code: {preview_error}", path, preview_error.line))
        for issue in project.issues:
            path = issue.file if issue.file.is_file() else None
            entries.append((issue.severity, f"{issue.file.name}:{issue.line}  {issue.message}", path, issue.line))
        colors = {Severity.ERROR: "#b00020", Severity.WARNING: "#8a5a00", Severity.HINT: "#555", "error": "#b00020"}
        for severity, text, path, line in entries:
            item = QListWidgetItem(f"{str(severity).upper():8} {text}")
            item.setForeground(QColor(colors.get(severity, "#000")))
            item.setData(Qt.ItemDataRole.UserRole, (path, line))
            self.addItem(item)
        return sum(1 for e in entries if e[0] in (Severity.ERROR, "error"))

    def _open(self, item: QListWidgetItem) -> None:
        path, line = item.data(Qt.ItemDataRole.UserRole)
        if path is not None:
            self.editor.open_code(path, line)


# ====================================================================== helpers


def _title(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setPointSize(font.pointSize() + 3)
    font.setBold(True)
    label.setFont(font)
    return label


def _is_int(text: str | None) -> bool:
    return text is not None and re.fullmatch(r"-?\d+(\.0*)?", text.strip()) is not None


def _number_box(value: str | None) -> QSpinBox:
    box = QSpinBox()
    box.setRange(-10000, 10000)
    box.setKeyboardTracking(False)
    if value is not None and re.fullmatch(r"-?\d+(\.\d*)?", value.strip()):
        box.setValue(round(float(value)))
    else:
        box.setEnabled(False)
        box.setSpecialValueText(value or "?")
        box.setMinimum(box.value())
    return box


def _unquote(text: str | None) -> str | None:
    if text and len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return None


def _open_button(editor: "MainWindow", path, line: int, text: str = "Open in PyCharm") -> QPushButton:
    button = QPushButton(text)
    button.clicked.connect(lambda: editor.open_code(path, line))
    return button


# ====================================================================== shapes palette


SHAPES = [("Rectangle", "rectangle"), ("Ellipse", "ellipse"), ("Circle", "circle"), ("Line", "line"),
          ("Text", "text")]


class ShapesPalette(QListWidget):
    """Shapes to drag onto a sprite; double-click adds one to the selected sprite."""

    def __init__(self, editor: "MainWindow"):
        super().__init__()
        self.editor = editor
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        for label, kind in SHAPES:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, kind)
            item.setToolTip(f"Drag onto a sprite to draw a {kind} with ImageDraw.{kind}()")
            self.addItem(item)
        self.itemDoubleClicked.connect(lambda item: editor.add_primitive_to_selection(
            item.data(Qt.ItemDataRole.UserRole)))

    def mimeData(self, items):
        return primitive_mime(items[0].data(Qt.ItemDataRole.UserRole))
