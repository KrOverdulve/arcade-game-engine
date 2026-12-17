# Arcade Designer: student guide

The Arcade Designer helps you build a game with the Arcade method: Model, View and
Controller. You place game objects, draw them, give them properties and connect keys and
the mouse to them, and the designer writes the Python code for you, the way you learned it
in the course. **The code is the real thing.** You can change it in PyCharm whenever you
want; the designer reads your code again every time you save.

## 1. Install

You need **Python 3.13** (from [python.org](https://www.python.org/downloads/); on Windows,
tick *Add python.exe to PATH*) and **PyCharm**. Then install the designer **once**; it is not
part of your games.

**The app (easiest).** Your teacher gives you a zip, such as
`Arcade-Designer-0.1.3-macOS-arm64.zip` or `Arcade-Designer-0.1.3-Windows-x64.zip`.

* **macOS** (a Mac with an Apple M1 or newer chip; on an older Intel Mac, use pip below):
  unzip it and drag **Arcade Designer** into **Applications**. The app is not signed by
  Apple, so the first time macOS says it *could not verify* it. Click **Done**, open
  **System Settings > Privacy & Security**, scroll down to "Arcade Designer was blocked" and
  click **Open Anyway** (and enter your password). From then on it opens normally.
  (Or, in Terminal: `xattr -dr com.apple.quarantine "/Applications/Arcade Designer.app"`.)
* **Windows:** unzip it, for example into your Documents, and start
  **Arcade Designer.exe** in the folder. If Windows warns you, click **More info > Run anyway**.

**Or with pip,** if your teacher gives you a file such as `arcade_designer-0.1.3-py3-none-any.whl`.
In a terminal, in the folder with that file:

```sh
python3.13 -m venv ~/arcade-designer                                    # Windows: py -3.13 -m venv %USERPROFILE%\arcade-designer
~/arcade-designer/bin/pip install arcade_designer-0.1.3-py3-none-any.whl  # Windows: %USERPROFILE%\arcade-designer\Scripts\pip ...
```

and start it with `~/arcade-designer/bin/arcade-designer-gui`
(Windows: `%USERPROFILE%\arcade-designer\Scripts\arcade-designer-gui`).

You do not install anything into your games yourself: every game gets its own `.venv` with
arcade (see below), and PyCharm uses that one when you open the game's folder.

## 2. Start a new game

Open the designer on an empty folder (or an empty PyCharm project). It asks whether it
may generate the starter code. Say yes and you get:

| File | Class | What it is |
|------|-------|------------|
| `game_model.py` | `GameModel` | the model: all game objects and rules |
| `game_view.py` | `GameView` | the main view: draws all sprites |
| `game_controller.py` | `GameController` | the window: reacts to keys and the mouse; run this file |
| `assets/` | | pictures and the font `DejaVuSans.ttf` |
| `.venv/` | | the game's own Python, with arcade installed |

The designer makes `.venv` and installs arcade into it in the background (it needs the
internet; see **Game output**). When you open the folder in PyCharm, PyCharm uses that
same `.venv`, so the game runs the same in both. A folder without one gets a
**Create .venv with arcade** button in the status bar.

The designer only asks this once per folder (it remembers it in `.arcade_designer.json`).
A folder that already has code is opened as it is.

The next time you start the designer, it opens the game you had open last. The little
arrow next to **Open folder** lists your recent games, so you can switch between them.

## 3. The screen

* **Canvas** (middle): your game window as it will look. It really runs your model and
  views to draw it, so what you see is what your code draws.
* **Hierarchy** (left): the window, the main view with its sprites, and the model classes.
* **Shapes** (left): shapes to drag onto a sprite.
* **Properties** (right): everything about what you selected.
* **Events / Issues / Game output** (bottom): your key and mouse bindings, problems in
  your code, and what the game prints when you run it.

## 4. Game objects

**Add game object** asks for a name, such as `Player`. You get two new classes:

* `Player` in `player.py`: the model. Pure Python, no arcade (rule 1).
* `PlayerView` in `player_view.py`: a sprite that draws a `Player` with Pillow.

`GameModel` gets a `player`, and `GameView` places a `PlayerView` in the window.
Tick **Fill the window** to make it exactly as big as the window, such as a background
(a game object that already exists has a **Fill the window** button). It keeps filling
the window when you change the window's size in the designer.

* **Move** a sprite by dragging it; **resize** it with the square in its bottom-right
  corner. The numbers in `game_view.py` change with it.
* **Borders catch what you drag:** bring an edge close to the window's border (or a
  shape's edge close to its sprite's border) and it lands exactly on it, also with
  snapping off. Drag a corner onto the border's corner and it gets exactly that size.
* Select a sprite to see its **position and size**, its **drawing** and its **model**.

## 5. Model properties and methods

In the properties of a game object (or of `GameModel`), **Add property** asks for a name, a
type and a start value. The designer adds `lives: int` at the top of the class and
`self.lives = 3` in `__init__`, as in chapter 5.7. Change the start value in the table.
**Add method** adds an empty method for you to fill in.

Model properties describe the game, not the screen: a row and a column, a score, a speed.
Never pixels or colours (rule 1).

## 6. Drawing

Drag a **Rectangle, Ellipse, Circle, Line or Text** from the Shapes panel onto a sprite.
Once the sprite is selected, its shapes get a pink dotted outline. **Click a shape** to
select it and **drag** it to move it; drag one of its white **handles** to make it bigger
or smaller (a line has a handle at each end). **Shift-drag** moves the whole sprite
instead. A shape that fills the whole sprite, like a background, is only dragged after you
select it in the **Drawing** list. The list also lets you type its position, colours, line
width or text. Coordinates are pixels in the sprite's own image, from its top-left corner, exactly
like `draw.rectangle(...)` in Pillow.

**Delete a shape:** select it and press **Delete** (or Backspace) on the canvas, or click
**Delete this …** under the Drawing list. With a sprite selected and no shape, Delete
removes the game object (the designer asks first).

**Picture: Choose…** lets the sprite start from a picture (it is copied into `assets/`).
Shapes are drawn on top of it.

**Background** gives the sprite a colour to start from, under its shapes; **×** makes it
transparent again. It is the last argument of `Image.new(...)` in `refresh()`.

**A shape that follows the model.** Every number of a shape (a circle's centre x, centre y
and radius; a rectangle's left, top, right and bottom) and the text of a Text can also be an
expression. Type `=` and the expression, for example `= self.model.count * 5` for the
radius: the circle grows with `count`. Start typing and the designer suggests what you can
use (Ctrl+Space shows the list): the model's properties, the view's own members, the
variables of `refresh()` and `int float str round abs min max len`. For a text,
`= self.model.score` is written as `str(self.model.score)`. The code becomes:

```python
draw.circle((50, 50), self.model.count * 5, fill="red")
```

The view only reads the model (rule 2), so calling a method such as
`self.model.reset()` is refused, and a property that does not exist is reported at once.
On the canvas you can still drag what is a plain number: a circle with a computed radius
moves, but its size follows the model. Shapes the designer does not understand (in a loop,
for example) show a 🔒: change them in the code.

## 7. Events

**Bind event** (in the Events panel) connects something the player does to a method of the model:

| When | Code |
|------|------|
| Key pressed / released | `if symbol == arcade.key.LEFT:` in `on_key_press` / `on_key_release` |
| Mouse button pressed / released | `if button == arcade.MOUSE_BUTTON_LEFT:` |
| Mouse moved / dragged | `on_mouse_motion` / `on_mouse_drag` |
| Every frame | `if self.my_model.tick(delta_time):` in `on_update` (course 7.7) |

Choose an existing method, or type a new name: the designer then creates an empty method
in the model for you, for example `player.move_left`. The controller only calls the model
and then refreshes the view (rules 6 and 7); the real work goes in the model method.

`tick(self, delta_time: float) -> bool` must return `True` when something changed, so the
view is refreshed.

**The mouse position.** Mouse events know where the mouse is, in pixels. The model never
works with pixels (rule 3): tick **Pass the mouse position, translated by the view** and
the controller first asks the main view to translate:

```python
model_x, model_y = self.my_view.model_position(x, y)
self.my_model.walker.follow(model_x, model_y)
```

The designer writes `model_position` in your main view, but you decide what it returns:
for example the column and row under the mouse in a game on a grid. Until you change it,
the Issues panel reminds you that it still returns the pixels.

## 8. Run your game

**▶ Run game** starts `game_controller.py`; what it prints appears under **Game output**.
You can also run it from PyCharm as always.

## 9. Working together with PyCharm

* Change any code you like in PyCharm. When you save, the designer reads it again.
* The designer changes only the lines it needs to and keeps your comments and code.
* Removing a game object or a binding never deletes the methods you wrote. The designer
  asks before it deletes a file.
* A sprite whose position you compute in code (for example in a loop, or `width / 2`)
  shows a 🔒 and cannot be dragged: change it in the code.
* **Open in PyCharm** buttons and double-clicks on issues jump to the right line. PyCharm
  opens your game's folder as a project (the first time it makes one for it), and the file
  inside that project.

### Undo

**↶ Undo** (Ctrl+Z, ⌘Z on a Mac) takes back the designer's last change to your code, and
**↷ Redo** puts it back. It only undoes what the designer did: if you changed the same file in
PyCharm since then, the designer will not throw your work away and says so. Use PyCharm's
own undo for code you typed there.

### Git

A new game starts as a git repository with a first commit ("Start of the game"). For a
folder that is not a repository yet, click **Start using git**. Once it is one, the
toolbar shows:

* **Commit changes…** when something changed. It always commits *everything* in the folder
  (new, changed and deleted files) with the message you type. Your `.venv` and caches are
  never committed: the designer keeps them in `.gitignore`.
* **Pull** and **Push** when the repository has a remote (for example on GitHub). Pull gets
  the commits of others (commit your own changes first); Push sends yours. What git answers
  appears under **Game output**. Logging in, merge conflicts and everything else: use
  PyCharm's Git menu.

## 10. Issues

The **Issues** tab checks the course rules, for example:

* *Rule 1: the model must not know about arcade*: remove `import arcade` from the model.
* *Rule 2: the view only reads the model*: a view changes `self.model...`; move that to a
  model method.
* *Rule 7: the controller changes the model only through methods*: call a method instead
  of assigning `self.my_model.score = 0`.
* *Expose `x` at the top of the class with a type hint* (5.7.1).

When your code crashes, a red bar shows the error and the canvas keeps the last picture
that worked. Double-click the issue to go to the line.

## 11. Problems?

* **The canvas stays empty or shows an old picture:** look at the red bar and the
  Issues tab: your model or view probably raises an error.
* **"Building the model and view took longer than 10 seconds":** there is an endless loop
  in a constructor or in `refresh()`.
* **Fonts:** use `"assets/DejaVuSans.ttf"`. `"arial.ttf"` does not exist on macOS.
* **Which Python:** the designer previews and runs your game with the same Python as
  PyCharm: the `venv` (or `.venv`) in your game folder. The status bar shows which one.
  When that Python has no arcade, the Issues panel says so: run
  `pip install arcade==4.0.0.dev7` in PyCharm's Terminal. Without a venv the designer uses
  its own Python. To pick another one, add `"python": "path/to/python"` to
  `.arcade_designer.json`.
