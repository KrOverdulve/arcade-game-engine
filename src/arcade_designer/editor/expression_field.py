"""A field for one slot of a shape: a plain value, or ``=`` and an expression that reads the model.

    40                          a number (or, for text, the text itself)
    = self.model.count * 5      an expression: the shape follows the model

While typing an expression, a list offers what it may use: the model's properties,
the view's members, the variables of refresh() and a few functions (Ctrl+Space
shows it at any time).
"""

import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QCompleter, QLineEdit

from .. import codewriter as cw
from ..drawing import Slot
from ..view_expressions import Name

_WORD = re.compile(r"[A-Za-z_][\w.]*$")


def slot_text(slot: Slot) -> str:
    """What the field shows: the plain value, or "= expression"."""
    if slot.plain:
        value = slot.value
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return str(value)
    return f"= {slot.code}"


def slot_value(slot: Slot, text: str):
    """The field's text as a value for :func:`codewriter.set_slots`, or None when nothing changed.

    "= ..." is always an expression. Without "=", a number slot takes a number (and
    anything else as an expression); the text slot takes plain text.
    """
    text = text.strip()
    if text == slot_text(slot).strip():
        return None
    if text.startswith("="):
        return cw.Expression(text[1:].strip())
    if slot.name == "text":
        return text
    try:
        number = float(text)
    except ValueError:
        return cw.Expression(text)
    return int(number) if number.is_integer() else number


class ExpressionField(QLineEdit):
    """One slot. Emits ``committed(value)`` when the student finishes a change."""

    committed = Signal(object)

    def __init__(self, slot: Slot, names: list[Name], parent=None):
        super().__init__(slot_text(slot), parent)
        self.slot = slot
        self._committed = slot_text(slot).strip()
        self.setToolTip("A number, or = and an expression that reads the model, such as = self.model.count * 5."
                        if slot.name != "text" else
                        "The text, or = and an expression, such as = str(self.model.score).")
        model = QStandardItemModel(self)
        for name in names:
            insert = name.code[:-1] if name.code.endswith("()") else name.code  # round() -> "round("
            item = QStandardItem(f"{name.code}    {name.type}" if name.type else name.code)
            item.setData(insert, Qt.ItemDataRole.EditRole)
            model.appendRow(item)
        self.completer_ = QCompleter(model, self)
        self.completer_.setWidget(self)
        self.completer_.setCompletionRole(Qt.ItemDataRole.EditRole)
        self.completer_.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer_.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer_.activated[str].connect(self._insert)
        self.textEdited.connect(self._suggest)
        self.editingFinished.connect(self._finish)

    # ------------------------------------------------------------ completion

    def _in_expression(self) -> bool:
        text = self.text().lstrip()
        if text.startswith("="):
            return True
        if self.slot.name == "text":
            return False
        return bool(re.search(r"[A-Za-z_]", text))  # a number slot with a name in it

    def _word(self) -> tuple[int, str]:
        before = self.text()[:self.cursorPosition()]
        match = _WORD.search(before)
        return (match.start(), match.group()) if match else (len(before), "")

    def _suggest(self, _text: str = "", force: bool = False) -> None:
        if not (self._in_expression() or force):
            self.completer_.popup().hide()
            return
        _start, word = self._word()
        if not word and not force:
            self.completer_.popup().hide()
            return
        self.completer_.setCompletionPrefix(word)
        if self.completer_.completionCount() == 0:
            self.completer_.popup().hide()
            return
        self.completer_.complete()

    def _insert(self, completion: str) -> None:
        start, word = self._word()
        text, cursor = self.text(), self.cursorPosition()
        if not text.lstrip().startswith("=") and self.slot.name == "text":
            text, start, cursor = "= " + text, start + 2, cursor + 2  # completing makes the text an expression
        self.setText(text[:start] + completion + text[cursor:])
        self.setCursorPosition(start + len(completion))

    def keyPressEvent(self, event) -> None:
        popup = self.completer_.popup()
        if popup.isVisible() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape,
                                                 Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            event.ignore()  # the completer takes these
            return
        if event.key() == Qt.Key.Key_Space and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._suggest(force=True)
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------ committing

    def _finish(self) -> None:
        self.completer_.popup().hide()
        if self.text().strip() == self._committed:
            return  # Enter and then leaving the field: write it once
        value = slot_value(self.slot, self.text())
        if value is not None:
            self._committed = self.text().strip()
            # After this event: writing the code rebuilds the panel this field is in.
            QTimer.singleShot(0, lambda: self.committed.emit(value))


