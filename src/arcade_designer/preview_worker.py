"""Builds a project's model and main view and dumps the sprites. Runs in its own process.

Usage: python -I preview_worker.py <project folder> <output folder> <model module> <model class>
                                   <view module> <view class>

This file must not import anything from arcade_designer: it may run under the
student's own Python interpreter, where the designer is not installed. It writes
``preview.json`` and one PNG per sprite into the output folder.
"""

import json
import os
import sys
import time
import traceback
from pathlib import Path

MAX_REPR = 200


def main() -> None:
    folder, output, model_module, model_class, view_module, view_class = sys.argv[1:7]
    folder_path = Path(folder).resolve()
    output_path = Path(output)
    output_path.mkdir(parents=True, exist_ok=True)

    # Behave like running the game from its folder: imports and "assets/..." paths work.
    os.chdir(folder_path)
    sys.path.insert(0, str(folder_path))

    result: dict = {"sprites": [], "model": {}, "error": None}
    started = time.perf_counter()
    try:
        import arcade

        creation_sites: dict[int, tuple[str, int]] = {}
        original_init = arcade.Sprite.__init__

        def recording_init(self, *args, **kwargs):
            creation_sites[id(self)] = _creation_site(self, folder_path)
            original_init(self, *args, **kwargs)

        arcade.Sprite.__init__ = recording_init
        _forgive_font_names()

        model_type = getattr(__import__(model_module), model_class)
        view_type = getattr(__import__(view_module), view_class)
        model = model_type()
        view = view_type(model)
        view.refresh()

        result["model"] = _public_state(model)
        sprites = _sprites_of(view, arcade)
        shapes = _record_shapes(sprites, folder_path)
        for index, sprite in enumerate(sprites):
            image_file = None
            texture = sprite.texture
            if texture is not None and texture.image is not None:
                image_file = f"sprite_{index}.png"
                texture.image.save(output_path / image_file)
            file, line = creation_sites.get(id(sprite), (None, None))
            result["sprites"].append({
                "class": type(sprite).__name__,
                "center_x": float(sprite.center_x),
                "center_y": float(sprite.center_y),
                "width": float(sprite.width),
                "height": float(sprite.height),
                "angle": float(sprite.angle),
                "visible": bool(sprite.visible),
                "alpha": int(sprite.alpha),
                "image": image_file,
                "file": file,
                "line": line,
                "shapes": shapes.get(id(sprite), []),
            })
    except BaseException as error:  # student code may raise anything, even SystemExit
        result["error"] = _describe_error(error, folder_path)

    result["seconds"] = round(time.perf_counter() - started, 3)
    (output_path / "preview.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


SHAPES = ("rectangle", "rounded_rectangle", "ellipse", "circle", "line", "polygon", "regular_polygon",
          "text", "arc", "chord", "pieslice", "point")


FONT_FOLDERS = ("/System/Library/Fonts", "/Library/Fonts", "~/Library/Fonts",
                "/usr/share/fonts", "~/.local/share/fonts", "~/.fonts")


def _forgive_font_names() -> None:
    """``ImageFont.truetype("arial.ttf")`` works on Windows only: elsewhere the file is
    Arial.ttf, or missing. For the preview, find a font by name whatever its capitals, so
    code written on Windows still shows. (The designer warns about it: the game itself
    still needs a font that exists on every computer.)"""
    from PIL import ImageFont

    original = ImageFont.truetype

    def truetype(font=None, *args, **kwargs):
        try:
            return original(font, *args, **kwargs)
        except OSError:
            if not isinstance(font, str) or os.sep in font or "/" in font:
                raise
            wanted = font.lower()
            for folder in FONT_FOLDERS:
                for root, _, files in os.walk(os.path.expanduser(folder)):
                    for name in files:
                        if name.lower() == wanted:
                            return original(os.path.join(root, name), *args, **kwargs)
            raise

    ImageFont.truetype = truetype


def _record_shapes(sprites: list, folder: Path) -> dict[int, list[dict]]:
    """Refresh every sprite once more and note where each ImageDraw call in its code really drew.

    The result, per sprite, is a list of {"kind", "line", "bounds"}: bounds are
    (left, top, right, bottom) in the sprite's image, also for shapes whose position
    is computed from the model. Recording never changes what is drawn.
    """
    from PIL import ImageDraw

    recorded: dict[int, list[dict]] = {}
    current: list[dict] | None = None
    originals = {name: getattr(ImageDraw.ImageDraw, name) for name in SHAPES if hasattr(ImageDraw.ImageDraw, name)}

    def recorder(name, original):
        def method(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            caller = sys._getframe(1)
            if current is not None and _in_folder(caller.f_code.co_filename, folder):
                try:
                    bounds = _shape_bounds(self, name, args, kwargs)
                except Exception:  # an unusual call: the outline is only a help
                    bounds = None
                if bounds is not None:
                    current.append({"kind": name, "line": caller.f_lineno, "bounds": bounds})
            return result
        return method

    for name, original in originals.items():
        setattr(ImageDraw.ImageDraw, name, recorder(name, original))
    try:
        for sprite in sprites:
            refresh = getattr(sprite, "refresh", None)
            if callable(refresh):
                current = recorded.setdefault(id(sprite), [])
                try:
                    refresh()
                except Exception:
                    recorded[id(sprite)] = []
                current = None
    finally:
        for name, original in originals.items():
            setattr(ImageDraw.ImageDraw, name, original)
    return recorded


def _shape_bounds(draw, name: str, args: tuple, kwargs: dict) -> list[float] | None:
    xy = args[0] if args else kwargs.get("xy")
    if name == "circle":
        radius = args[1] if len(args) > 1 else kwargs["radius"]
        x, y = xy
        return [x - radius, y - radius, x + radius, y + radius]
    if name == "regular_polygon":
        x, y, radius = xy if len(xy) == 3 else (*xy[0], xy[1])
        return [x - radius, y - radius, x + radius, y + radius]
    if name == "text":
        text = args[1] if len(args) > 1 else kwargs.get("text", "")
        options = {k: kwargs[k] for k in ("font", "anchor", "spacing", "align", "direction", "features",
                                          "language", "stroke_width", "font_size") if k in kwargs}
        return list(draw.textbbox(xy, text, **options))
    points = _points(xy)
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def _points(xy) -> list[tuple[float, float]]:
    """Pillow's coordinate forms: [(x, y), ...] or [x, y, ...] -> a list of points."""
    values = list(xy)
    if values and isinstance(values[0], (tuple, list)):
        return [(float(p[0]), float(p[1])) for p in values]
    return [(float(values[i]), float(values[i + 1])) for i in range(0, len(values) - 1, 2)]


def _creation_site(sprite, folder: Path) -> tuple[str | None, int | None]:
    """The line in the project that called the subview's constructor."""
    frame = sys._getframe(2)
    while frame is not None:
        is_constructor = frame.f_code.co_name == "__init__" and frame.f_locals.get("self") is sprite
        if not is_constructor and _in_folder(frame.f_code.co_filename, folder):
            return Path(frame.f_code.co_filename).name, frame.f_lineno
        frame = frame.f_back
    return None, None


def _in_folder(filename: str, folder: Path) -> bool:
    try:
        return Path(filename).resolve().parent == folder
    except OSError:
        return False


def _sprites_of(view, arcade) -> list:
    """All sprites the main view owns: its SpriteLists and Sprite data members, in order."""
    sprites: list = []
    for value in vars(view).values():
        if isinstance(value, arcade.SpriteList):
            sprites.extend(value)
        elif isinstance(value, arcade.Sprite):
            sprites.append(value)
    return sprites


def _public_state(model) -> dict[str, str]:
    state = {}
    for name, value in vars(model).items():
        if not name.startswith("_"):
            text = repr(value)
            state[name] = text if len(text) <= MAX_REPR else text[:MAX_REPR] + "..."
    return state


def _describe_error(error: BaseException, folder: Path) -> dict:
    file, line = None, None
    for frame, line_number in traceback.walk_tb(error.__traceback__):
        if _in_folder(frame.f_code.co_filename, folder):
            file, line = Path(frame.f_code.co_filename).name, line_number
    if isinstance(error, SyntaxError) and error.filename and _in_folder(error.filename, folder):
        file, line = Path(error.filename).name, error.lineno
    return {
        "type": type(error).__name__,
        "message": str(error),
        "file": file,
        "line": line,
        "traceback": "".join(traceback.format_exception(error)),
    }


if __name__ == "__main__":
    main()
