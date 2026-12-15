"""What a subview draws: the image it starts from and the ImageDraw primitives in refresh().

The course draws subviews with Pillow (chapter 2 and 7.3.2)::

    def refresh(self):
        image = Image.new("RGBA", (self.sprite_width, self.sprite_height), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)
        draw.circle((cx, cy), radius, fill="blue")
        self.texture = arcade.Texture(image)

Coordinates are Pillow's: (0, 0) is the top-left corner of the sprite's image.

Each primitive the designer can edit has named *slots*: the numbers (and text)
that make up its call. A circle has ``x``, ``y`` and ``radius``; a rectangle
``left``, ``top``, ``right`` and ``bottom``; a text ``x``, ``y`` and ``text``.
A slot holds either a plain value, which the designer can drag, or an expression
that reads the model (``self.model.count * 5``), which follows the game.
"""

import ast
import re
from dataclasses import dataclass, field

import libcst as cst

# The ImageDraw methods the designer recognises, and the ones it can also create and edit.
PRIMITIVES = {"rectangle", "rounded_rectangle", "ellipse", "circle", "line", "polygon", "regular_polygon",
              "text", "arc", "chord", "pieslice", "point"}
EDITABLE = ("rectangle", "ellipse", "circle", "line", "text")

# The slots of each editable kind, in the order they appear in the call.
SLOT_NAMES = {
    "rectangle": ("left", "top", "right", "bottom"),
    "ellipse": ("left", "top", "right", "bottom"),
    "line": ("x1", "y1", "x2", "y2"),
    "circle": ("x", "y", "radius"),
    "text": ("x", "y", "text"),
}
X_SLOTS = {"left", "right", "x1", "x2", "x"}
Y_SLOTS = {"top", "bottom", "y1", "y2", "y"}


@dataclass
class Slot:
    """One value of a primitive: plain (a number, or a string for text) or an expression."""

    name: str
    code: str

    @property
    def value(self):
        """The plain number or string, or None when the slot is an expression."""
        try:
            value = ast.literal_eval(self.code)
        except (ValueError, SyntaxError):
            return None
        if self.name == "text":
            return value if isinstance(value, str) else None
        return value if _is_number(value) else None

    @property
    def plain(self) -> bool:
        return self.value is not None

    @property
    def positional(self) -> bool:
        return self.name in X_SLOTS or self.name in Y_SLOTS


@dataclass
class Primitive:
    index: int  # position among the primitives of this refresh(), in drawing order
    kind: str
    line: int
    arguments: list[str]  # positional arguments as code
    options: dict[str, str] = field(default_factory=dict)  # keyword arguments as code

    def _literal(self, position: int):
        if position >= len(self.arguments):
            return None
        try:
            return ast.literal_eval(self.arguments[position])
        except (ValueError, SyntaxError):
            return None

    @property
    def slots(self) -> dict[str, Slot] | None:
        """The named values of the call, or None when the designer does not understand its shape.

        Understood: ``(l, t, r, b)`` and ``((l, t), (r, b))`` for boxes and lines,
        ``(x, y), radius`` for circles and ``(x, y), text`` for text.
        """
        layout = _layout(self)
        if layout is None:
            return None
        _form, codes = layout
        return {name: Slot(name, code) for name, code in zip(SLOT_NAMES[self.kind], codes)}

    def arguments_with(self, values: dict[str, str]) -> list[str]:
        """The positional arguments as code after replacing some slots, in the form the code had."""
        layout = _layout(self)
        if layout is None:
            raise ValueError(f"The designer does not understand this {self.kind}.")
        form, codes = layout
        named = dict(zip(SLOT_NAMES[self.kind], codes))
        named.update(values)
        new = [named[name] for name in SLOT_NAMES[self.kind]]
        if form == "flat":
            first = [f"({', '.join(new[:4])})"]
        elif form == "pairs":
            first = [f"(({new[0]}, {new[1]}), ({new[2]}, {new[3]}))"]
        else:  # point + one more argument
            first = [f"({new[0]}, {new[1]})", new[2]]
        return first + self.arguments[len(first):]

    @property
    def movable(self) -> bool:
        """Every position slot is a plain number: the designer can drag the whole primitive."""
        slots = self.slots
        return bool(slots) and self.kind in EDITABLE and all(s.plain for s in slots.values() if s.positional)

    @property
    def bounds(self) -> tuple[float, float, float, float] | None:
        """(left, top, right, bottom) in the image, or None when computed in code."""
        first = self._literal(0)
        if self.kind == "circle":
            radius = self._literal(1)
            if _is_point(first) and _is_number(radius):
                return first[0] - radius, first[1] - radius, first[0] + radius, first[1] + radius
            return None
        if self.kind == "text":
            return (first[0], first[1], first[0], first[1]) if _is_point(first) else None
        if self.kind in ("rectangle", "ellipse", "line", "rounded_rectangle"):
            if isinstance(first, (tuple, list)) and len(first) == 4 and all(_is_number(v) for v in first):
                return tuple(float(v) for v in first)
            if isinstance(first, (tuple, list)) and len(first) == 2 and all(_is_point(p) for p in first):
                return (float(first[0][0]), float(first[0][1]), float(first[1][0]), float(first[1][1]))
        return None

    @property
    def extent(self) -> tuple[float, float, float, float] | None:
        """What the primitive covers on screen, normalised (left <= right): text gets an estimated size."""
        bounds = self.bounds
        if bounds is None:
            return None
        left, top, right, bottom = bounds
        if self.kind == "text":
            match = re.search(r"(\d+(?:\.\d+)?)\s*\)\s*$", self.options.get("font", ""))
            size = float(match.group(1)) if match else 11.0
            characters = len(self.text) if self.text is not None else 4
            return left, top, left + max(characters, 1) * size * 0.6, top + size * 1.2
        return min(left, right), min(top, bottom), max(left, right), max(top, bottom)

    @property
    def editable(self) -> bool:
        """The designer understands the call, so each slot can be edited (as a value or expression)."""
        return self.kind in EDITABLE and self.slots is not None

    @property
    def text(self) -> str | None:
        value = self._literal(1) if self.kind == "text" else None
        return value if isinstance(value, str) else None

    def color(self, name: str) -> str | None:
        """``fill``/``outline`` as a plain string ("blue", "#ff0000"), or None."""
        code = self.options.get(name)
        if code is None:
            return None
        try:
            value = ast.literal_eval(code)
        except (ValueError, SyntaxError):
            return None
        return value if isinstance(value, str) else None

    @property
    def width(self) -> int | None:
        code = self.options.get("width")
        return int(code) if code is not None and code.strip().isdigit() else None


@dataclass
class Drawing:
    draw_variable: str | None = None  # usually "draw"
    image_line: int | None = None  # the line that creates the image
    image_file: str | None = None  # "assets/ship.png" when the sprite starts from a picture
    texture_line: int | None = None  # self.texture = arcade.Texture(image)
    background_code: str | None = None  # Image.new's colour, as code: (255, 255, 255, 0), "navy", ...
    primitives: list[Primitive] = field(default_factory=list)
    local_names: list[str] = field(default_factory=list)  # variables refresh() assigns: radius = ...

    @property
    def background(self) -> str | None:
        """The background as a Pillow colour ("navy", "#102030"); None when transparent or computed."""
        if self.background_code is None:
            return None
        try:
            value = ast.literal_eval(self.background_code)
        except (ValueError, SyntaxError):
            return None
        if isinstance(value, str):
            return value
        if isinstance(value, tuple) and len(value) in (3, 4) and all(isinstance(v, int) for v in value):
            if len(value) == 4 and value[3] == 0:
                return None
            return "#{:02x}{:02x}{:02x}".format(*value[:3])
        return None

    @property
    def background_editable(self) -> bool:
        """A transparent or plain-colour background of an Image.new (not a picture)."""
        if self.image_file is not None or self.image_line is None:
            return False
        if self.background_code is None or self.background is not None:
            return True
        try:
            value = ast.literal_eval(self.background_code)
        except (ValueError, SyntaxError):
            return False
        return isinstance(value, tuple) and len(value) == 4 and value[3] == 0

    @property
    def understood(self) -> bool:
        """The designer can add primitives: it found the image, the draw object and the texture."""
        return None not in (self.draw_variable, self.image_line, self.texture_line)


def read_drawing(refresh: cst.FunctionDef, code, line) -> Drawing:
    """Read a subview's refresh(); ``code(node)`` and ``line(node)`` come from the analyzer."""
    drawing = Drawing()
    for statement in refresh.body.body:
        if not (isinstance(statement, cst.SimpleStatementLine) and len(statement.body) == 1):
            continue
        small = statement.body[0]
        if isinstance(small, cst.Assign) and len(small.targets) == 1:
            target = code(small.targets[0].target)
            value = code(small.value)
            if isinstance(small.targets[0].target, cst.Name) and target not in drawing.local_names:
                drawing.local_names.append(target)
            if value.startswith(("Image.new(", "Image.open(")):
                drawing.image_line = line(statement)
                if value.startswith("Image.new(") and isinstance(small.value, cst.Call) and len(small.value.args) >= 3:
                    drawing.background_code = code(small.value.args[2].value)
                if value.startswith("Image.open("):
                    call = _first_call(small.value)
                    if call is not None and call.args:
                        try:
                            drawing.image_file = ast.literal_eval(code(call.args[0].value))
                        except (ValueError, SyntaxError):
                            drawing.image_file = None
            elif value.startswith("ImageDraw.Draw("):
                drawing.draw_variable = target
            elif target == "self.texture":
                drawing.texture_line = line(statement)
        elif isinstance(small, cst.Expr) and isinstance(small.value, cst.Call) and drawing.draw_variable:
            call = small.value
            function = code(call.func)
            owner, _, method = function.rpartition(".")
            if owner == drawing.draw_variable and method in PRIMITIVES:
                drawing.primitives.append(Primitive(
                    index=len(drawing.primitives), kind=method, line=line(statement),
                    arguments=[code(a.value) for a in call.args if a.keyword is None],
                    options={a.keyword.value: code(a.value) for a in call.args if a.keyword is not None},
                ))
    return drawing


def _layout(primitive: Primitive) -> tuple[str, list[str]] | None:
    """("flat" | "pairs" | "point", the slot codes) for an editable primitive's call."""
    if primitive.kind not in SLOT_NAMES or not primitive.arguments:
        return None
    first = _elements(primitive.arguments[0])
    if primitive.kind in ("circle", "text"):
        if first is None or len(first) != 2 or len(primitive.arguments) < 2:
            return None
        return "point", first + [primitive.arguments[1]]
    if first is None:
        return None
    if len(first) == 4:
        return "flat", first
    if len(first) == 2:
        points = [_elements(code) for code in first]
        if all(p is not None and len(p) == 2 for p in points):
            return "pairs", points[0] + points[1]
    return None


def _elements(code: str) -> list[str] | None:
    """``(a, b + 1)`` -> ["a", "b + 1"]: the elements of a tuple or list literal, as code."""
    try:
        node = ast.parse(code.strip(), mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(node, (ast.Tuple, ast.List)):
        return None
    return [ast.get_source_segment(code.strip(), element) for element in node.elts]


def _first_call(node: cst.BaseExpression) -> cst.Call | None:
    """``Image.open("x.png").convert("RGBA")`` -> the ``Image.open(...)`` call."""
    while isinstance(node, cst.Call):
        inner = node.func.value if isinstance(node.func, cst.Attribute) else None
        if isinstance(inner, cst.Call):
            node = inner
        else:
            return node
    return None


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_point(value) -> bool:
    return isinstance(value, (tuple, list)) and len(value) == 2 and all(_is_number(v) for v in value)
