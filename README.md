# Arcade Designer

A visual designer for Python Arcade games that reads and writes readable MVC code,
following the Arcade method of the course. See [docs/conventions.md](docs/conventions.md).

Status: phases 1–6: starter code, code analyzer, previewer, code writer, the visual editor with
events, drawing primitives and pictures.

## Setup

```sh
python3.13 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## Usage

The visual editor:

```sh
arcade-designer-gui            # asks for a folder
arcade-designer-gui mygame     # opens a folder; offers to generate the starter code the first time
```

Drag game objects on the canvas, drag shapes (rectangle, ellipse, circle, line, text) onto them,
choose pictures, edit model properties and bind keys, mouse events and `on_update` in the panels: every change is written into the code at once. Edit the code in
PyCharm at the same time: the designer reloads when a `.py` file changes. Sprites whose
position is computed in code are shown with a lock and cannot be dragged. To preview and run
with another Python (e.g. the PyCharm project's virtual environment), add
`"python": "/path/to/python"` to `.arcade_designer.json`.

The same building blocks from the command line:

```sh
arcade-designer init mygame --title "My Game" --width 800 --height 600
arcade-designer inspect mygame --hints
arcade-designer preview mygame
```

`init` writes the starter code once (it refuses to run again in the same folder and never
overwrites files). `inspect` shows what the designer recognises in the code and which
course rules are broken; it exits with code 1 when there are errors.
