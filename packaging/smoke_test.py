"""Start the built app on a new game and check that it gets as far as a preview.

    python packaging/smoke_test.py [work folder]

The app (in smoke-test mode, see ``editor.app.main``) makes the game, its ``.venv`` with
arcade (this needs the internet), a game object with a shape, and a preview; then it saves
``shot.png`` and ``shot.txt`` in the work folder and quits. Exit code 0 means it all worked.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "Arcade Designer"


def app_binary() -> Path:
    if sys.platform == "darwin":
        return ROOT / "dist" / f"{NAME}.app" / "Contents" / "MacOS" / NAME
    return ROOT / "dist" / NAME / (f"{NAME}.exe" if sys.platform == "win32" else NAME)


def main() -> int:
    # The report holds pip's output, with characters a Windows console (cp1252) cannot show.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    work = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build" / "smoke").resolve()
    work.mkdir(parents=True, exist_ok=True)
    shot = work / "shot.png"
    for old in (shot, shot.with_suffix(".txt")):
        old.unlink(missing_ok=True)
    environment = {**os.environ, "ARCADE_DESIGNER_SMOKE_TEST": str(shot)}
    try:
        code = subprocess.run([str(app_binary()), str(work / "game")], env=environment, timeout=420).returncode
    except subprocess.TimeoutExpired:
        print("The app did not finish within 7 minutes.")
        return 1
    report = shot.with_suffix(".txt")
    if not report.exists():
        print(f"The app wrote no report (exit code {code}).")
        return 1
    text = report.read_text(encoding="utf-8")
    print(text)
    print(f"exit code {code}")
    return code if "result: ok" in text else 1


if __name__ == "__main__":
    sys.exit(main())
