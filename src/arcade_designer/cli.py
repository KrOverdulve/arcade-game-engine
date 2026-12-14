"""Command line: ``arcade-designer init <folder>`` and ``arcade-designer inspect <folder>``."""

import argparse
import sys
from pathlib import Path

from .analyzer import Project, Role, Severity, analyze
from .scaffold import ScaffoldError, init_project


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arcade-designer", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create the starter code in a folder")
    init.add_argument("folder", type=Path)
    init.add_argument("--title", default="My Game")
    init.add_argument("--width", type=int, default=800)
    init.add_argument("--height", type=int, default=600)

    inspect = commands.add_parser("inspect", help="show what the designer recognises in a folder")
    inspect.add_argument("folder", type=Path)
    inspect.add_argument("--hints", action="store_true", help="also show style hints")

    args = parser.parse_args(argv)
    if args.command == "init":
        try:
            written = init_project(args.folder, title=args.title, width=args.width, height=args.height)
        except ScaffoldError as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        for path in written:
            print(f"created {path}")
        return 0

    project = analyze(args.folder)
    print(format_project(project, show_hints=args.hints))
    return 1 if project.has_errors else 0


def format_project(project: Project, *, show_hints: bool = False) -> str:
    lines: list[str] = [f"Project {project.folder}"]

    window = project.window
    if project.controller:
        lines.append(f"  Controller  {project.controller}: {window.width} x {window.height}, title {window.title}")
        if window.options:
            lines.append("              " + ", ".join(f"{k}={v}" for k, v in window.options.items()))
        if window.background:
            lines.append(f"              background {window.background}")
    lines.append(f"  Main model  {project.main_model}")
    lines.append(f"  Main view   {project.main_view}")

    for info in project.by_role(Role.MODEL):
        lines.append(f"  Model       {info.name}  ({info.file.name})")
        for member in info.members.values():
            initial = info.init_assignments.get(member.name, "?")
            lines.append(f"                {member.name}: {member.type} = {initial}")
        for method in info.methods.values():
            if method.name != "__init__":
                returns = f" -> {method.returns}" if method.returns else ""
                lines.append(f"                {method.name}({', '.join(method.params)}){returns}")

    for info in project.by_role(Role.SUBVIEW):
        model = info.members["model"].type if "model" in info.members else "?"
        lines.append(f"  Subview     {info.name}  shows {model}  ({info.file.name})")

    for placement in project.placements:
        if placement.computed:
            where = "computed in code"
        else:
            lock = "" if placement.movable else "  [locked]"
            where = f"at ({placement.center_x}, {placement.center_y}){lock}"
        size = f"{placement.width} x {placement.height}"
        lines.append(f"  Placed      {placement.view_class} {size} {where}  (line {placement.line})")

    for handler in project.handlers.values():
        if handler.name == "on_draw":
            continue
        lines.append(f"  Event       {handler.name}")
        for branch in handler.branches:
            trigger = branch.key or branch.mouse_button or branch.condition or f"({branch.kind})"
            calls = ", ".join(f"{c}()" for c in branch.model_calls) or "-"
            lines.append(f"                {branch.kind:6} {trigger}: {calls}")

    shown = [i for i in project.issues if show_hints or i.severity != Severity.HINT]
    if shown:
        lines.append("  Issues")
        lines.extend(f"    {issue}" for issue in shown)
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
