import shutil
from pathlib import Path

import pytest

from arcade_designer import codewriter as cw
from arcade_designer.analyzer import Role, Severity, analyze
from arcade_designer.preview import run_preview
from arcade_designer.scaffold import init_project

FIXTURES = Path(__file__).parent / "fixtures"


def edit(folder: Path, operation, *args, **kwargs):
    """Run one code writer operation on a fresh analysis, apply it and return the new analysis."""
    changes = cw.ChangeSet()
    result = operation(changes, analyze(folder), *args, **kwargs)
    changes.apply()
    return result


def no_problems(project) -> list[str]:
    return [str(i) for i in project.issues if i.severity != Severity.HINT]


@pytest.fixture
def game(tmp_path) -> Path:
    init_project(tmp_path / "game", title="Test")
    return tmp_path / "game"


@pytest.fixture
def teller(tmp_path) -> Path:
    target = tmp_path / "teller"
    shutil.copytree(FIXTURES / "teller_spritelist", target)
    return target


# ---------------------------------------------------------------- game objects


def test_add_game_object_writes_course_style_code(game):
    edit(game, cw.add_game_object, "Player", x=120, y=80, width=60, height=40)

    assert (game / "game_model.py").read_text() == (
        "from player import Player\n"
        "\n"
        "\n"
        "class GameModel:\n"
        "    player: Player\n"
        "\n"
        "    def __init__(self):\n"
        "        self.player = Player()\n"
    )
    assert (game / "game_view.py").read_text() == (
        "import arcade\n"
        "\n"
        "from game_model import GameModel\n"
        "from player_view import PlayerView\n"
        "\n"
        "\n"
        "class GameView:\n"
        "    model: GameModel\n"
        "    sprites: arcade.SpriteList\n"
        "\n"
        "    def __init__(self, model: GameModel):\n"
        "        self.model = model\n"
        "        self.sprites = arcade.SpriteList()\n"
        "\n"
        "        player_view = PlayerView(self.model.player, 60, 40)\n"
        "        player_view.center_x = 120\n"
        "        player_view.center_y = 80\n"
        "        self.sprites.append(player_view)\n"
        "\n"
        "    def refresh(self):\n"
        "        for s in self.sprites:\n"
        "            s.refresh()\n"
        "\n"
        "    def draw(self):\n"
        "        self.sprites.draw()\n"
    )
    project = analyze(game)
    assert project.classes["Player"].role == Role.MODEL
    assert project.classes["PlayerView"].role == Role.SUBVIEW
    assert no_problems(project) == []


def test_two_game_objects_run_in_preview(game, tmp_path):
    edit(game, cw.add_game_object, "Player", x=100, y=100)
    edit(game, cw.add_game_object, "Enemy", x=300, y=200, width=50, height=50)

    project = analyze(game)
    assert [p.view_class for p in project.placements] == ["PlayerView", "EnemyView"]
    preview = run_preview(project, tmp_path / "out")
    assert preview.ok, preview.error
    assert [(s.class_name, s.center_x, s.center_y) for s in preview.sprites] == [
        ("PlayerView", 100, 100), ("EnemyView", 300, 200)]
    assert all(s.placement is not None for s in preview.sprites)


def test_add_game_object_refuses_duplicates_and_bad_names(game):
    edit(game, cw.add_game_object, "Player", x=0, y=0)
    for name, message in [("Player", "already a class"), ("player", "capital letter"), ("GameView", "already used")]:
        with pytest.raises(cw.EditError, match=message):
            edit(game, cw.add_game_object, name, x=0, y=0)


def test_failed_operation_changes_nothing(game):
    before = {p.name: p.read_text() for p in game.glob("*.py")}
    (game / "player.py").write_text("# the student's own file\n")
    with pytest.raises(cw.EditError, match="player.py already exists"):
        edit(game, cw.add_game_object, "Player", x=0, y=0)
    after = {p.name: p.read_text() for p in game.glob("*.py") if p.name != "player.py"}
    assert after == before


def test_remove_game_object_keeps_its_files(game):
    edit(game, cw.add_game_object, "Player", x=10, y=10)
    edit(game, cw.add_game_object, "Enemy", x=20, y=20)
    files = edit(game, cw.remove_game_object, "Player")

    assert sorted(f.name for f in files) == ["player.py", "player_view.py"]
    assert (game / "player.py").exists()
    project = analyze(game)
    assert [p.view_class for p in project.placements] == ["EnemyView"]
    assert "player" not in project.classes["GameModel"].members
    assert "Player" not in (game / "game_model.py").read_text()
    assert "PlayerView" not in (game / "game_view.py").read_text()


# ---------------------------------------------------------------- placement


def test_move_and_resize_keep_everything_else(teller):
    original = (teller / "hoofdview.py").read_text()
    project = analyze(teller)
    edit(teller, cw.move_subview, project.placements[0], 150, 175.5)
    project = analyze(teller)
    edit(teller, cw.resize_subview, project.placements[0], 300, 250)

    new = (teller / "hoofdview.py").read_text()
    assert new == original.replace(
        "cirkelview = CirkelView(self.model, 400, 400)\n        cirkelview.center_x = 200\n        cirkelview.center_y = 200",
        "cirkelview = CirkelView(self.model, 300, 250)\n        cirkelview.center_x = 150\n        cirkelview.center_y = 175.5")


def test_resize_square_subview_adds_missing_size_argument(teller):
    dots = analyze(teller).placements[1]
    edit(teller, cw.resize_subview, dots, 80, 80)
    assert "dotsview = DotsView(model, 80)" in (teller / "hoofdview.py").read_text()

    with pytest.raises(cw.EditError, match="square"):
        edit(teller, cw.resize_subview, analyze(teller).placements[1], 80, 60)


def test_computed_positions_are_locked(tmp_path):
    shutil.copytree(FIXTURES / "cirkel_teller", tmp_path / "c")
    placement = analyze(tmp_path / "c").placements[0]
    with pytest.raises(cw.EditError, match="computed"):
        edit(tmp_path / "c", cw.move_subview, placement, 10, 10)


def test_move_adds_missing_coordinates(game):
    view = game / "game_view.py"
    edit(game, cw.add_game_object, "Ball", x=5, y=5)
    view.write_text(view.read_text().replace("        ball_view.center_y = 5\n", ""))
    edit(game, cw.move_subview, analyze(game).placements[0], 50, 60)
    assert "ball_view.center_x = 50\n        ball_view.center_y = 60\n        self.sprites.append" in view.read_text()


# ---------------------------------------------------------------- window


def test_set_window(teller):
    edit(teller, cw.set_window, width=640, height=480, title='Say "hi"', background="arcade.color.BLUE")
    window = analyze(teller).window
    assert (window.width, window.height, window.title) == ("640", "480", '"Say \\"hi\\""')
    assert window.background == "arcade.color.BLUE"
    assert window.options == {"resizable": "True", "pixel_perfect": "True"}


def test_window_switches(teller):
    edit(teller, cw.set_window, options={"resizable": False, "fullscreen": True, "antialiasing": False})
    assert analyze(teller).window.options == {"pixel_perfect": "True", "fullscreen": "True", "antialiasing": "False"}
    edit(teller, cw.set_window, options={"fullscreen": False, "antialiasing": True})  # back to arcade's default
    assert analyze(teller).window.options == {"pixel_perfect": "True"}
    with pytest.raises(cw.EditError, match="not a window setting"):
        edit(teller, cw.set_window, options={"title": True})


# ---------------------------------------------------------------- properties and methods


def test_properties(game):
    edit(game, cw.add_game_object, "Player", x=0, y=0)
    edit(game, cw.add_property, "Player", "row", "int", "0")
    edit(game, cw.add_property, "Player", "name", "str", '"Bob"')
    edit(game, cw.set_initial_value, "Player", "row", "3")

    assert (game / "player.py").read_text() == (
        "class Player:\n"
        "    row: int\n"
        "    name: str\n"
        "\n"
        "    def __init__(self):\n"
        "        self.row = 3\n"
        '        self.name = "Bob"\n'
    )
    edit(game, cw.remove_property, "Player", "row")
    edit(game, cw.remove_property, "Player", "name")
    assert (game / "player.py").read_text() == "class Player:\n\n    def __init__(self):\n        pass\n"


def test_property_typed_with_another_class_gets_an_import(game):
    edit(game, cw.add_game_object, "Player", x=0, y=0)
    edit(game, cw.add_game_object, "Weapon", x=0, y=0)
    edit(game, cw.add_property, "Player", "weapon", "Weapon | None", "None")
    text = (game / "player.py").read_text()
    assert text.startswith("from weapon import Weapon\n\n\nclass Player:\n    weapon: Weapon | None\n")
    with pytest.raises(cw.EditError, match="already has"):
        edit(game, cw.add_property, "Player", "weapon", "int", "0")
    with pytest.raises(cw.EditError, match="not a valid"):
        edit(game, cw.add_property, "Player", "class", "int", "0")


def test_add_method(game):
    edit(game, cw.add_method, "GameModel", "reset")
    edit(game, cw.add_method, "GameModel", "tick", "delta_time: float", "bool", "return False")
    assert (game / "game_model.py").read_text() == (
        "class GameModel:\n"
        "\n"
        "    def __init__(self):\n"
        "        pass\n"
        "\n"
        "    def reset(self):\n"
        "        pass\n"
        "\n"
        "    def tick(self, delta_time: float) -> bool:\n"
        "        return False\n"
    )


# ---------------------------------------------------------------- events


def test_key_bindings_in_course_style(game):
    edit(game, cw.add_game_object, "Player", x=0, y=0)
    edit(game, cw.add_binding, "on_key_press", "LEFT", "player.move_left")
    edit(game, cw.add_binding, "on_key_press", "ESCAPE", "reset")

    controller = (game / "game_controller.py").read_text()
    assert (
        "    def on_key_press(self, symbol: int, modifiers: int):\n"
        "        if symbol == arcade.key.LEFT:\n"
        "            self.my_model.player.move_left()\n"
        "            self.my_view.refresh()\n"
        "        elif symbol == arcade.key.ESCAPE:\n"
        "            self.my_model.reset()\n"
        "            self.my_view.refresh()\n"
    ) in controller
    assert "    def move_left(self):\n        pass\n" in (game / "player.py").read_text()
    assert "    def reset(self):\n        pass\n" in (game / "game_model.py").read_text()

    project = analyze(game)
    branches = project.handlers["on_key_press"].branches
    assert [(b.key, b.model_calls) for b in branches] == [("LEFT", ["player.move_left"]), ("ESCAPE", ["reset"])]
    assert no_problems(project) == []


def test_binding_an_existing_key_adds_the_call_before_refresh(teller):
    edit(teller, cw.add_binding, "on_key_press", "ESCAPE", "increment")
    edit(teller, cw.add_binding, "on_key_press", "ESCAPE", "increment")  # twice: no duplicate
    branches = analyze(teller).handlers["on_key_press"].branches
    assert branches[0].model_calls == ["reset", "increment"]


def test_new_branch_goes_before_else(tmp_path):
    shutil.copytree(FIXTURES / "cirkel_teller", tmp_path / "c")
    edit(tmp_path / "c", cw.add_binding, "on_key_press", "UP", "increment")
    branches = analyze(tmp_path / "c").handlers["on_key_press"].branches
    assert [(b.kind, b.key) for b in branches] == [("if", "ESCAPE"), ("elif", "UP"), ("else", None)]


def test_mouse_and_update_bindings(game):
    edit(game, cw.add_binding, "on_mouse_press", "MOUSE_BUTTON_LEFT", "click")
    edit(game, cw.add_binding, "on_update", None, "tick")

    controller = (game / "game_controller.py").read_text()
    assert (
        "    def on_mouse_press(self, x: int, y: int, button: int, modifiers: int):\n"
        "        if button == arcade.MOUSE_BUTTON_LEFT:\n"
        "            self.my_model.click()\n"
        "            self.my_view.refresh()\n"
        "\n"
        "    def on_update(self, delta_time: float):\n"
        "        if self.my_model.tick(delta_time):\n"
        "            self.my_view.refresh()\n"
    ) in controller
    assert "    def tick(self, delta_time: float) -> bool:\n        return False\n" in (game / "game_model.py").read_text()


def test_remove_bindings(game):
    edit(game, cw.add_binding, "on_key_press", "LEFT", "left")
    edit(game, cw.add_binding, "on_key_press", "RIGHT", "right")
    edit(game, cw.add_binding, "on_update", None, "tick")

    edit(game, cw.remove_binding, "on_key_press", "LEFT", "left")
    branches = analyze(game).handlers["on_key_press"].branches
    assert [(b.kind, b.key) for b in branches] == [("if", "RIGHT")]

    edit(game, cw.remove_binding, "on_key_press", "RIGHT", "right")
    edit(game, cw.remove_binding, "on_update", None, "tick")
    project = analyze(game)
    assert "on_key_press" not in project.handlers and "on_update" not in project.handlers
    assert "left" in project.classes["GameModel"].methods  # model methods are student work: kept


def test_bad_triggers(game):
    with pytest.raises(cw.EditError, match="key name"):
        edit(game, cw.add_binding, "on_key_press", "esc", "reset")
    with pytest.raises(cw.EditError, match="cannot bind"):
        edit(game, cw.add_binding, "on_draw", None, "reset")
    with pytest.raises(cw.EditError, match="can follow"):
        edit(game, cw.add_binding, "on_key_press", "UP", "nothing.here")


def test_edits_keep_student_comments(teller):
    view = teller / "hoofdview.py"
    view.write_text(view.read_text().replace(
        "        cirkelview.center_x = 200\n",
        "        # the big circle, centred\n        cirkelview.center_x = 200  # middle\n"))
    edit(teller, cw.move_subview, analyze(teller).placements[0], 210, 190)
    text = view.read_text()
    assert "        # the big circle, centred\n        cirkelview.center_x = 210  # middle\n" in text


def test_mouse_position_is_translated_by_the_view(game):
    """Rule 3: the model never gets pixels; the main view translates them for the controller."""
    edit(game, cw.add_game_object, "Walker", x=0, y=0)
    edit(game, cw.add_binding, "on_mouse_motion", None, "walker.follow", translate="model_position")
    edit(game, cw.add_binding, "on_mouse_motion", None, "walker.follow", translate="model_position")  # no duplicate

    assert (
        "    def on_mouse_motion(self, x: int, y: int, dx: int, dy: int):\n"
        "        model_x, model_y = self.my_view.model_position(x, y)\n"
        "        self.my_model.walker.follow(model_x, model_y)\n"
        "        self.my_view.refresh()\n"
    ) in (game / "game_controller.py").read_text()
    assert "    def follow(self, x: float, y: float):\n        pass\n" in (game / "walker.py").read_text()
    assert (
        "    def model_position(self, x: int, y: int) -> tuple[float, float]:\n"
        "        # x and y are pixels in the window: return that place in the model's units,\n"
        "        # for example a column and a row. The model never sees pixels (rule 3).\n"
        "        return x, y\n"
    ) in (game / "game_view.py").read_text()

    project = analyze(game)
    [branch] = project.handlers["on_mouse_motion"].branches
    assert (branch.kind, branch.model_calls) == ("always", ["walker.follow"])
    assert any("still returns the pixels unchanged" in i.message for i in project.issues)
    assert not any("Rule 3" in i.message for i in project.issues)

    edit(game, cw.remove_binding, "on_mouse_motion", None, "walker.follow")
    assert "on_mouse_motion" not in analyze(game).handlers
    assert "model_position" in analyze(game).classes["GameView"].methods  # the student's view code stays


def test_mouse_drag_with_and_without_button(game):
    edit(game, cw.add_binding, "on_mouse_drag", "MOUSE_BUTTON_LEFT", "paint", translate="model_position")
    edit(game, cw.add_binding, "on_mouse_drag", "MOUSE_BUTTON_LEFT", "mark", translate="model_position")
    edit(game, cw.add_binding, "on_mouse_drag", None, "drag")
    controller = (game / "game_controller.py").read_text()
    assert (
        "    def on_mouse_drag(self, x: int, y: int, dx: int, dy: int, buttons: int, modifiers: int):\n"
        "        if buttons & arcade.MOUSE_BUTTON_LEFT:\n"
        "            model_x, model_y = self.my_view.model_position(x, y)\n"
        "            self.my_model.paint(model_x, model_y)\n"
        "            self.my_model.mark(model_x, model_y)\n"
        "            self.my_view.refresh()\n"
        "        self.my_model.drag()\n"
        "        self.my_view.refresh()\n"
    ) in controller
    branches = analyze(game).handlers["on_mouse_drag"].branches
    assert [(b.mouse_button, b.model_calls) for b in branches] == [
        ("MOUSE_BUTTON_LEFT", ["paint", "mark"]), (None, ["drag"])]

    edit(game, cw.remove_binding, "on_mouse_drag", "MOUSE_BUTTON_LEFT", "paint")
    assert "model_x, model_y = self.my_view.model_position(x, y)" in (game / "game_controller.py").read_text()
    edit(game, cw.remove_binding, "on_mouse_drag", "MOUSE_BUTTON_LEFT", "mark")
    assert "model_x" not in (game / "game_controller.py").read_text()
    edit(game, cw.remove_binding, "on_mouse_drag", None, "drag")
    assert "on_mouse_drag" not in analyze(game).handlers


def test_position_only_for_mouse_events(game):
    with pytest.raises(cw.EditError, match="Only mouse events"):
        edit(game, cw.add_binding, "on_key_press", "UP", "up", translate="model_position")


def test_pixels_passed_to_the_model_are_reported(game):
    controller = game / "game_controller.py"
    edit(game, cw.add_method, "GameModel", "click")
    controller.write_text(controller.read_text().replace("    def on_draw(self):", (
        "    def on_mouse_press(self, x: int, y: int, button: int, modifiers: int):\n"
        "        self.my_model.click(x, y)\n"
        "        self.my_view.refresh()\n\n"
        "    def on_draw(self):")))
    [issue] = [i for i in analyze(game).issues if "Rule 3" in i.message]
    assert "self.my_model.click(x, y)" in issue.message and issue.severity == "warning"


# ---------------------------------------------------------------- drawing


def test_sprite_background_colour(game):
    edit(game, cw.add_game_object, "Tile", x=0, y=0, width=40, height=40)
    assert analyze(game).classes["TileView"].drawing.background is None  # transparent
    edit(game, cw.set_background, "TileView", "navy")
    assert 'image = Image.new("RGBA", (self.sprite_width, self.sprite_height), "navy")' in (game / "tile_view.py").read_text()
    drawing = analyze(game).classes["TileView"].drawing
    assert drawing.background == "navy" and drawing.background_editable
    edit(game, cw.set_background, "TileView", None)
    assert "(255, 255, 255, 0))" in (game / "tile_view.py").read_text()
    with pytest.raises(cw.EditError, match="not a colour"):
        edit(game, cw.set_background, "TileView", "nope")


def test_primitives_in_course_style(game):
    edit(game, cw.add_game_object, "Ship", x=100, y=100, width=80, height=60)
    edit(game, cw.add_primitive, "ShipView", "rectangle", (10, 20, 70, 50), fill="red", outline="black", width=2)
    edit(game, cw.add_primitive, "ShipView", "circle", (30, 0, 50, 20), fill="#ffcc00")
    edit(game, cw.add_primitive, "ShipView", "text", (12, 25, 12, 25), fill="white", text='Go "now"')

    text = (game / "ship_view.py").read_text()
    assert text.startswith("import arcade\nfrom PIL import Image, ImageDraw, ImageFont\n")
    assert (
        '        image = Image.new("RGBA", (self.sprite_width, self.sprite_height), (255, 255, 255, 0))\n'
        "        draw = ImageDraw.Draw(image)\n"
        '        draw.rectangle((10, 20, 70, 50), fill="red", outline="black", width=2)\n'
        '        draw.circle((40, 10), 10, fill="#ffcc00")\n'
        '        draw.text((12, 25), "Go \\"now\\"", fill="white", font=ImageFont.truetype("assets/DejaVuSans.ttf", 18))\n'
        "\n"
        "        self.texture = arcade.Texture(image)\n"
    ) in text

    drawing = analyze(game).classes["ShipView"].drawing
    assert [p.kind for p in drawing.primitives] == ["rectangle", "circle", "text"]
    rectangle, circle, label = drawing.primitives
    assert rectangle.bounds == (10, 20, 70, 50) and rectangle.color("fill") == "red" and rectangle.width == 2
    assert circle.bounds == (30, 0, 50, 20) and circle.editable
    assert label.text == 'Go "now"'


def test_update_and_remove_primitives(game):
    edit(game, cw.add_game_object, "Ship", x=100, y=100)
    edit(game, cw.add_primitive, "ShipView", "ellipse", (50, 50, 10, 10), fill="blue")  # corners swapped
    assert "draw.ellipse((10, 10, 50, 50)" in (game / "ship_view.py").read_text()

    edit(game, cw.update_primitive, "ShipView", 0, bounds=(0, 0, 20, 30), outline="green", width=3)
    edit(game, cw.update_primitive, "ShipView", 0, fill=None)
    assert 'draw.ellipse((0, 0, 20, 30), outline="green", width=3)' in (game / "ship_view.py").read_text()

    with pytest.raises(cw.EditError, match="not a colour"):
        edit(game, cw.update_primitive, "ShipView", 0, fill="bluish")
    edit(game, cw.remove_primitive, "ShipView", 0)
    assert analyze(game).classes["ShipView"].drawing.primitives == []
    assert "draw = ImageDraw.Draw(image)\n\n        self.texture" in (game / "ship_view.py").read_text()


def test_circle_slots_and_model_expressions(game):
    edit(game, cw.add_game_object, "Counter", x=100, y=100, width=100, height=100)
    edit(game, cw.add_property, "Counter", "count", "int", "3")
    edit(game, cw.add_primitive, "CounterView", "circle", (30, 30, 70, 70), fill="red")
    edit(game, cw.add_primitive, "CounterView", "text", (10, 10, 10, 10), text="Hi")
    [circle, label] = analyze(game).classes["CounterView"].drawing.primitives
    assert {n: s.code for n, s in circle.slots.items()} == {"x": "50", "y": "50", "radius": "20"}

    edit(game, cw.set_slots, "CounterView", 0, {"x": 40, "radius": cw.Expression("self.model.count * 5")})
    edit(game, cw.set_slots, "CounterView", 1, {"text": cw.Expression("self.model.count")})
    view = (game / "counter_view.py").read_text()
    assert 'draw.circle((40, 50), self.model.count * 5, fill="red")' in view
    assert "draw.text((10, 10), str(self.model.count), " in view  # text gets str()

    [circle, label] = analyze(game).classes["CounterView"].drawing.primitives
    assert circle.movable and not circle.slots["radius"].plain  # x and y are numbers: it can be dragged
    edit(game, cw.set_slots, "CounterView", 1, {"text": "Score"})
    assert 'draw.text((10, 10), "Score", ' in (game / "counter_view.py").read_text()

    for wrong, message in [("self.model.lives", "Counter has no property lives"),
                           ("self.model.count.bit_length()", "call the view may not make"),
                           ("print(1)", "call the view may not make"),
                           ("count * 2", "not known here"),
                           ("self.model.count +", "not a valid Python expression")]:
        with pytest.raises(cw.EditError, match=message):
            edit(game, cw.set_slots, "CounterView", 0, {"radius": cw.Expression(wrong)})
    with pytest.raises(cw.EditError, match="must be a number, not text"):
        edit(game, cw.set_slots, "CounterView", 0, {"radius": cw.Expression('"big"')})


def test_expressions_in_the_course_example(tmp_path):
    from arcade_designer import view_expressions

    teller = tmp_path / "c"
    shutil.copytree(FIXTURES / "cirkel_teller", teller)
    project = analyze(teller)
    [circle, label] = project.classes["CirkelView"].drawing.primitives
    assert {n: s.code for n, s in circle.slots.items()} == {"x": "cx", "y": "cy", "radius": "radius"}
    assert not circle.movable and circle.editable
    assert label.slots["text"].code == "str(self.model.teller)"

    # The locals of refresh() and the model's properties can be used, and are offered for completion.
    edit(teller, cw.set_slots, "CirkelView", 0, {"radius": cw.Expression("radius * 2 + self.model.teller")})
    assert "draw.circle((cx, cy), radius * 2 + self.model.teller, " in (teller / "cirkelview.py").read_text()
    offered = [n.code for n in view_expressions.names(analyze(teller), "CirkelView")]
    assert "self.model.teller" in offered and "radius" in offered and "self.sprite_width" in offered


def test_computed_primitives_are_locked(teller):
    with pytest.raises(cw.EditError, match="computed in code"):
        edit(teller, cw.update_primitive, "CirkelView", 0, bounds=(0, 0, 10, 10))
    edit(teller, cw.update_primitive, "CirkelView", 0, fill="green")  # the colour is a plain value
    assert 'fill="green"' in (teller / "cirkelview.py").read_text()


def test_image_is_copied_and_drawn_under_primitives(game, tmp_path):
    from PIL import Image

    picture = tmp_path / "rocket.png"
    Image.new("RGBA", (32, 32), (255, 0, 0, 255)).save(picture)
    edit(game, cw.add_game_object, "Ship", x=100, y=100, width=64, height=64)
    edit(game, cw.add_primitive, "ShipView", "line", (0, 0, 64, 64), fill="white", width=2)
    assert edit(game, cw.set_image, "ShipView", picture) == "assets/rocket.png"

    assert (game / "assets" / "rocket.png").read_bytes() == picture.read_bytes()
    text = (game / "ship_view.py").read_text()
    assert ('image = Image.open("assets/rocket.png").convert("RGBA").resize((self.sprite_width, self.sprite_height))'
            in text)
    project = analyze(game)
    assert project.classes["ShipView"].drawing.image_file == "assets/rocket.png"

    preview = run_preview(project, tmp_path / "out")
    assert preview.ok, preview.error
    image = Image.open(preview.sprites[0].image)
    assert image.size == (64, 64) and image.getpixel((5, 60))[:3] == (255, 0, 0)  # the picture, scaled

    edit(game, cw.clear_image, "ShipView")
    assert 'image = Image.new("RGBA", (self.sprite_width, self.sprite_height), (255, 255, 255, 0))' in \
        (game / "ship_view.py").read_text()


def test_image_must_be_a_picture(game, tmp_path):
    edit(game, cw.add_game_object, "Ship", x=0, y=0)
    (tmp_path / "notes.txt").write_text("hello")
    with pytest.raises(cw.EditError, match="not a picture"):
        edit(game, cw.set_image, "ShipView", tmp_path / "notes.txt")


def test_fill_the_window_and_follow_it(game):
    edit(game, cw.add_game_object, "Background", x=400, y=300, width=800, height=600)
    edit(game, cw.add_game_object, "Ball", x=100, y=100, width=20, height=20)
    project = analyze(game)
    background, ball = project.placements
    assert cw.fills_window(project, background) and not cw.fills_window(project, ball)

    # The window gets bigger: what filled it still fills it; the ball stays as it was.
    edit(game, cw.set_window, width=1000, height=700)
    text = (game / "game_view.py").read_text()
    assert "BackgroundView(self.model.background, 1000, 700)" in text
    assert "background_view.center_x = 500\n        background_view.center_y = 350" in text
    assert "BallView(self.model.ball, 20, 20)" in text and "ball_view.center_x = 100" in text

    # Any sprite can be made to fill the window.
    edit(game, cw.fill_window, analyze(game).placements[1])
    assert "BallView(self.model.ball, 1000, 700)" in (game / "game_view.py").read_text()
