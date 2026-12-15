# Code conventions

The designer reads and writes code that follows the *Arcade method* from the course
(chapters 5.7 and 7). The code in the project folder is the single source of truth:
the designer never regenerates a whole file, it only makes small, targeted edits and
leaves everything else exactly as the student wrote it.

Target: Python 3.13, `arcade==4.0.0.dev7`, Pillow.

## Project layout

One class per file, named after the class in snake_case (`PlayerShip` → `player_ship.py`),
all in one flat folder:

```
mygame/
├── game_model.py          GameModel           main model: owns all game object models
├── game_view.py           GameView            main view: owns all subviews in a SpriteList
├── game_controller.py     GameController      arcade.Window + the main block
├── player.py              Player              a game object's model
├── player_view.py         PlayerView          its subview (arcade.Sprite)
├── assets/                fonts and images (DejaVuSans.ttf is always there)
└── .arcade_designer.json  marker file: the starter code was generated
```

A game object called `PlayerShip` gives `player_ship.py` / `PlayerShip`,
`player_ship_view.py` / `PlayerShipView`, the attribute `GameModel.player_ship` and the
local variable `player_ship_view` in `GameView.__init__`. Names start with a capital
letter and contain only letters and digits; `GameModel`, `GameView` and
`GameController` are reserved.

## Rules the code must follow

From the course (the designer reports violations):

| # | Rule |
|---|------|
| 5.7.1 | Public data members are exposed at the top of the class with a type hint. |
| 5.7.2 | Parameters and return values have type hints; `-> None` is left out. |
| 5.7.3 | Optional values: `X \| None`, tested with `if x:`. |
| 1 | The model imports neither arcade nor PIL, and works in domain units, never pixels or colours. |
| 2 | The view reads the model and never changes it. |
| 3 | Coordinate conversions belong in the view. |
| 4 | The main view is a plain class with a `SpriteList`, `refresh()` and `draw()`. Subviews inherit from `arcade.Sprite` and have no `draw()`. |
| 5 | Every subview has `refresh()` and calls it at the end of `__init__`. |
| 6 | The controller inherits from `arcade.Window`, owns `my_model` and `my_view` (never `view`), and defines `on_draw()`. |
| 7 | The controller changes the model only through methods. |

Added for the designer:

* **Nesting is not supported (for now).** The main view holds the subviews; subviews
  are plain sprites without children.
* The main view always uses `sprites: arcade.SpriteList` (the designer also reads the
  course's single-sprite variant `sprite: SubView`).
* Fonts and images come from `assets/`. Never `"arial.ttf"`: it does not exist on macOS.
* The model's constructor takes no arguments (or only ones with defaults) and the main
  view's constructor takes only the model, so the designer can build them for its preview.
* `refresh()` is fast and has no side effects (no files, no network, no model changes).

## What the designer can edit

The designer can drag or resize a subview only when its position and size are plain
numbers, written in the main view's `__init__`:

```python
player_view = PlayerView(self.model.player, 60, 40)   # size: editable
player_view.center_x = 120                             # position: editable
player_view.center_y = 80
self.sprites.append(player_view)
```

Subviews whose position is computed (`width / 2`, inside a loop or an `if`) are shown
in the preview but locked, with a pointer to the line that places them. Square subviews
with a single `size` parameter (like `DotsView` in the course) are supported.

Event handlers are read as `if`/`elif`/`else` chains:

```python
def on_key_press(self, symbol: int, modifiers: int):
    if symbol == arcade.key.ESCAPE:
        self.my_model.reset()
    elif symbol == arcade.key.UP:
        self.my_model.increment()
    self.my_view.refresh()
```

Recognised conditions: `symbol == arcade.key.X`, `button == arcade.MOUSE_BUTTON_X` and,
in `on_mouse_drag`, `buttons & arcade.MOUSE_BUTTON_X`. Other conditions are shown as text.

Mouse movement has no condition: the call runs every time, before one refresh at the end.
The model never sees pixels (rules 1 and 3). A mouse event that passes its position on lets
the **main view** translate it first; the controller then passes the result, in the
model's units, to the model:

```python
def on_mouse_motion(self, x: int, y: int, dx: int, dy: int):
    model_x, model_y = self.my_view.model_position(x, y)
    self.my_model.walker.follow(model_x, model_y)
    self.my_view.refresh()
```

The view only translates; it changes nothing (rule 2), and the controller stays the only
one that calls the model (rules 6 and 7). Several calls in one branch share one
translation. The designer creates a missing translation method in the main view as a
stub that the student finishes, and reports it as a hint while it still returns the
pixels unchanged:

```python
def model_position(self, x: int, y: int) -> tuple[float, float]:
    # x and y are pixels in the window: return that place in the model's units,
    # for example a column and a row. The model never sees pixels (rule 3).
    return x, y
```

A model call in a mouse handler that gets `x` or `y` directly is reported as a rule 3
warning, also in code the student wrote.

A binding to a method that does not exist yet creates a stub in the model: `def name(self):
pass`, `def name(self, x: float, y: float): pass` with a translated mouse position, or
`def tick(self, delta_time: float) -> bool: return False` for `on_update`. Removing a binding
never removes the method: it may hold the student's work. `on_update` follows the course (7.7):

```python
def on_update(self, delta_time: float):
    if self.my_model.tick(delta_time):
        self.my_view.refresh()
```

## Drawing

A subview draws itself in `refresh()` with Pillow, as in the course. The designer recognises:

```python
def refresh(self):
    image = Image.new("RGBA", (self.sprite_width, self.sprite_height), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 30, 80, 130), fill="silver")
    draw.circle((40, 10), 10, fill="red")
    draw.text((45, 80), "GO", fill="black", font=ImageFont.truetype("assets/DejaVuSans.ttf", 18))

    self.texture = arcade.Texture(image)
```

* Coordinates are Pillow's: pixels in the sprite's image, from its top-left corner.
* Each editable primitive has named slots: `left top right bottom` (rectangle, ellipse),
  `x1 y1 x2 y2` (line), `x y radius` (circle), `x y text` (text). A slot is a plain value
  or an expression (`draw.circle((50, 50), self.model.count * 5)`). Expressions the
  designer writes may read `self.model...` properties, the view's members and refresh()'s
  variables, with arithmetic and `int float str round abs min max len`; method calls are
  refused (rule 2). Dragging changes only plain slots.
* The preview records where each ImageDraw call really drew, so computed shapes get a
  correct outline on the canvas.
* New shapes go just before `self.texture = ...`, so they are drawn on top.
* Shapes with plain numbers can be edited; shapes that depend on the model
  (`draw.circle(..., self.model.teller * 2, ...)`) or are drawn in a loop are shown but
  left to the code. Their colours can still be changed when they are plain strings.
* A picture is copied into `assets/` and replaces `Image.new(...)`:
  `image = Image.open("assets/rocket.png").convert("RGBA").resize((self.sprite_width, self.sprite_height))`.
  Shapes are drawn on top of it.

## Generated files

The templates are in `src/arcade_designer/templates/`:

* `game_model.py.tmpl`, `game_view.py.tmpl`, `game_controller.py.tmpl`: starter code
* `objectmodel.py.tmpl`, `objectview.py.tmpl`: a new game object
