"""Every command-line program the designer starts must not open a terminal window on Windows."""

import ast
from pathlib import Path

SOURCE = Path(__file__).parent.parent / "src" / "arcade_designer"
STARTS = {"run", "Popen", "call", "check_call", "check_output"}


def test_every_subprocess_passes_no_window():
    missing = []
    for file in SOURCE.rglob("*.py"):
        if file.name == "preview_worker.py":
            continue  # runs inside the game's own Python, and starts nothing
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                    and node.func.attr in STARTS):
                if not any(k.arg is None and isinstance(k.value, ast.Name) and k.value.id == "NO_WINDOW"
                           for k in node.keywords):
                    missing.append(f"{file.relative_to(SOURCE)}:{node.lineno}")
    assert not missing, f"subprocess calls without **NO_WINDOW (a terminal flickers on Windows): {missing}"
