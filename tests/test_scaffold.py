import json
import subprocess
import sys

import pytest

from arcade_designer.analyzer import Role, Severity, analyze
from arcade_designer.naming import module_name, snake_case, validate_class_name, view_class_name
from arcade_designer.scaffold import CONFIG_FILE, ScaffoldError, init_project, is_initialized, render_template


def test_init_writes_starter_project(tmp_path):
    written = init_project(tmp_path, title="Space Race", width=640, height=480)

    names = {p.relative_to(tmp_path).as_posix() for p in written}
    assert names == {"game_model.py", "game_view.py", "game_controller.py", "assets/DejaVuSans.ttf", ".gitignore",
                     "assets/DejaVuSans-LICENSE.txt", CONFIG_FILE}
    assert is_initialized(tmp_path)
    assert json.loads((tmp_path / CONFIG_FILE).read_text())["version"] == 1

    project = analyze(tmp_path)
    assert (project.controller, project.main_model, project.main_view) == ("GameController", "GameModel", "GameView")
    assert (project.window.width, project.window.height, project.window.title) == ("640", "480", '"Space Race"')
    assert project.issues == []


def test_init_runs_only_once_and_never_overwrites(tmp_path):
    init_project(tmp_path)
    with pytest.raises(ScaffoldError, match="already contains"):
        init_project(tmp_path)

    other = tmp_path / "other"
    other.mkdir()
    (other / "game_view.py").write_text("# student code\n")
    with pytest.raises(ScaffoldError, match="game_view.py"):
        init_project(other)
    assert (other / "game_view.py").read_text() == "# student code\n"


def add_game_object(folder, name, x, y):
    """What Phase 3's code writer will do, done by hand here to check the templates fit together."""
    module, attribute = module_name(name), snake_case(name)
    (folder / f"{module}.py").write_text(render_template("objectmodel.py.tmpl", name=name))
    (folder / f"{module}view.py").write_text(
        render_template("objectview.py.tmpl", name=name, module=module, width=60, height=40))

    model = (folder / "game_model.py").read_text()
    model = model.replace("class GameModel:\n", f"from {module} import {name}\n\n\nclass GameModel:\n    {attribute}: {name}\n")
    model = model.replace("        pass\n", f"        self.{attribute} = {name}()\n")
    (folder / "game_model.py").write_text(model)

    view = (folder / "game_view.py").read_text()
    view = view.replace("from game_model import GameModel\n",
                        f"from game_model import GameModel\nfrom {module}view import {view_class_name(name)}\n")
    view = view.replace("        self.sprites = arcade.SpriteList()\n", (
        "        self.sprites = arcade.SpriteList()\n\n"
        f"        {attribute}_view = {view_class_name(name)}(self.model.{attribute}, 60, 40)\n"
        f"        {attribute}_view.center_x = {x}\n"
        f"        {attribute}_view.center_y = {y}\n"
        f"        self.sprites.append({attribute}_view)\n"))
    (folder / "game_view.py").write_text(view)


def test_game_object_templates_are_recognised_and_run(tmp_path):
    init_project(tmp_path)
    add_game_object(tmp_path, "PlayerShip", 120, 80)

    project = analyze(tmp_path)
    assert project.classes["PlayerShip"].role == Role.MODEL
    assert project.classes["PlayerShipView"].role == Role.SUBVIEW
    [placement] = project.placements
    assert (placement.center_x, placement.center_y, placement.width, placement.height) == ("120", "80", "60", "40")
    assert placement.movable and placement.resizable and placement.appended
    assert [i for i in project.issues if i.severity != Severity.HINT] == []

    # Build model and view the way the previewer will: in a separate process, without a window.
    script = (
        "from game_model import GameModel\n"
        "from game_view import GameView\n"
        "view = GameView(GameModel())\n"
        "view.refresh()\n"
        "s = view.sprites[0]\n"
        "print(type(s).__name__, s.center_x, s.center_y, s.width, s.height, s.texture.image.size)\n"
    )
    result = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "PlayerShipView 120 80 60.0 40.0 (60, 40)"


@pytest.mark.parametrize("name, error", [
    ("Player", False), ("Enemy2", False), ("player", True), ("Space Ship", True),
    ("GameModel", True), ("GameView", True), ("2Fast", True),
])
def test_validate_class_name(name, error):
    assert (validate_class_name(name) is not None) == error


def test_naming():
    assert module_name("PlayerShip") == "player_ship"
    assert snake_case("PlayerShip") == "player_ship"
    assert snake_case("Enemy2") == "enemy2"
    assert view_class_name("Ball") == "BallView"


def test_file_names_are_snake_case_of_the_class():
    from arcade_designer import naming

    assert naming.module_name("PlayerCharacter") == "player_character"
    assert naming.module_name(naming.view_class_name("PlayerCharacter")) == "player_character_view"
    assert naming.module_name("Enemy2") == "enemy2"
    assert naming.module_name("UFOShip") == "ufo_ship"
    assert naming.module_name("GameController") == "game_controller"
    assert naming.validate_class_name("Game") is not None  # its view would be GameView
