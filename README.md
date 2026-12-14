# Arcade Designer

A visual designer for Python Arcade games that reads and writes readable MVC code,
following the Arcade method of the course. See [docs/conventions.md](docs/conventions.md).

Status: phases 1–2: starter code, code analyzer and previewer, from the command line.
The visual editor comes later.

## Setup

```sh
python3.13 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## Usage

```sh
arcade-designer init mygame --title "My Game" --width 800 --height 600
arcade-designer inspect mygame --hints
arcade-designer preview mygame
```

`init` writes the starter code once (it refuses to run again in the same folder and never
overwrites files). `inspect` shows what the designer recognises in the code and which
course rules are broken; it exits with code 1 when there are errors.
