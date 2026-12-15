"""Run the student's code to see what it really draws.

The analyzer reads the code; the previewer runs it, in a separate process with a
timeout, so a crash or an endless loop in student code never takes the designer
down. Only the model and the main view are built, never the controller: no
window opens.
"""

import json
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .analyzer import Placement, Project
from .processes import NO_WINDOW
from .scaffold import ARCADE_REQUIREMENT

WORKER = Path(__file__).with_name("preview_worker.py")
DEFAULT_TIMEOUT = 10.0


@dataclass
class PreviewSprite:
    class_name: str
    center_x: float
    center_y: float
    width: float
    height: float
    angle: float
    visible: bool
    alpha: int
    image: Path | None
    file: str | None
    line: int | None
    placement: Placement | None = None
    shapes: list[dict] = field(default_factory=list)  # where refresh() drew: {"kind", "line", "bounds"}

    def drawn_at(self, line: int) -> tuple[float, float, float, float] | None:
        """Where the shape on ``line`` of refresh() was drawn, in the image (all of them, for a loop)."""
        boxes = [s["bounds"] for s in self.shapes if s["line"] == line]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    @property
    def left(self) -> float:
        return self.center_x - self.width / 2

    @property
    def bottom(self) -> float:
        return self.center_y - self.height / 2


@dataclass
class PreviewError:
    type: str
    message: str
    file: str | None
    line: int | None
    traceback: str = ""

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}: " if self.file else ""
        return f"{where}{self.type}: {self.message}"


@dataclass
class Preview:
    sprites: list[PreviewSprite] = field(default_factory=list)
    model_state: dict[str, str] = field(default_factory=dict)
    error: PreviewError | None = None
    seconds: float = 0.0
    output: Path | None = None  # folder holding the PNGs; deleted with the TemporaryDirectory

    @property
    def ok(self) -> bool:
        return self.error is None


def run_preview(
    project: Project,
    output: Path | None = None,
    *,
    python: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Preview:
    """Build the project's model and main view in a worker process and collect the sprites.

    ``output`` is where the PNGs go (a new temporary folder when left out).
    ``python`` is the interpreter to use: by default the designer's own.
    """
    if project.main_model is None or project.main_view is None:
        return Preview(error=PreviewError("DesignerError", "The controller's my_model and my_view were not recognised.",
                                          None, None))
    if output is None:
        output = Path(tempfile.mkdtemp(prefix="arcade_designer_"))
    output.mkdir(parents=True, exist_ok=True)
    result_file = output / "preview.json"
    result_file.unlink(missing_ok=True)

    model = project.classes[project.main_model]
    view = project.classes[project.main_view]
    python = python or _designer_python()
    if python is None:
        from .environment import NO_PYTHON
        return Preview(output=output, error=PreviewError("NoPython", NO_PYTHON, None, None))
    command = [
        python, "-I", "-B", str(WORKER), str(project.folder.resolve()), str(output),
        model.file.stem, model.name, view.file.stem, view.name,
    ]
    started = time.perf_counter()
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        return Preview(output=output, seconds=timeout, error=PreviewError(
            "Timeout", f"Building the model and view took longer than {timeout:g} seconds. Is there an endless loop?",
            None, None))

    if not result_file.exists():
        return Preview(output=output, seconds=time.perf_counter() - started, error=PreviewError(
            "WorkerCrash", f"The preview process stopped with exit code {completed.returncode}.", None, None,
            completed.stderr) if not _missing_arcade(completed.stderr) else _arcade_missing_error(python, completed.stderr))

    data = json.loads(result_file.read_text(encoding="utf-8"))
    preview = Preview(model_state=data["model"], seconds=data["seconds"], output=output)
    if data["error"]:
        preview.error = PreviewError(**data["error"])
        if preview.error.type == "ModuleNotFoundError" and _missing_arcade(preview.error.message):
            preview.error = _arcade_missing_error(python, preview.error.traceback)
    for item in data["sprites"]:
        preview.sprites.append(PreviewSprite(
            class_name=item["class"],
            center_x=item["center_x"], center_y=item["center_y"],
            width=item["width"], height=item["height"], angle=item["angle"],
            visible=item["visible"], alpha=item["alpha"],
            image=output / item["image"] if item["image"] else None,
            file=item["file"], line=item["line"], shapes=item.get("shapes", []),
        ))
    _link_placements(project, preview)
    return preview


def _designer_python() -> str | None:
    from .environment import designer_python  # environment imports scaffold, which is heavier
    return designer_python()


def _missing_arcade(text: str) -> bool:
    return re.search(r"No module named '(arcade|PIL)'", text or "") is not None


def _arcade_missing_error(python: str | None, traceback: str) -> PreviewError:
    return PreviewError(
        "ModuleNotFoundError",
        f"The game's Python ({python}) does not have arcade installed. "
        f"In PyCharm's Terminal, run: pip install {ARCADE_REQUIREMENT}", None, None, traceback)


def _link_placements(project: Project, preview: Preview) -> None:
    """Connect each sprite to the line of code that placed it, so the editor knows what to change."""
    if project.main_view is None:
        return
    view_file = project.classes[project.main_view].file.name
    for sprite in preview.sprites:
        if sprite.file != view_file or sprite.line is None:
            continue
        for placement in project.placements:
            if placement.view_class == sprite.class_name and placement.covers(sprite.line):
                sprite.placement = placement
                break
