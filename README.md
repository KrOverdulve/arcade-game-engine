# Arcade Designer

A visual designer for Python Arcade games that reads and writes readable MVC code,
following the Arcade method of the course.

* [docs/student-guide.md](docs/student-guide.md): how students use it
* [docs/conventions.md](docs/conventions.md): the code it reads and writes

Status: all planned phases (0–7) are done. Nesting views inside views is deliberately not supported yet.

## Setup

```sh
python3.13 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

Run the `pip install -e` line again after pulling changes that touch `pyproject.toml`
(for example new commands such as `arcade-designer-gui`).

## Usage

The visual editor:

```sh
arcade-designer-gui            # asks for a folder
arcade-designer-gui mygame     # opens a folder; offers to generate the starter code the first time
```

Drag game objects on the canvas, drag shapes (rectangle, ellipse, circle, line, text) onto them
and then move and resize those shapes inside the selected sprite,
choose pictures, edit model properties and bind keys, mouse events and `on_update` in the panels: every change is written into the code at once, and Undo/Redo takes designer changes back. A new game is also a git repository; the toolbar commits everything, and pulls and pushes when there is a remote. Edit the code in
PyCharm at the same time: the designer reloads when a `.py` file changes. Sprites whose
position is computed in code are shown with a lock and cannot be dragged. A new game gets
its own `.venv` with arcade (installed in the background), which PyCharm picks up as the
project interpreter. Previews and runs
use the game folder's `venv`/`.venv` (the PyCharm project's interpreter) when there is one,
else the designer's own Python; `"python": "/path/to/python"` in `.arcade_designer.json`
overrides both.

The same building blocks from the command line:

```sh
arcade-designer init mygame --title "My Game" --width 800 --height 600
arcade-designer inspect mygame --hints
arcade-designer preview mygame
```

`init` writes the starter code once (it refuses to run again in the same folder and never
overwrites files). `inspect` shows what the designer recognises in the code and which
course rules are broken; it exits with code 1 when there are errors.

## Distributing to students

### As an app (recommended)

```sh
.venv/bin/pip install -e '.[app]'
.venv/bin/python packaging/build_app.py       # dist/Arcade Designer.app (macOS) or dist/Arcade Designer/ (Windows), and a zip
.venv/bin/python packaging/smoke_test.py      # makes a game with the built app and previews it (needs the internet)
```

Build on the system you build for. GitHub Actions does it for you: `tests.yml` runs the
tests on every push, and `release.yml` runs when you push a tag such as `v0.2.0`. It builds
the app for macOS (Apple Silicon) and Windows, checks each built app with the smoke
test, and publishes the zips as a GitHub release. Each platform publishes its own zip as
soon as it is ready, so if one of them fails (or waits forever for a macOS runner), the
release still has the other; rerun the failed job later to add it. (Actions > Release > **Run workflow** builds
and checks the apps without releasing them; the zips are then under the run's Artifacts.)

```sh
git tag v0.2.0 && git push origin v0.2.0
```

The app (about 110 MB, 40 MB zipped) holds the designer, Qt and Python, but not arcade:
games never run inside the app. Students need Python 3.10 or newer installed (3.13 from
python.org is best); the app finds it, also when it is not on the PATH, and uses it to make
each game's `.venv` with arcade. `ARCADE_DESIGNER_PYTHON=/path/to/python` overrides the
search.

The app is not signed. On macOS, Gatekeeper says it "could not verify" the app; students
allow it once under System Settings > Privacy & Security > **Open Anyway** (right-click >
Open no longer works since macOS 15), or run
`xattr -dr com.apple.quarantine "/Applications/Arcade Designer.app"`. On Windows, SmartScreen
asks for **More info > Run anyway**. Signing needs an Apple Developer account and a Windows code
signing certificate.

There is no app for Intel Macs; students with one use the Python package below.

### As a Python package

For students who prefer pip, build a wheel (or publish it on a package index):

```sh
.venv/bin/pip wheel --no-deps -w dist .
```

The designer is installed **once**, in its own environment, apart from the games. Each game
gets its own `.venv` with only arcade in it: the designer makes it when it creates the game,
PyCharm uses it as the project interpreter, and the designer previews and runs the game with
it. Students install the designer, for example, with:

```sh
python3.13 -m venv ~/arcade-designer                                  # Windows: py -3.13 -m venv %USERPROFILE%\arcade-designer
~/arcade-designer/bin/pip install arcade_designer-0.1.0-py3-none-any.whl
~/arcade-designer/bin/arcade-designer-gui                              # Windows: %USERPROFILE%\arcade-designer\Scripts\arcade-designer-gui
```

(`pipx install arcade_designer-0.1.0-py3-none-any.whl` does the same, for students who have pipx.)

## Architecture

| Module | Role |
|--------|------|
| `analyzer.py` | reads the code (libcst): roles, placements, window, events, rule checks |
| `drawing.py` | reads what each subview draws in `refresh()` |
| `preview.py`, `preview_worker.py` | runs model and main view in a separate process, returns sprites as PNGs |
| `codewriter.py` | small, targeted edits; all edits of one operation are written together or not at all |
| `scaffold.py`, `templates/` | starter code and new game objects |
| `editor/` | the PySide6 editor: canvas, panels, dialogs |
| `history.py` | undo and redo of the designer's own edits |
| `gitrepo.py` | commit everything, pull and push |
| `recent.py` | the recent games, so the designer reopens the last one |
| `environment.py` | creates a game's `.venv` with arcade |
| `view_expressions.py` | checks and suggests shape values that follow the model |

The code in the project folder is always the source of truth: the editor never keeps a
model of its own, it analyses and previews the files again after every change.
