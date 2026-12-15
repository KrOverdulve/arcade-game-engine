from pathlib import Path

from arcade_designer.analyzer import Role, Severity, analyze

FIXTURES = Path(__file__).parent / "fixtures"


def messages(project, severity):
    return [f"{i.file.name}: {i.message}" for i in project.issues if i.severity == severity]


def test_course_example_single_subview():
    project = analyze(FIXTURES / "cirkel_teller")

    assert project.controller == "GameController"
    assert project.main_model == "TellerModel"
    assert project.main_view == "TellerView"
    assert project.main_file.name == "tellercontroller.py"
    assert project.classes["CirkelView"].role == Role.SUBVIEW
    assert project.classes["TellerView"].role == Role.MAIN_VIEW

    model = project.classes["TellerModel"]
    assert model.role == Role.MODEL
    assert model.members["teller"].type == "int"
    assert model.init_assignments == {"teller": "5"}
    assert set(model.methods) == {"__init__", "increment", "reset"}

    window = project.window
    assert (window.width, window.height, window.title) == ("400", "450", '"MVC Cirkel"')
    assert window.options == {"resizable": "True", "pixel_perfect": "True"}
    assert window.background == "arcade.color.YELLOW"

    [placement] = project.placements
    assert placement.variable == "self.sprite"
    assert placement.view_class == "CirkelView"
    assert (placement.width, placement.height) == ("width", "height")
    assert (placement.center_x, placement.center_y) == ("width / 2", "height / 2")
    assert not placement.movable  # computed from parameters: shown, but locked

    branches = project.handlers["on_key_press"].branches
    assert [(b.kind, b.key, b.model_calls) for b in branches] == [
        ("if", "ESCAPE", ["reset"]),
        ("else", None, ["increment"]),
    ]

    assert messages(project, Severity.ERROR) == []
    assert messages(project, Severity.WARNING) == [
        "tellercontroller.py: pixel_perfect=True: on high-DPI screens (Retina Macs, scaled Windows laptops) "
        "the game is drawn smaller, in the corner of the window. Leave it out.",
        'cirkelview.py: arial.ttf does not exist on macOS; use "assets/DejaVuSans.ttf".',
    ]
    assert messages(project, Severity.HINT) == [
        "cirkelview.py: Expose `font` at the top of CirkelView with a type hint (5.7.1)."
    ]


def test_course_example_sprite_list_and_events():
    project = analyze(FIXTURES / "teller_spritelist")

    assert project.main_view == "HoofdView"
    assert {c.name for c in project.by_role(Role.SUBVIEW)} == {"CirkelView", "DotsView"}

    cirkel, dots = project.placements
    assert (cirkel.view_class, cirkel.variable, cirkel.width, cirkel.height) == ("CirkelView", "cirkelview", "400", "400")
    assert (cirkel.center_x, cirkel.center_y) == ("200", "200")
    assert cirkel.movable and cirkel.resizable and cirkel.appended
    assert dots.arguments == {"model": "model"}
    assert dots.square and (dots.width, dots.height) == ("100", "100")  # default from DotsView.__init__
    assert dots.center_y == "-10.5" and dots.movable and dots.resizable

    key = project.handlers["on_key_press"].branches
    assert [(b.kind, b.key, b.model_calls) for b in key] == [
        ("if", "ESCAPE", ["reset"]),
        ("elif", "UP", ["increment"]),
        ("always", None, []),
    ]
    [mouse] = project.handlers["on_mouse_press"].branches
    assert mouse.mouse_button == "MOUSE_BUTTON_LEFT" and mouse.model_calls == ["increment"]
    [update] = project.handlers["on_update"].branches
    assert update.condition == "self.my_model.tick(delta_time)"
    assert update.model_calls == ["tick"]
    assert project.handlers["on_update"].params == ["delta_time"]

    assert project.classes["TellerModel"].methods["tick"].returns == "bool"
    # The course example uses pixel_perfect=True, which draws the game too small on high-DPI screens.
    assert [i.message[:19] for i in project.issues if i.severity != Severity.HINT] == ["pixel_perfect=True:"]


def test_rule_violations_are_reported():
    project = analyze(FIXTURES / "violations")

    assert project.classes["Cell"].role == Role.MODEL  # found through Board.cells: list[Cell]
    errors = messages(project, Severity.ERROR)
    assert "board.py: Rule 1: the model Cell must not know about arcade." in errors
    assert "board.py: Rule 1: the model Board must not know about arcade." in errors
    assert "cellview.py: Rule 2: the view only reads the model; `self.model.filled = ...` changes it." in errors
    assert "controller.py: Rule 7: the controller changes the model only through methods, not `self.my_model.cells = ...`." in errors
    assert "controller.py: Call the view data member my_view: arcade.Window already has a member called view." in errors
    assert "controller.py: The controller must define on_draw(), otherwise the window stays empty." in errors
    assert "boardview.py: Rule 4: the main view needs a draw() method." in errors

    warnings = messages(project, Severity.WARNING)
    assert "cellview.py: Rule 5: call self.refresh() at the end of CellView.__init__." in warnings
    assert "cellview.py: Rule 4: a subview needs no draw(); the main view draws it." in warnings
    assert "boardview.py: forgotten is created but never added to the sprite list." in warnings
    assert any("No `if __name__" in w for w in warnings)

    in_loop, forgotten = project.placements
    assert in_loop.computed and not in_loop.movable
    assert forgotten.width == "30" and forgotten.movable and not forgotten.appended


def test_syntax_error_is_reported_not_raised(tmp_path):
    (tmp_path / "broken.py").write_text("class Broken(:\n    pass\n")
    project = analyze(tmp_path)
    assert any(i.file.name == "broken.py" and "Syntax error" in i.message for i in project.issues)
