"""Type an expression and leave the field by focusing elsewhere: this used to crash (segfault).

Run by tests/test_editor.py in its own process, so a crash fails the test instead of pytest.
"""

import time, sys
from pathlib import Path
from PySide6.QtWidgets import QApplication
app = QApplication([])
from arcade_designer.scaffold import init_project
from arcade_designer.editor.app import MainWindow
from arcade_designer.editor.expression_field import ExpressionField
from arcade_designer import codewriter as cw
MainWindow.auto_environment = False
folder = Path(sys.argv[1])
init_project(folder)
w = MainWindow(folder); w.show(); w.activateWindow()
w.run_edit(cw.add_game_object, "Circle", x=370, y=340, width=200, height=200)
w.run_edit(cw.add_property, "Circle", "count", "int", "0")
w.run_edit(cw.add_primitive, "CircleView", "circle", (80, 80, 120, 120), fill="red")
for _ in range(40): app.processEvents(); time.sleep(0.05)
w.select(("shape", "circle_view", 0))
for _ in range(10): app.processEvents(); time.sleep(0.02)
field = {f.slot.name: f for f in w.properties.widget().findChildren(ExpressionField)}["radius"]
field.setFocus()
for _ in range(5): app.processEvents()
print("focus in field:", QApplication.focusWidget() is field, flush=True)
field.setText("= self.model.count * 5")
w.canvas.setFocus()  # leave the field: focusOutEvent -> editingFinished -> rebuild
for _ in range(20): app.processEvents(); time.sleep(0.02)
print("survived;", "self.model.count * 5" in (folder / "circle_view.py").read_text(), flush=True)
