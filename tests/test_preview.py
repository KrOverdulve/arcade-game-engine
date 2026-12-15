import shutil
from pathlib import Path

from PIL import Image

from arcade_designer.analyzer import analyze
from arcade_designer.preview import run_preview

FIXTURES = Path(__file__).parent / "fixtures"


def copy_fixture(name: str, tmp_path: Path) -> Path:
    target = tmp_path / name
    shutil.copytree(FIXTURES / name, target)
    return target


def test_preview_sprite_list(tmp_path):
    project = analyze(FIXTURES / "teller_spritelist")
    preview = run_preview(project, tmp_path / "out")

    assert preview.ok, preview.error
    cirkel, dots = preview.sprites
    assert (cirkel.class_name, cirkel.center_x, cirkel.center_y, cirkel.width, cirkel.height) == \
        ("CirkelView", 200, 200, 400, 400)
    assert (dots.class_name, dots.center_y, dots.width) == ("DotsView", -10.5, 100)
    assert Image.open(cirkel.image).size == (400, 400)
    assert preview.model_state == {"teller": "5", "elapsed_time": "0.0"}

    # Each sprite is linked to the code that placed it.
    assert (cirkel.file, cirkel.line) == ("hoofdview.py", 16)
    assert cirkel.placement is project.placements[0]
    assert dots.placement is project.placements[1]


def test_preview_single_sprite_with_computed_position(tmp_path):
    folder = copy_fixture("cirkel_teller", tmp_path)
    cirkel = (folder / "cirkelview.py").read_text().replace('ImageFont.truetype("arial.ttf", 18)', "ImageFont.load_default(18)")
    (folder / "cirkelview.py").write_text(cirkel)

    project = analyze(folder)
    preview = run_preview(project, tmp_path / "out")

    assert preview.ok, preview.error
    [sprite] = preview.sprites
    assert (sprite.center_x, sprite.center_y) == (200, 225)  # width / 2, height / 2: computed, but visible
    assert sprite.placement is project.placements[0]
    assert not sprite.placement.movable


def test_preview_reports_error_in_student_code(tmp_path):
    folder = copy_fixture("cirkel_teller", tmp_path)  # still uses arial.ttf: fails on macOS, may work on Windows
    model = (folder / "tellermodel.py").read_text().replace("self.teller = 5", "self.teller = 5 / 0")
    (folder / "tellermodel.py").write_text(model)

    preview = run_preview(analyze(folder), tmp_path / "out")

    assert preview.error is not None
    assert (preview.error.type, preview.error.file, preview.error.line) == ("ZeroDivisionError", "tellermodel.py", 5)
    assert "tellermodel.py:5: ZeroDivisionError" in str(preview.error)


def test_preview_stops_endless_loop(tmp_path):
    folder = copy_fixture("teller_spritelist", tmp_path)
    model = (folder / "tellermodel.py").read_text().replace("self.teller = 5", "self.teller = 5\n        while True:\n            pass")
    (folder / "tellermodel.py").write_text(model)

    preview = run_preview(analyze(folder), tmp_path / "out", timeout=3)

    assert preview.error is not None and preview.error.type == "Timeout"


def test_the_game_folder_venv_is_used(tmp_path):
    from arcade_designer.scaffold import CONFIG_FILE, init_project, project_python

    init_project(tmp_path)
    assert project_python(tmp_path) is None  # no venv: the designer's own Python
    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    assert project_python(tmp_path) == python
    config = tmp_path / CONFIG_FILE
    config.write_text(config.read_text().replace('"version"', '"python": "/opt/py/bin/python", "version"'))
    assert str(project_python(tmp_path)) == "/opt/py/bin/python"  # the config file wins


def test_a_venv_without_arcade_is_explained(tmp_path):
    import subprocess
    import sys

    from arcade_designer.analyzer import analyze
    from arcade_designer.scaffold import init_project, project_python

    init_project(tmp_path)
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(tmp_path / "venv")], check=True)
    python = project_python(tmp_path)
    assert python is not None and python.parent.parent == tmp_path / "venv"
    preview = run_preview(analyze(tmp_path), python=str(python))
    assert preview.error.type == "ModuleNotFoundError"
    assert "pip install arcade==4.0.0.dev7" in preview.error.message
