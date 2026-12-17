"""Smoke tests for the editor, offscreen: the whole loop from click to code and back."""

import os
import shutil
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox, QTableWidget  # noqa: E402

from arcade_designer.editor.app import MainWindow  # noqa: E402
from arcade_designer.editor.canvas import SpriteItem  # noqa: E402
from arcade_designer.editor.dialogs import BindingDialog, model_call_paths  # noqa: E402
from arcade_designer import codewriter as cw  # noqa: E402
from arcade_designer.scaffold import CONFIG_FILE, init_project  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def wait_for_preview(window: MainWindow, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if window._shown == window.generation:
            return
        time.sleep(0.02)
    raise TimeoutError("preview did not finish")


@pytest.fixture(autouse=True)
def track_shown(monkeypatch):
    original = MainWindow._preview_finished

    def finished(self, generation, preview):
        original(self, generation, preview)
        if generation == self.generation:
            self._shown = generation

    monkeypatch.setattr(MainWindow, "_preview_finished", finished)
    monkeypatch.setattr(MainWindow, "_shown", -1, raising=False)
    monkeypatch.setattr(MainWindow, "auto_environment", False)


def wait_until(condition, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("the condition did not come true")
        QApplication.processEvents()
        time.sleep(0.02)


def sprite_items(window: MainWindow) -> list[SpriteItem]:
    return sorted((i for i in window.canvas.scene().items() if isinstance(i, SpriteItem)), key=lambda i: i.zValue())


def answer(monkeypatch, button):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: button)


def test_new_folder_asks_and_generates_starter_code(qapp, tmp_path, monkeypatch):
    answer(monkeypatch, QMessageBox.StandardButton.Yes)
    for key, value in {"GIT_AUTHOR_NAME": "Student", "GIT_AUTHOR_EMAIL": "s@example.com",
                       "GIT_COMMITTER_NAME": "Student", "GIT_COMMITTER_EMAIL": "s@example.com",
                       "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(key, value)
    window = MainWindow(tmp_path / "space_race")
    (tmp_path / "space_race").mkdir(exist_ok=True)
    assert window.open_folder(tmp_path / "space_race")
    assert (tmp_path / "space_race" / CONFIG_FILE).exists()
    assert window.project.window.title == '"Space Race"'
    # A new game is a git repository with a first commit; .venv will never be committed.
    from arcade_designer import gitrepo
    game = tmp_path / "space_race"
    assert gitrepo.is_repository(game) and not gitrepo.has_changes(game)
    assert ".venv/" in (game / ".gitignore").read_text()
    assert "Start of the game" in gitrepo.run(game, "log", "--oneline")
    assert not window.git_init_action.isVisible() and not window.commit_action.isVisible()
    wait_for_preview(window)
    assert window.preview_error is None
    window.close()


def test_declining_changes_nothing(qapp, tmp_path, monkeypatch):
    answer(monkeypatch, QMessageBox.StandardButton.No)
    window = MainWindow()
    assert not window.open_folder(tmp_path)
    assert list(tmp_path.iterdir()) == []
    window.close()


def test_existing_code_is_adopted_once(qapp, tmp_path, monkeypatch):
    shutil.copytree(FIXTURES / "teller_spritelist", tmp_path / "t")
    answer(monkeypatch, QMessageBox.StandardButton.Yes)
    window = MainWindow(tmp_path / "t")
    wait_for_preview(window)
    assert [i.sprite.class_name for i in sprite_items(window)] == ["CirkelView", "DotsView"]
    assert (tmp_path / "t" / CONFIG_FILE).exists()
    window.close()

    answer(monkeypatch, None)  # asking again would return None and fail the open
    window = MainWindow(tmp_path / "t")
    assert window.project is not None
    window.close()


def test_drag_writes_code_and_reloads(qapp, tmp_path):
    init_project(tmp_path)
    window = MainWindow(tmp_path)
    assert window.run_edit(cw.add_game_object, "Ball", x=400, y=300, width=40, height=40)
    wait_for_preview(window)
    [item] = sprite_items(window)
    assert item.movable and item.resizable

    # What the canvas reports when the student drops the ball elsewhere and makes it bigger.
    window.apply_geometry(item.placement, 120, 90, 60, 60)
    wait_for_preview(window)
    text = (tmp_path / "game_view.py").read_text()
    assert "ball_view = BallView(self.model.ball, 60, 60)" in text
    assert "ball_view.center_x = 120\n        ball_view.center_y = 90" in text
    [item] = sprite_items(window)
    assert (item.sprite.center_x, item.sprite.center_y, item.sprite.width) == (120, 90, 60)
    window.close()


def test_scene_coordinates_flip_y(qapp, tmp_path):
    init_project(tmp_path, width=800, height=600)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Ball", x=100, y=50, width=20, height=20)
    wait_for_preview(window)
    [item] = sprite_items(window)
    assert (item.pos().x(), item.pos().y()) == (90, 540)  # top-left in Qt: 600 - 50 - 10
    assert item.center() == (100, 50)
    window.close()


def test_errors_keep_last_picture_and_show_banner(qapp, tmp_path):
    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Ball", x=100, y=100)
    wait_for_preview(window)
    model = tmp_path / "ball.py"
    model.write_text(model.read_text().replace("pass", "raise ValueError('oops')"))
    window.reload()
    wait_for_preview(window)
    assert window.preview_error is not None and window.preview_error.file == "ball.py"
    assert not window.banner.isHidden()
    assert len(sprite_items(window)) == 1  # the last picture that worked
    assert window.issues.item(0).text().startswith("ERROR")
    window.close()


def test_edit_errors_are_shown_not_raised(qapp, tmp_path, monkeypatch):
    shutil.copytree(FIXTURES / "cirkel_teller", tmp_path / "c")
    (tmp_path / "c" / CONFIG_FILE).write_text("{}")
    messages = []
    monkeypatch.setattr(MainWindow, "show_message", lambda self, text: messages.append(text))
    window = MainWindow(tmp_path / "c")
    assert window.run_edit(cw.move_subview, window.project.placements[0], 1, 1) is None
    assert "computed" in messages[0]
    window.close()


def test_binding_dialog(qapp, tmp_path):
    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Player", x=10, y=10)
    window.run_edit(cw.add_method, "Player", "jump")
    assert model_call_paths(window.project) == ["player.jump"]

    dialog = BindingDialog(window.project)
    dialog.event.setCurrentText("Key pressed")
    dialog.key.setCurrentText("SPACE")
    dialog.method.setCurrentText("player.jump")
    assert dialog.problem() is None and "existing" in dialog.hint.text()
    assert dialog.values() == ("on_key_press", "SPACE", "player.jump", None)
    dialog.key.setCurrentText("NOPE")
    assert "not an arcade key" in dialog.problem()

    dialog.event.setCurrentText("Every frame (on_update)")
    dialog.method.setCurrentText("tick")
    assert dialog.problem() is None and "delta_time" in dialog.hint.text()
    assert dialog.values() == ("on_update", None, "tick", None)

    dialog.event.setCurrentText("Mouse dragged")
    dialog.button.setCurrentText("(any button)")
    dialog.position.setChecked(True)
    dialog.method.setCurrentText("player.drag_to")
    assert "drag_to(x, y)" in dialog.hint.text() and "model_position(x, y)" in dialog.hint.text()
    assert dialog.values() == ("on_mouse_drag", None, "player.drag_to", "model_position")
    window.run_edit(cw.add_binding, *dialog.values())
    assert "model_x, model_y = self.my_view.model_position(x, y)" in (tmp_path / "game_controller.py").read_text()
    dialog.event.setCurrentText("Key pressed")
    assert dialog.button.findText("(any button)") == -1

    window.run_edit(cw.add_binding, "on_key_press", "SPACE", "player.jump")
    rows = {window.events.table.item(r, 1).text() for r in range(window.events.table.rowCount())}
    assert "SPACE" in rows
    window.close()


def test_hierarchy_and_properties(qapp, tmp_path):
    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Player", x=10, y=10)
    window.run_edit(cw.add_property, "Player", "lives", "int", "3")
    texts = []

    def walk(item, depth=0):
        texts.append("  " * depth + item.text(0))
        for i in range(item.childCount()):
            walk(item.child(i), depth + 1)

    for i in range(window.hierarchy.topLevelItemCount()):
        walk(window.hierarchy.topLevelItem(i))
    assert texts == ["Window  (GameController)", "  GameView  (main view)", "    player_view  (PlayerView)",
                     "Model", "  GameModel", "    Player"]

    window.select(("placement", "player_view"))
    table = window.properties.widget().findChild(QTableWidget)
    assert table.item(0, 0).text() == "lives" and table.item(0, 2).text() == "3"
    table.item(0, 2).setText("5")  # editing the start value writes the code
    assert "self.lives = 5" in (tmp_path / "player.py").read_text()
    window.close()


def test_drop_shape_on_sprite_and_edit_it(qapp, tmp_path):
    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Ship", x=400, y=300, width=100, height=80)
    wait_for_preview(window)
    [item] = sprite_items(window)

    # What the canvas reports when a rectangle is dropped at (30, 40) in the ship's image.
    window.drop_primitive(item.placement, "rectangle", 30, 40)
    wait_for_preview(window)
    assert 'draw.rectangle((10, 20, 50, 60), fill="royalblue")' in (tmp_path / "ship_view.py").read_text()
    assert window.selection == ("placement", "ship_view") and window.primitive_index == 0
    [item] = sprite_items(window)
    assert item.primitive_bounds == [(10, 20, 50, 60)] and item.highlighted == 0
    assert item.to_image(item.mapFromScene(item.mapToScene(30, 40))) == (30, 40)

    # The picture really contains the rectangle now.
    from PIL import Image
    assert Image.open(item.sprite.image).getpixel((30, 40))[:3] == (65, 105, 225)

    window.add_primitive_to_selection("text")
    assert window.project.classes["ShipView"].drawing.primitives[1].bounds == (50, 40, 50, 40)
    window.remove_primitive("ShipView", 0)
    assert [p.kind for p in window.project.classes["ShipView"].drawing.primitives] == ["text"]
    window.close()


def _mouse(window: MainWindow, kind, point, modifiers=None) -> None:
    """Send a real mouse event to the canvas's viewport at ``point``."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent

    view = window.canvas
    button = Qt.MouseButton.LeftButton
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    event = QMouseEvent(kind, point, view.viewport().mapToGlobal(point), button, buttons,
                        modifiers or Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(view.viewport(), event)
    QApplication.processEvents()


def _at(window: MainWindow, item: SpriteItem, x: float, y: float):
    """(x, y) in the item's image, as a viewport point."""
    from PySide6.QtCore import QPointF

    return QPointF(window.canvas.mapFromScene(item.mapToScene(item.to_item(x, y))))


def _click(window, item, x, y):
    from PySide6.QtCore import QEvent

    _mouse(window, QEvent.Type.MouseButtonPress, _at(window, item, x, y))
    _mouse(window, QEvent.Type.MouseButtonRelease, _at(window, item, x, y))


def _drag(window, item, start, end, modifiers=None):
    from PySide6.QtCore import QEvent

    # Every point is computed before the drag starts: the item may move under the mouse.
    points = [_at(window, item, start[0] + (end[0] - start[0]) * t / 4, start[1] + (end[1] - start[1]) * t / 4)
              for t in range(5)]
    _mouse(window, QEvent.Type.MouseButtonPress, points[0], modifiers)
    for point in points[1:]:
        _mouse(window, QEvent.Type.MouseMove, point, modifiers)
    _mouse(window, QEvent.Type.MouseButtonRelease, points[-1], modifiers)


def test_drag_shapes_on_the_canvas(qapp, tmp_path):
    from PySide6.QtCore import Qt

    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.resize(1000, 800)
    window.show()
    window.run_edit(cw.add_game_object, "Ship", x=400, y=300, width=100, height=80)
    window.run_edit(cw.add_primitive, "ShipView", "rectangle", (0, 0, 100, 80), fill="gray")  # background
    window.run_edit(cw.add_primitive, "ShipView", "rectangle", (10, 20, 50, 60), fill="royalblue")
    wait_for_preview(window)
    [item] = sprite_items(window)
    window.canvas.fitInView(item, Qt.AspectRatioMode.KeepAspectRatio)

    # The first click selects the sprite; nothing moves.
    _click(window, item, 30, 40)
    assert window.selection == ("placement", "ship_view")
    [item] = sprite_items(window)

    # Dragging the small rectangle moves it (snapped to 5), not the sprite or the background.
    _drag(window, item, (30, 40), (52, 47))
    wait_for_preview(window)
    code = (tmp_path / "ship_view.py").read_text()
    assert 'draw.rectangle((30, 25, 70, 65), fill="royalblue")' in code
    assert 'draw.rectangle((0, 0, 100, 80), fill="gray")' in code
    assert window.primitive_index == 1
    assert "ship_view.center_x = 400" in (tmp_path / "game_view.py").read_text()

    # Dragging its bottom-right handle resizes it.
    [item] = sprite_items(window)
    _drag(window, item, (70, 65), (90, 75))
    wait_for_preview(window)
    assert 'draw.rectangle((30, 25, 90, 75), fill="royalblue")' in (tmp_path / "ship_view.py").read_text()

    # Shift-drag still moves the whole sprite.
    [item] = sprite_items(window)
    _drag(window, item, (50, 50), (70, 50), Qt.KeyboardModifier.ShiftModifier)
    wait_for_preview(window)
    assert "ship_view.center_x = 420" in (tmp_path / "game_view.py").read_text()
    window.close()


def test_window_switches_are_checkboxes(qapp, tmp_path):
    from PySide6.QtWidgets import QCheckBox

    init_project(tmp_path)
    window = MainWindow(tmp_path)
    from arcade_designer.editor.panels import WINDOW, WINDOW_SWITCH_HELP
    window.select(WINDOW)
    boxes = {b.toolTip(): b for b in window.properties.widget().findChildren(QCheckBox)}
    resizable = boxes[WINDOW_SWITCH_HELP["resizable"]]
    assert resizable.isChecked() and resizable.isEnabled()
    assert boxes[WINDOW_SWITCH_HELP["antialiasing"]].isChecked()  # arcade's default
    resizable.setChecked(False)
    assert "resizable" not in (tmp_path / "game_controller.py").read_text()
    window.close()


def test_shape_follows_the_model_with_autocomplete(qapp, tmp_path):
    from arcade_designer.editor.expression_field import ExpressionField

    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Counter", x=400, y=300, width=100, height=100)
    window.run_edit(cw.add_property, "Counter", "count", "int", "4")
    window.run_edit(cw.add_primitive, "CounterView", "circle", (30, 30, 70, 70), fill="red")
    wait_for_preview(window)
    window.select(("placement", "counter_view"))
    window.select_primitive(0)
    qapp.processEvents()

    fields = {f.slot.name: f for f in window.properties.widget().findChildren(ExpressionField)}
    assert [fields[n].text() for n in ("x", "y", "radius")] == ["50", "50", "20"]

    # Typing part of a name offers the model's properties; choosing one completes it.
    radius = fields["radius"]
    radius.setText("= cou")
    radius.setCursorPosition(len(radius.text()))
    radius._suggest()
    assert radius.completer_.completionCount() >= 1
    assert radius.completer_.currentCompletion() == "self.model.count"
    radius._insert("self.model.count")
    assert radius.text() == "= self.model.count"
    radius.setText("= self.model.count * 5")
    radius.editingFinished.emit()
    qapp.processEvents()  # the field writes the code just after its own event
    wait_for_preview(window)
    assert 'draw.circle((50, 50), self.model.count * 5, fill="red")' in (tmp_path / "counter_view.py").read_text()

    # The outline follows what was really drawn: radius 4 * 5 = 20 around (50, 50).
    [item] = sprite_items(window)
    assert item.primitive_bounds == [(30, 30, 70, 70)]

    # A mistake is explained, and nothing is written.
    messages = []
    window.show_message = messages.append
    fields = {f.slot.name: f for f in window.properties.widget().findChildren(ExpressionField)}
    assert fields["radius"].text() == "= self.model.count * 5"
    fields["radius"].setText("= self.model.lives")
    fields["radius"].editingFinished.emit()
    qapp.processEvents()
    assert messages and "Counter has no property lives" in messages[0]
    window.close()


def test_a_shape_of_size_zero_can_be_found(qapp, tmp_path):
    """count starts at 0, so radius = count * 5 draws nothing; the designer still shows and lists it."""
    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Circle", x=400, y=300, width=380, height=340)
    window.run_edit(cw.add_property, "Circle", "count", "int", "0")
    window.run_edit(cw.add_primitive, "CircleView", "circle", (185, 135, 225, 175), fill="red")
    window.run_edit(cw.set_slots, "CircleView", 0, {"radius": cw.Expression("self.model.count * 5")})
    wait_for_preview(window)

    # The hierarchy lists the shape under its game object; clicking it selects both.
    labels = {window.hierarchy._keys[k].text(0): k for k in window.hierarchy._keys}
    assert "circle  radius = self.model.count * 5" in labels
    window.select(labels["circle  radius = self.model.count * 5"])
    assert window.selection == ("placement", "circle_view") and window.primitive_index == 0
    assert window.hierarchy.selectedItems()[0].text(0) == "circle  radius = self.model.count * 5"

    # On the canvas it is drawn with size 0, but has a marker that can be clicked.
    [item] = sprite_items(window)
    assert item.primitive_bounds == [(205, 155, 205, 155)] and item._empty(0)
    rect = item._display_rect(0)
    assert rect.width() >= 14 and rect.height() >= 14
    assert item.shape_at(rect.center()) == 0
    window.close()


def _scene_drag(window, start, end):
    """Drag with the mouse between two scene points (computed before the drag starts)."""
    from PySide6.QtCore import QEvent, QPointF

    view = window.canvas
    points = [QPointF(view.mapFromScene(QPointF(start[0] + (end[0] - start[0]) * t / 4,
                                                start[1] + (end[1] - start[1]) * t / 4))) for t in range(5)]
    _mouse(window, QEvent.Type.MouseButtonPress, points[0])
    for point in points[1:]:
        _mouse(window, QEvent.Type.MouseMove, point)
    _mouse(window, QEvent.Type.MouseButtonRelease, points[-1])


def test_dragging_snaps_to_the_parent_border(qapp, tmp_path):
    from PySide6.QtCore import Qt

    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.resize(1000, 800)
    window.show()
    window.snap_action.setChecked(False)  # no grid: the border still catches the edges
    window._toggle_snap(False)
    window.run_edit(cw.add_game_object, "Ship", x=400, y=300, width=100, height=80)
    window.run_edit(cw.add_primitive, "ShipView", "rectangle", (10, 20, 50, 60), fill="royalblue")
    wait_for_preview(window)
    [item] = sprite_items(window)
    window.canvas.fitInView(item, Qt.AspectRatioMode.KeepAspectRatio)
    _click(window, item, 30, 40)
    [item] = sprite_items(window)
    reach = window.canvas.reach() / item.image_scale()[0]  # in image pixels
    assert 0.5 < reach < 5

    # Moved until its left side is almost at the sprite's left border: it lands on it.
    _drag(window, item, (30, 40), (30 - 10 + reach / 2, 40))
    wait_for_preview(window)
    assert 'draw.rectangle((0, 20, 40, 60), fill="royalblue")' in (tmp_path / "ship_view.py").read_text()

    # Its corner dragged close to the sprite's corner: exactly the sprite's size.
    [item] = sprite_items(window)
    _drag(window, item, (40, 60), (100 - reach / 2, 80 - reach / 2))
    wait_for_preview(window)
    assert 'draw.rectangle((0, 20, 100, 80), fill="royalblue")' in (tmp_path / "ship_view.py").read_text()

    # A sprite resized close to the window's border reaches exactly to it.
    window.canvas.zoom_to_fit()
    window.select(None)
    [item] = sprite_items(window)
    _scene_drag(window, (400, 300), (400, 300))  # select the sprite
    [item] = sprite_items(window)
    corner = item.mapToScene(item.item_width, item.item_height)
    near = window.canvas.reach() / 2
    _scene_drag(window, (corner.x() - 1, corner.y() - 1), (800 - near, corner.y() - 1))
    wait_for_preview(window)
    view = (tmp_path / "game_view.py").read_text()
    assert "ShipView(self.model.ship, 450, 80)" in view  # 350 + 450 = 800, the window's width
    window.close()


def test_leaving_an_expression_field_does_not_crash(tmp_path):
    """Leaving the field rebuilds the panel the field is in; Qt must not delete it mid-event."""
    import subprocess
    import sys

    script = Path(__file__).parent / "scripts" / "leave_expression_field.py"
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run([sys.executable, str(script), str(tmp_path)], capture_output=True, text=True,
                            env=environment, timeout=60)
    assert result.returncode == 0, result.stderr[-2000:]
    assert "survived; True" in result.stdout


def test_new_game_object_can_fill_the_window(qapp, tmp_path):
    from arcade_designer.editor.dialogs import GameObjectDialog

    init_project(tmp_path, width=640, height=480)
    window = MainWindow(tmp_path)
    dialog = GameObjectDialog(window.project)
    dialog.name.setText("Backdrop")
    dialog.fill.setChecked(True)
    assert dialog.values() == ("Backdrop", 640, 480) and not dialog.width_box.isEnabled()
    window.run_edit(cw.add_game_object, "Backdrop", x=320, y=240, width=640, height=480)
    assert cw.fills_window(window.project, window.project.placements[0])
    window.close()


def test_undo_redo_and_delete_a_shape(qapp, tmp_path):
    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.run_edit(cw.add_game_object, "Ship", x=400, y=300, width=100, height=80)
    window.run_edit(cw.add_primitive, "ShipView", "rectangle", (10, 20, 50, 60), fill="royalblue")
    view = tmp_path / "ship_view.py"
    assert "draw.rectangle" in view.read_text()
    assert window.undo_action.isEnabled() and window.undo_action.toolTip() == "Undo add shape"

    # Delete key with the shape selected on the canvas.
    placement = window.project.placements[0]
    from arcade_designer.editor.panels import placement_key
    window.select(placement_key(placement))
    window.primitive_index = 0
    window.delete_selection()
    assert "draw.rectangle" not in view.read_text()

    window.undo()
    assert "draw.rectangle" in view.read_text()
    window.redo()
    assert "draw.rectangle" not in view.read_text()

    # Undo all the way: the game object and its files are gone again.
    window.undo()
    window.undo()
    window.undo()
    assert not view.exists() and "Ship" not in (tmp_path / "game_model.py").read_text()
    assert not window.undo_action.isEnabled()
    window.close()


def test_start_using_git_in_an_existing_folder(qapp, tmp_path):
    from arcade_designer import gitrepo

    init_project(tmp_path)
    window = MainWindow(tmp_path)
    window.show()
    wait_until(lambda: window.git_init_action.isVisible())  # git is asked in the background
    window.start_git()
    assert gitrepo.is_repository(tmp_path)
    assert not window.git_init_action.isVisible() and window.commit_action.isVisible()
    window.close()


def test_git_buttons_are_checked_in_the_background(qapp, tmp_path):
    import subprocess

    init_project(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    window = MainWindow(tmp_path)
    window.show()
    assert not window.commit_action.isVisible()  # nothing shown before git has answered
    window._show_git()  # returns at once; the answer comes from a thread
    wait_until(lambda: window.commit_action.isVisible())
    assert not window.git_init_action.isVisible()
    window.close()


def test_recent_games_are_remembered_and_listed(qapp, tmp_path, monkeypatch):
    from arcade_designer import recent
    from arcade_designer.editor import app as app_module

    first, second = tmp_path / "first", tmp_path / "second"
    for folder in (first, second):
        folder.mkdir()
        init_project(folder)
    window = MainWindow(first)
    window.open_folder(second)
    assert recent.recent_folders() == [second.resolve(), first.resolve()]

    window._fill_recent_menu()
    entries = [a for a in window.recent_menu.actions() if a.text().startswith(("first", "second"))]
    assert [a.text().split()[0] for a in entries] == ["second", "first"]
    assert not entries[0].isEnabled()  # the open one
    entries[1].trigger()
    assert window.folder == first.resolve()
    window.close()

    # The folder dialog starts in the last game, and a new designer opens it straight away.
    seen = {}
    monkeypatch.setattr(app_module.QFileDialog, "getExistingDirectory",
                        lambda parent, title, start: seen.setdefault("start", start) and "")
    fresh = MainWindow()
    fresh.choose_folder()
    assert seen["start"] == str(first.resolve())
    fresh.close()

    opened = []
    monkeypatch.setattr(app_module.QApplication, "exec", lambda self=None: 0)
    monkeypatch.setattr(app_module.MainWindow, "open_folder", lambda self, f: opened.append(f) or True)
    monkeypatch.setattr(app_module.sys, "excepthook", app_module.sys.excepthook)
    app_module.main(["designer"])
    assert opened == [first.resolve()]


def test_recent_list_skips_folders_that_are_gone(tmp_path):
    from arcade_designer import recent

    kept, gone = tmp_path / "kept", tmp_path / "gone"
    kept.mkdir()
    gone.mkdir()
    recent.remember(kept)
    recent.remember(gone)
    gone.rmdir()
    assert recent.recent_folders() == [kept.resolve()]
    recent.forget()
    assert recent.last_folder() is None
