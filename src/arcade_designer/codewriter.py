"""Small, targeted edits to the student's code.

Every operation reads the current code, changes only what it must (with libcst,
so comments and formatting survive) and collects the new file contents in a
:class:`ChangeSet`. Nothing touches the disk until ``ChangeSet.apply()``, so an
operation that fails halfway changes nothing. After applying, analyse the
project again: the code is the source of truth.
"""

import keyword
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import libcst as cst

from . import naming, view_expressions
from .analyzer import ClassInfo, Placement, Project, Role
from .drawing import EDITABLE, PRIMITIVES
from .scaffold import render_template


BLANK = cst.EmptyLine(indent=False)  # a blank line without trailing spaces


class EditError(Exception):
    """The edit cannot be made safely; the message is meant for the student."""


@dataclass
class ChangeSet:
    files: dict[Path, str] = field(default_factory=dict)
    created: set[Path] = field(default_factory=set)
    copies: list[tuple[Path, Path]] = field(default_factory=list)  # (source, target), e.g. images into assets/

    def read(self, path: Path) -> str:
        if path in self.files:
            return self.files[path]
        return path.read_text(encoding="utf-8")

    def write(self, path: Path, text: str) -> None:
        self.files[path] = text

    def create(self, path: Path, text: str) -> None:
        if path.exists() or path in self.files:
            raise EditError(f"{path.name} already exists.")
        self.files[path] = text
        self.created.add(path)

    def copy(self, source: Path, target: Path) -> None:
        self.copies.append((source, target))

    def apply(self) -> list[Path]:
        for path in self.created:
            if path.exists():
                raise EditError(f"{path.name} already exists.")
        for source, target in self.copies:
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                shutil.copyfile(source, target)
        for path, text in self.files.items():
            path.write_text(text, encoding="utf-8")
        return list(self.files)


# ======================================================================= helpers


def _number(value: float) -> str:
    value = float(value)
    return str(int(value)) if value.is_integer() else repr(round(value, 2))


def _is_number(node: cst.BaseExpression) -> bool:
    if isinstance(node, cst.UnaryOperation) and isinstance(node.operator, cst.Minus):
        node = node.expression
    return isinstance(node, (cst.Integer, cst.Float))


def _check_identifier(name: str, what: str) -> None:
    if not name.isidentifier() or keyword.iskeyword(name):
        raise EditError(f"{name!r} is not a valid {what} name.")


def _check_expression(text: str, what: str) -> cst.BaseExpression:
    try:
        return cst.parse_expression(text)
    except cst.ParserSyntaxError:
        raise EditError(f"{text!r} is not a valid {what}.") from None


def _statement(code: str, blank_before: bool = False) -> cst.BaseStatement:
    node = cst.parse_statement(code if code.endswith("\n") else code + "\n")
    if blank_before:
        node = node.with_changes(leading_lines=[BLANK])
    return node


def _code(module: cst.Module, node: cst.CSTNode) -> str:
    return module.code_for_node(node).strip()


def _find_class(module: cst.Module, name: str) -> cst.ClassDef:
    for statement in module.body:
        if isinstance(statement, cst.ClassDef) and statement.name.value == name:
            return statement
    raise EditError(f"Class {name} not found.")


def _find_method(cls: cst.ClassDef, name: str) -> cst.FunctionDef | None:
    for statement in cls.body.body:
        if isinstance(statement, cst.FunctionDef) and statement.name.value == name:
            return statement
    return None


def _small(statement: cst.CSTNode) -> cst.BaseSmallStatement | None:
    """The only small statement on a simple line, e.g. the Assign in ``x = 1``."""
    if isinstance(statement, cst.SimpleStatementLine) and len(statement.body) == 1:
        return statement.body[0]
    return None


def _is_pass_only(block: cst.BaseSuite) -> bool:
    return (isinstance(block, cst.IndentedBlock) and len(block.body) == 1
            and isinstance(_small(block.body[0]), cst.Pass))


def _set_body(node: cst.FunctionDef | cst.ClassDef | cst.If | cst.Else,
              statements: list[cst.BaseStatement]) -> cst.CSTNode:
    if not statements:
        statements = [_statement("pass")]
    return node.with_changes(body=node.body.with_changes(body=tuple(statements)))


def _assign_target(module: cst.Module, statement: cst.CSTNode) -> tuple[str, cst.Assign] | None:
    small = _small(statement)
    if isinstance(small, cst.Assign) and len(small.targets) == 1:
        return _code(module, small.targets[0].target), small
    return None


def _ensure_import(module: cst.Module, from_module: str, name: str) -> cst.Module:
    last_import = -1
    same_module = None
    for index, statement in enumerate(module.body):
        small = _small(statement)
        if isinstance(small, (cst.Import, cst.ImportFrom)):
            last_import = index
            if (isinstance(small, cst.ImportFrom) and small.module is not None
                    and _code(module, small.module) == from_module
                    and not isinstance(small.names, cst.ImportStar)):
                if any(alias.name.value == name for alias in small.names):
                    return module
                same_module = (statement, small)
    if same_module is not None:  # from PIL import Image, ImageDraw -> ..., ImageFont
        statement, small = same_module
        names = list(small.names)
        names[-1] = names[-1].with_changes(comma=cst.Comma(whitespace_after=cst.SimpleWhitespace(" ")))
        names.append(cst.ImportAlias(name=cst.Name(name)))
        return module.deep_replace(statement, statement.with_changes(body=[small.with_changes(names=names)]))
    new_import = _statement(f"from {from_module} import {name}")
    body = list(module.body)
    body.insert(last_import + 1, new_import)
    if last_import == -1 and len(body) > 1:
        # PEP 8: two blank lines between the imports and the first class.
        following = body[1]
        if isinstance(following, (cst.ClassDef, cst.FunctionDef)) and len(following.leading_lines) < 2:
            body[1] = following.with_changes(leading_lines=[BLANK, BLANK])
    return module.with_changes(body=body)


def _remove_import(module: cst.Module, from_module: str, name: str) -> cst.Module:
    body: list[cst.CSTNode] = []
    for statement in module.body:
        small = _small(statement)
        if (isinstance(small, cst.ImportFrom) and small.module is not None
                and _code(module, small.module) == from_module and not isinstance(small.names, cst.ImportStar)):
            remaining = [alias for alias in small.names if alias.name.value != name]
            if not remaining:
                continue
            if len(remaining) != len(small.names):
                remaining[-1] = remaining[-1].with_changes(comma=cst.MaybeSentinel.DEFAULT)
                statement = statement.with_changes(body=[small.with_changes(names=remaining)])
        body.append(statement)
    if body and module.body and body[0] is not module.body[0] and isinstance(body[0], cst.ClassDef):
        body[0] = body[0].with_changes(leading_lines=[])
    return module.with_changes(body=body)


def _edit_class(changes: ChangeSet, info: ClassInfo, edit) -> None:
    """Apply ``edit(module, class_node) -> module`` to the file holding ``info``."""
    module = cst.parse_module(changes.read(info.file))
    module = edit(module, _find_class(module, info.name))
    changes.write(info.file, module.code)


def _class(project: Project, name: str, role: Role | None = None) -> ClassInfo:
    info = project.classes.get(name)
    if info is None:
        raise EditError(f"Class {name} not found.")
    if role is not None and info.role != role:
        raise EditError(f"{name} is not a {role}.")
    return info


# ======================================================================= window


def set_window(
    changes: ChangeSet,
    project: Project,
    *,
    width: int | None = None,
    height: int | None = None,
    title: str | None = None,
    background: str | None = None,
    options: dict[str, bool] | None = None,
) -> None:
    """Change the arguments of ``super().__init__(...)`` and the background colour.

    ``background`` is an expression such as ``arcade.color.YELLOW`` or ``(30, 30, 60)``.
    ``options`` switches window settings on or off (``{"resizable": True}``); a setting
    that becomes arcade's default disappears from the code.
    """
    if project.controller is None:
        raise EditError("No controller found.")
    for name in options or {}:
        if name not in WINDOW_SWITCHES:
            raise EditError(f"{name} is not a window setting the designer can switch.")
    values: dict[str, str] = {}
    if width is not None:
        values["width"] = str(int(width))
    if height is not None:
        values["height"] = str(int(height))
    if title is not None:
        values["title"] = cst.SimpleString(_quote(title)).value
    if background is not None:
        _check_expression(background, "colour")

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        init = _find_method(cls, "__init__")
        if init is None:
            raise EditError(f"{cls.name.value} has no __init__.")
        statements = list(init.body.body)
        super_index = None
        for index, statement in enumerate(statements):
            small = _small(statement)
            if not (isinstance(small, cst.Expr) and isinstance(small.value, cst.Call)):
                continue
            call = small.value
            function = _code(module, call.func)
            if function == "super().__init__":
                super_index = index
                call = _set_window_args(call, values)
                if options:
                    args = list(call.args)
                    for name, on in options.items():
                        args = _set_keyword(args, name, None if on == WINDOW_SWITCHES[name] else str(bool(on)))
                    call = call.with_changes(args=_fix_commas(args))
                statements[index] = statement.with_changes(body=[small.with_changes(value=call)])
            elif function == "arcade.set_background_color" and background is not None:
                new_call = call.with_changes(args=[cst.Arg(cst.parse_expression(background))])
                statements[index] = statement.with_changes(body=[small.with_changes(value=new_call)])
                values["background done"] = "yes"
        if super_index is None:
            raise EditError("super().__init__(...) not found in the controller.")
        if background is not None and "background done" not in values:
            statements.insert(super_index + 1, _statement(f"arcade.set_background_color({background})"))
        return module.deep_replace(init, _set_body(init, statements))

    _edit_class(changes, _class(project, project.controller), edit)
    if width is not None or height is not None:
        _follow_window(changes, project, width, height)


def fills_window(project: Project, placement: Placement) -> bool:
    """The subview is exactly as big as the window and sits in its middle ("match parent")."""
    try:
        window = float(project.window.width), float(project.window.height)
        size = float(placement.width), float(placement.height)
        centre = float(placement.center_x), float(placement.center_y)
    except (TypeError, ValueError):
        return False
    return size == window and centre == (window[0] / 2, window[1] / 2)


def fill_window(changes: ChangeSet, project: Project, placement: Placement) -> None:
    """Make a subview exactly as big as the window, in its middle."""
    try:
        width, height = int(project.window.width), int(project.window.height)
    except (TypeError, ValueError):
        raise EditError("The window's size is computed in the code: the designer cannot match it.") from None
    if placement.square and width != height:
        raise EditError(f"{placement.view_class} is square (it has one size), and the window is not.")
    resize_subview(changes, project, placement, width, height)
    move_subview(changes, project, placement, _half(width), _half(height))


def _follow_window(changes: ChangeSet, project: Project, width: int | None, height: int | None) -> None:
    """Subviews that fill the window keep filling it when the window gets another size."""
    new_width = int(width) if width is not None else int(float(project.window.width or 0))
    new_height = int(height) if height is not None else int(float(project.window.height or 0))
    for placement in project.placements:
        if placement.movable and placement.resizable and not placement.square and fills_window(project, placement):
            resize_subview(changes, project, placement, new_width, new_height)
            move_subview(changes, project, placement, _half(new_width), _half(new_height))


def _half(value: int) -> float:
    return value / 2


def _quote(text: str) -> str:
    if "\n" in text:
        raise EditError("The title must be on one line.")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# arcade.Window settings that are on or off, with arcade's default.
WINDOW_SWITCHES = {
    "resizable": False,
    "fullscreen": False,
    "center_window": False,
    "vsync": False,
    "antialiasing": True,
    "pixel_perfect": False,
}


def _set_window_args(call: cst.Call, values: dict[str, str]) -> cst.Call:
    order = ("width", "height", "title")
    args = list(call.args)
    positional = [i for i, a in enumerate(args) if a.keyword is None]
    done = set()
    for name, index in zip(order, positional):
        if name in values:
            args[index] = args[index].with_changes(value=cst.parse_expression(values[name]))
        done.add(name)
    for index, arg in enumerate(args):
        if arg.keyword is not None and arg.keyword.value in values:
            args[index] = arg.with_changes(value=cst.parse_expression(values[arg.keyword.value]))
            done.add(arg.keyword.value)
    for name in order:
        if name in values and name not in done:
            args.append(cst.Arg(cst.parse_expression(values[name]), keyword=cst.Name(name),
                                equal=cst.AssignEqual(cst.SimpleWhitespace(""), cst.SimpleWhitespace(""))))
    return call.with_changes(args=_fix_commas(args))


def _fix_commas(args: list[cst.Arg]) -> list[cst.Arg]:
    comma = cst.Comma(whitespace_after=cst.SimpleWhitespace(" "))
    fixed = []
    for index, arg in enumerate(args):
        last = index == len(args) - 1
        if last:
            fixed.append(arg.with_changes(comma=cst.MaybeSentinel.DEFAULT))
        elif not isinstance(arg.comma, cst.Comma):
            fixed.append(arg.with_changes(comma=comma))
        else:
            fixed.append(arg)
    return fixed


# ======================================================================= subview placement


def _main_view(project: Project) -> ClassInfo:
    if project.main_view is None:
        raise EditError("No main view found.")
    return _class(project, project.main_view)


def _check_editable(placement: Placement) -> None:
    if placement.computed or not placement.variable:
        raise EditError(f"The position of this {placement.view_class} is computed in code (line {placement.line}).")


def move_subview(changes: ChangeSet, project: Project, placement: Placement, x: float, y: float) -> None:
    """Set ``var.center_x`` and ``var.center_y`` to new numbers."""
    _check_editable(placement)
    targets = {f"{placement.variable}.center_x": _number(x), f"{placement.variable}.center_y": _number(y)}

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        init = _find_method(cls, "__init__")
        statements = list(init.body.body)
        created_at = None
        last_position = None
        for index, statement in enumerate(statements):
            found = _assign_target(module, statement)
            if found is None:
                continue
            target, assign = found
            if target == placement.variable and isinstance(assign.value, cst.Call):
                created_at = index
            elif target in targets:
                if not _is_number(assign.value):
                    raise EditError(f"{target} is computed in code ({_code(module, assign.value)}); "
                                    "change it there or replace it with a number.")
                new = assign.with_changes(value=cst.parse_expression(targets.pop(target)))
                statements[index] = statement.with_changes(body=[new])
                last_position = index
        if created_at is None:
            raise EditError(f"{placement.variable} = {placement.view_class}(...) not found.")
        insert_at = (last_position if last_position is not None else created_at) + 1
        for target, value in targets.items():  # coordinates that were not set yet
            statements.insert(insert_at, _statement(f"{target} = {value}"))
            insert_at += 1
        return module.deep_replace(init, _set_body(init, statements))

    _edit_class(changes, _main_view(project), edit)


def resize_subview(changes: ChangeSet, project: Project, placement: Placement, width: float, height: float) -> None:
    """Change the size arguments of the subview's constructor call."""
    _check_editable(placement)
    subview = _class(project, placement.view_class, Role.SUBVIEW)
    parameters = subview.methods["__init__"].param_names if "__init__" in subview.methods else []
    if placement.square:
        if round(width) != round(height):
            raise EditError(f"{placement.view_class} is square: it has one size parameter.")
        new_values = {"size": _number(width)}
    else:
        if "width" not in parameters or "height" not in parameters:
            raise EditError(f"{placement.view_class}.__init__ has no width and height parameters.")
        new_values = {"width": _number(width), "height": _number(height)}

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        init = _find_method(cls, "__init__")
        for statement in init.body.body:
            found = _assign_target(module, statement)
            if found and found[0] == placement.variable and isinstance(found[1].value, cst.Call):
                call = found[1].value
                return module.deep_replace(call, _set_call_args(call, parameters, new_values))
        raise EditError(f"{placement.variable} = {placement.view_class}(...) not found.")

    _edit_class(changes, _main_view(project), edit)


def _set_call_args(call: cst.Call, parameters: list[str], values: dict[str, str]) -> cst.Call:
    args = list(call.args)
    positional = [a for a in args if a.keyword is None and not a.star]
    remaining = dict(values)
    for index, arg in enumerate(args):
        name = arg.keyword.value if arg.keyword else None
        if name is None and arg in positional and positional.index(arg) < len(parameters):
            name = parameters[positional.index(arg)]
        if name in remaining:
            args[index] = arg.with_changes(value=cst.parse_expression(remaining.pop(name)))
    for name in parameters:  # append missing ones in parameter order, positional while possible
        if name not in remaining:
            continue
        can_be_positional = (all(a.keyword is None for a in args)
                             and parameters.index(name) == len(args))
        if can_be_positional:
            args.append(cst.Arg(cst.parse_expression(remaining.pop(name))))
        else:
            args.append(cst.Arg(cst.parse_expression(remaining.pop(name)), keyword=cst.Name(name),
                                equal=cst.AssignEqual(cst.SimpleWhitespace(""), cst.SimpleWhitespace(""))))
    return call.with_changes(args=_fix_commas(args))


# ======================================================================= model properties and methods


def add_property(changes: ChangeSet, project: Project, class_name: str, name: str, type_: str, initial: str) -> None:
    """Expose ``name: type_`` at the top of a model class and set it in ``__init__``."""
    info = _class(project, class_name, Role.MODEL)
    _check_identifier(name, "property")
    if name in info.members or name in info.init_assignments:
        raise EditError(f"{class_name} already has a property {name}.")
    _check_expression(type_, "type")
    _check_expression(initial, "value")
    referenced = [c for c in re.findall(r"[A-Za-z_]\w*", type_ + " " + initial)
                  if c in project.classes and project.classes[c].file != info.file]

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        body = list(cls.body.body)
        last_member = max((i for i, s in enumerate(body)
                           if isinstance(_small(s), cst.AnnAssign)
                           and isinstance(_small(s).target, cst.Name)), default=-1)
        if _is_pass_only(cls.body):
            body = []
        body.insert(last_member + 1, _statement(f"{name}: {type_}"))
        if last_member == -1 and len(body) > 1 and not body[1].leading_lines:
            body[1] = body[1].with_changes(leading_lines=[BLANK])

        init_index = next((i for i, s in enumerate(body)
                           if isinstance(s, cst.FunctionDef) and s.name.value == "__init__"), None)
        assignment = _statement(f"self.{name} = {initial}")
        if init_index is None:
            init = cst.parse_statement(f"def __init__(self):\n    self.{name} = {initial}\n")
            last = max((i for i, s in enumerate(body) if isinstance(_small(s), cst.AnnAssign)), default=-1)
            body.insert(last + 1, init.with_changes(leading_lines=[BLANK]))
        else:
            init = body[init_index]
            statements = [] if _is_pass_only(init.body) else list(init.body.body)
            statements.append(assignment)
            body[init_index] = _set_body(init, statements)
        return module.deep_replace(cls, _set_body(cls, body))

    _edit_class(changes, info, edit)
    for referenced_name in referenced:
        _add_import_to(changes, info, project.classes[referenced_name])


def _add_import_to(changes: ChangeSet, info: ClassInfo, imported: ClassInfo) -> None:
    module = cst.parse_module(changes.read(info.file))
    changes.write(info.file, _ensure_import(module, imported.file.stem, imported.name).code)


def set_initial_value(changes: ChangeSet, project: Project, class_name: str, name: str, initial: str) -> None:
    """Change ``self.name = ...`` in ``__init__``."""
    info = _class(project, class_name, Role.MODEL)
    _check_expression(initial, "value")

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        init = _find_method(cls, "__init__")
        if init is not None:
            for statement in init.body.body:
                found = _assign_target(module, statement)
                if found and found[0] == f"self.{name}":
                    return module.deep_replace(found[1], found[1].with_changes(value=cst.parse_expression(initial)))
        raise EditError(f"self.{name} = ... not found in {class_name}.__init__.")

    _edit_class(changes, info, edit)


def remove_property(changes: ChangeSet, project: Project, class_name: str, name: str) -> None:
    info = _class(project, class_name, Role.MODEL)

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        body = []
        for statement in cls.body.body:
            small = _small(statement)
            if isinstance(small, cst.AnnAssign) and isinstance(small.target, cst.Name) and small.target.value == name:
                continue
            if isinstance(statement, cst.FunctionDef) and statement.name.value == "__init__":
                kept = [s for s in statement.body.body
                        if (_assign_target(module, s) or ("", None))[0] != f"self.{name}"]
                statement = _set_body(statement, kept)
            body.append(statement)
        return module.deep_replace(cls, _set_body(cls, body))

    _edit_class(changes, info, edit)


def add_method(
    changes: ChangeSet,
    project: Project,
    class_name: str,
    name: str,
    params: str = "",
    returns: str | None = None,
    body: str = "pass",
) -> None:
    """Add a method stub at the end of a model class."""
    _add_method(changes, _class(project, class_name, Role.MODEL), name, params, returns, body)


def _add_method(changes: ChangeSet, info: ClassInfo, name: str, params: str, returns: str | None,
                body: str) -> None:
    class_name = info.name
    _check_identifier(name, "method")
    if name in info.methods:
        raise EditError(f"{class_name} already has a method {name}.")
    signature = f"self, {params}" if params else "self"
    arrow = f" -> {returns}" if returns else ""
    body = "\n".join("    " + line for line in body.splitlines())
    method = cst.parse_statement(f"def {name}({signature}){arrow}:\n{body}\n")

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        statements = [] if _is_pass_only(cls.body) else list(cls.body.body)
        statements.append(method.with_changes(leading_lines=[BLANK] if statements else []))
        return module.deep_replace(cls, _set_body(cls, statements))

    _edit_class(changes, info, edit)


def resolve_model_call(project: Project, path: str) -> tuple[ClassInfo, str]:
    """``player.move_left`` -> (the Player class, "move_left"), following the main model's members."""
    if project.main_model is None:
        raise EditError("No main model found.")
    *attributes, method = path.split(".")
    info = _class(project, project.main_model)
    for attribute in attributes:
        member = info.members.get(attribute)
        names = re.findall(r"[A-Za-z_]\w*", member.type) if member else []
        classes = [n for n in names if n in project.classes]
        if len(classes) != 1:
            raise EditError(f"{info.name}.{attribute} is not a model object the designer can follow.")
        info = project.classes[classes[0]]
    _check_identifier(method, "method")
    return info, method


# ======================================================================= game objects


def add_game_object(
    changes: ChangeSet,
    project: Project,
    name: str,
    *,
    x: float,
    y: float,
    width: float = 100,
    height: float = 100,
) -> None:
    """New model and view classes, a member on the main model and a subview in the main view."""
    error = naming.validate_class_name(name)
    if error:
        raise EditError(error)
    view_name = naming.view_class_name(name)
    for class_name in (name, view_name):
        if class_name in project.classes:
            raise EditError(f"There is already a class {class_name}.")
    if project.main_model is None:
        raise EditError("No main model found.")
    main_model = _class(project, project.main_model)
    main_view = _main_view(project)
    if "sprites" not in main_view.init_assignments:
        raise EditError(f"{main_view.name} needs a sprite list: self.sprites = arcade.SpriteList().")

    module_name = naming.module_name(name)
    attribute = naming.snake_case(name)
    if attribute in main_model.members:
        raise EditError(f"{main_model.name} already has a property {attribute}.")
    model_file = project.folder / f"{module_name}.py"
    view_module = naming.module_name(naming.view_class_name(name))
    view_file = project.folder / f"{view_module}.py"
    changes.create(model_file, render_template("objectmodel.py.tmpl", name=name))
    changes.create(view_file, render_template("objectview.py.tmpl", name=name, module=module_name,
                                              width=int(width), height=int(height)))

    add_property(changes, project, main_model.name, attribute, name, f"{name}()")
    _add_import(changes, main_model.file, module_name, name)

    used = {p.variable for p in project.placements}
    variable = f"{attribute}_view"
    counter = 2
    while variable in used:
        variable, counter = f"{attribute}_view{counter}", counter + 1
    block = [
        _statement(f"{variable} = {view_name}(self.model.{attribute}, {_number(width)}, {_number(height)})",
                   blank_before=True),
        _statement(f"{variable}.center_x = {_number(x)}"),
        _statement(f"{variable}.center_y = {_number(y)}"),
        _statement(f"self.sprites.append({variable})"),
    ]

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        init = _find_method(cls, "__init__")
        return module.deep_replace(init, _set_body(init, list(init.body.body) + block))

    _edit_class(changes, main_view, edit)
    _add_import(changes, main_view.file, view_module, view_name)


def _add_import(changes: ChangeSet, path: Path, from_module: str, name: str) -> None:
    module = cst.parse_module(changes.read(path))
    changes.write(path, _ensure_import(module, from_module, name).code)


def remove_game_object(changes: ChangeSet, project: Project, name: str) -> list[Path]:
    """Remove a game object from the main model and the main view.

    The object's own files are not deleted (they may hold the student's work);
    they are returned so the editor can offer to delete them.
    """
    info = _class(project, name, Role.MODEL)
    view_name = naming.view_class_name(name)
    main_model = _class(project, project.main_model) if project.main_model else None
    main_view = _main_view(project)
    variables = {p.variable for p in project.placements if p.view_class == view_name and p.variable}
    if any(p.view_class == view_name and p.computed for p in project.placements):
        raise EditError(f"Some {view_name}s are created in a loop or if; remove those in the code.")

    def edit_view(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        init = _find_method(cls, "__init__")
        kept = []
        for statement in init.body.body:
            found = _assign_target(module, statement)
            if found and (found[0] in variables or found[0].rpartition(".")[0] in variables):
                continue
            small = _small(statement)
            if (isinstance(small, cst.Expr) and isinstance(small.value, cst.Call)
                    and _code(module, small.value.func).endswith(".append") and len(small.value.args) == 1
                    and _code(module, small.value.args[0].value) in variables):
                continue
            kept.append(statement)
        return module.deep_replace(init, _set_body(init, kept))

    _edit_class(changes, main_view, edit_view)
    view_module = cst.parse_module(changes.read(main_view.file))
    view_info = project.classes.get(view_name)
    if view_info is not None:
        changes.write(main_view.file, _remove_import(view_module, view_info.file.stem, view_name).code)

    if main_model is not None:
        for attribute, member in main_model.members.items():
            if re.fullmatch(rf"{name}(\s*\|\s*None)?", member.type):
                remove_property(changes, project, main_model.name, attribute)
        if main_model.file != info.file:
            module = cst.parse_module(changes.read(main_model.file))
            changes.write(main_model.file, _remove_import(module, info.file.stem, name).code)

    files = [info.file]
    if view_info is not None:
        files.append(view_info.file)
    return files


# ======================================================================= events


HANDLER_PARAMS = {
    "on_key_press": "symbol: int, modifiers: int",
    "on_key_release": "symbol: int, modifiers: int",
    "on_mouse_press": "x: int, y: int, button: int, modifiers: int",
    "on_mouse_release": "x: int, y: int, button: int, modifiers: int",
    "on_mouse_motion": "x: int, y: int, dx: int, dy: int",
    "on_mouse_drag": "x: int, y: int, dx: int, dy: int, buttons: int, modifiers: int",
    "on_update": "delta_time: float",
}
MOUSE_HANDLERS = ("on_mouse_press", "on_mouse_release", "on_mouse_motion", "on_mouse_drag")
REFRESH = "self.my_view.refresh()"
# The mouse position in the model's units, as the main view translates it (rule 3: no pixels in the model).
TRANSLATED = ("model_x", "model_y")
TRANSLATE_STUB = (
    "# x and y are pixels in the window: return that place in the model's units,\n"
    "# for example a column and a row. The model never sees pixels (rule 3).\n"
    "return x, y"
)


def _condition(handler: str, trigger: str | None) -> str | None:
    """The if-test for a trigger, or None when the handler's code always runs."""
    if handler in ("on_key_press", "on_key_release"):
        if not trigger or not re.fullmatch(r"[A-Z][A-Z0-9_]*", trigger):
            raise EditError(f"{trigger!r} is not a key name such as ESCAPE or UP.")
        return f"symbol == arcade.key.{trigger}"
    if handler in ("on_mouse_press", "on_mouse_release", "on_mouse_drag"):
        if trigger is None and handler == "on_mouse_drag":
            return None  # dragging with any button
        if not trigger or not re.fullmatch(r"MOUSE_BUTTON_[A-Z]+", trigger):
            raise EditError(f"{trigger!r} is not a mouse button such as MOUSE_BUTTON_LEFT.")
        # on_mouse_drag gets all pressed buttons together: test one with &.
        operator = "&" if handler == "on_mouse_drag" else "=="
        name = "buttons" if handler == "on_mouse_drag" else "button"
        return f"{name} {operator} arcade.{trigger}"
    if handler in ("on_update", "on_mouse_motion"):
        if trigger is not None:
            raise EditError(f"{handler} has no trigger.")
        return None
    raise EditError(f"The designer cannot bind events to {handler}.")


def _call_arguments(handler: str, translate: str | None) -> str:
    if handler == "on_update":
        return "delta_time"
    if translate:
        if handler not in MOUSE_HANDLERS:
            raise EditError("Only mouse events have a position to pass on.")
        _check_identifier(translate, "method")
        return ", ".join(TRANSLATED)
    return ""


def _translation(translate: str) -> str:
    return f"{', '.join(TRANSLATED)} = self.my_view.{translate}(x, y)"


def _is_translation(module: cst.Module, statement: cst.CSTNode) -> bool:
    found = _assign_target(module, statement)
    return found is not None and _normalise(found[0]) == _normalise(", ".join(TRANSLATED))


def _insert_call(module: cst.Module, statements: list, at: int, call: str, translate: str | None) -> list:
    """Put ``call`` at ``at``, preceded by the view's translation of the mouse position when it needs one."""
    statements = list(statements)
    new = [_statement(call)]
    if translate and not any(_code(module, s) == _translation(translate) for s in statements[:at]):
        new.insert(0, _statement(_translation(translate)))
    statements[at:at] = new
    return statements


def _drop_unused_translations(module: cst.Module, statements: list) -> list:
    """Remove ``model_x, model_y = self.my_view...`` once no statement after it uses the values."""
    kept = list(statements)
    for index in range(len(kept) - 1, -1, -1):
        if _is_translation(module, kept[index]):
            later = " ".join(_code(module, s) for s in kept[index + 1:])
            if not any(re.search(rf"\b{name}\b", later) for name in TRANSLATED):
                del kept[index]
    return kept


def _calls_model(module: cst.Module, statement: cst.CSTNode, model_call: str) -> bool:
    """``self.my_model.<model_call>(...)`` as a statement of its own, whatever the arguments."""
    small = _small(statement)
    return (isinstance(small, cst.Expr) and isinstance(small.value, cst.Call)
            and _code(module, small.value.func) == f"self.my_model.{model_call}")


def add_binding(
    changes: ChangeSet,
    project: Project,
    handler: str,
    trigger: str | None,
    model_call: str,
    translate: str | None = None,
) -> None:
    """Bind an event to a model method, creating the method stub when it does not exist yet.

    ``handler`` is e.g. ``on_key_press``; ``trigger`` a key (``ESCAPE``), a mouse
    button (``MOUSE_BUTTON_LEFT``) or None for events without one (``on_update``,
    ``on_mouse_motion``); ``model_call`` a method of the main model (``reset``) or
    of one of its objects (``player.move_left``).

    With ``translate`` a mouse event passes its position on, but never in pixels
    (rule 3): the main view's method ``translate(x, y)`` turns the pixels into the
    model's units first, and the controller passes those to the model::

        model_x, model_y = self.my_view.model_position(x, y)
        self.my_model.player.move_to(model_x, model_y)

    Missing methods, in the model and in the main view, are created as stubs.
    """
    condition = _condition(handler, trigger)
    arguments = _call_arguments(handler, translate)
    if project.controller is None:
        raise EditError("No controller found.")
    target, method = resolve_model_call(project, model_call)
    if translate:
        main_view = _main_view(project)
        if translate not in main_view.methods:
            _add_method(changes, main_view, translate, "x: int, y: int", "tuple[float, float]", TRANSLATE_STUB)
        elif len(main_view.methods[translate].param_names) != 2:
            raise EditError(f"{main_view.name}.{translate} must take the mouse position: (self, x, y).")
    if method not in target.methods:
        if handler == "on_update":
            add_method(changes, project, target.name, method, "delta_time: float", "bool", "return False")
        elif arguments:
            add_method(changes, project, target.name, method, "x: float, y: float")
        else:
            add_method(changes, project, target.name, method)

    call = f"self.my_model.{model_call}({arguments})"

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        function = _find_method(cls, handler)
        if function is None:
            function = cst.parse_statement(f"def {handler}(self, {HANDLER_PARAMS[handler]}):\n    pass\n")
            function = function.with_changes(leading_lines=[BLANK])
            module = module.deep_replace(cls, _set_body(cls, list(cls.body.body) + [function]))
            cls = _find_class(module, cls.name.value)
            function = _find_method(cls, handler)

        statements = [] if _is_pass_only(function.body) else list(function.body.body)
        if handler == "on_update":  # if self.my_model.tick(delta_time): refresh (course 7.7)
            if any(f"self.my_model.{model_call}(" in _code(module, s) for s in statements):
                return module
            statements.append(_statement(f"if {call}:\n    {REFRESH}"))
            return module.deep_replace(function, _set_body(function, statements))

        if condition is None:  # always runs: the call goes before the final refresh
            if any(_calls_model(module, s, model_call) for s in statements):
                return module
            refresh_at = next((i for i in range(len(statements) - 1, -1, -1)
                               if _code(module, statements[i]) == REFRESH), None)
            if refresh_at is None:
                statements = _insert_call(module, statements, len(statements), call, translate)
                statements.append(_statement(REFRESH))
            else:
                statements = _insert_call(module, statements, refresh_at, call, translate)
            return module.deep_replace(function, _set_body(function, statements))

        chain = next((s for s in statements if isinstance(s, cst.If) and _is_trigger_chain(module, s)), None)
        if chain is None:
            statements.insert(0, _statement(_if_block(condition, call, translate)))
            return module.deep_replace(function, _set_body(function, statements))

        node: cst.If = chain
        while True:
            if _normalise(_code(module, node.test)) == _normalise(condition):
                branch = list(node.body.body)
                if any(_calls_model(module, s, model_call) for s in branch):
                    return module
                refresh_at = next((i for i, s in enumerate(branch) if _code(module, s) == REFRESH), len(branch))
                branch = _insert_call(module, branch, refresh_at, call, translate)
                return module.deep_replace(node, _set_body(node, branch))
            if not isinstance(node.orelse, cst.If):
                break
            node = node.orelse
        new_branch = cst.parse_statement(_if_block(condition, call, translate))
        return module.deep_replace(node, node.with_changes(orelse=new_branch.with_changes(orelse=node.orelse)))

    _edit_class(changes, _class(project, project.controller), edit)


def _if_block(condition: str, call: str, translate: str | None) -> str:
    lines = ([_translation(translate)] if translate else []) + [call, REFRESH]
    return f"if {condition}:\n" + "".join(f"    {line}\n" for line in lines)


def _normalise(code: str) -> str:
    return re.sub(r"\s+", "", code)


def _is_trigger_chain(module: cst.Module, node: cst.If) -> bool:
    return bool(re.fullmatch(r"(symbol==|button==|buttons&)arcade\..+", _normalise(_code(module, node.test))))


def remove_binding(changes: ChangeSet, project: Project, handler: str, trigger: str | None, model_call: str) -> None:
    """Undo :func:`add_binding`. Empty branches and handlers disappear; the model method stays."""
    condition = _condition(handler, trigger)
    if project.controller is None:
        raise EditError("No controller found.")

    def edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        function = _find_method(cls, handler)
        if function is None:
            raise EditError(f"The controller has no {handler}.")
        statements = list(function.body.body)

        if handler == "on_update":
            prefix = f"self.my_model.{model_call}("
            kept = [s for s in statements
                    if not (isinstance(s, cst.If) and _code(module, s.test).startswith(prefix))]
            if len(kept) == len(statements):
                raise EditError(f"{handler} does not call {model_call}.")
            return _replace_or_drop(module, cls, function, kept)

        if condition is None:
            kept = [s for s in statements if not _calls_model(module, s, model_call)]
            if len(kept) == len(statements):
                raise EditError(f"{handler} does not call {model_call}.")
            kept = _drop_unused_translations(module, kept)
            if all(_code(module, s) == REFRESH for s in kept):
                kept = []
            return _replace_or_drop(module, cls, function, kept)

        for index, statement in enumerate(statements):
            if not (isinstance(statement, cst.If) and _is_trigger_chain(module, statement)):
                continue
            branches = _flatten(statement)
            for position, (test, body) in enumerate(branches):
                if test is None or _normalise(_code(module, test)) != _normalise(condition):
                    continue
                kept = [s for s in body.body if not _calls_model(module, s, model_call)]
                if len(kept) == len(body.body):
                    raise EditError(f"{trigger} does not call {model_call}.")
                kept = _drop_unused_translations(module, kept)
                if all(_code(module, s) == REFRESH for s in kept):
                    del branches[position]
                else:
                    branches[position] = (test, body.with_changes(body=tuple(kept)))
                rebuilt = _rebuild(statement, branches)
                if rebuilt is None:
                    del statements[index]
                else:
                    statements[index] = rebuilt
                if all(_code(module, s) == REFRESH for s in statements):
                    statements = []
                return _replace_or_drop(module, cls, function, statements)
        raise EditError(f"{trigger} is not bound in {handler}.")

    _edit_class(changes, _class(project, project.controller), edit)


def _flatten(node: cst.If) -> list[tuple[cst.BaseExpression | None, cst.BaseSuite]]:
    branches: list[tuple[cst.BaseExpression | None, cst.BaseSuite]] = []
    current: cst.If | cst.Else | None = node
    while current is not None:
        if isinstance(current, cst.If):
            branches.append((current.test, current.body))
            current = current.orelse
        else:
            branches.append((None, current.body))
            current = None
    return branches


def _rebuild(original: cst.If, branches: list[tuple[cst.BaseExpression | None, cst.BaseSuite]]) -> cst.If | None:
    if not branches or branches[0][0] is None:
        return None  # nothing left, or only an else: drop the whole chain
    result: cst.If | cst.Else | None = None
    for test, body in reversed(branches):
        if test is None:
            result = cst.Else(body=body)
        else:
            result = cst.If(test=test, body=body, orelse=result)
    return result.with_changes(leading_lines=original.leading_lines)


def _replace_or_drop(module: cst.Module, cls: cst.ClassDef, function: cst.FunctionDef,
                     statements: list[cst.BaseStatement]) -> cst.Module:
    if statements:
        return module.deep_replace(function, _set_body(function, statements))
    body = [s for s in cls.body.body if s is not function]
    return module.deep_replace(cls, _set_body(cls, body))


# ======================================================================= drawing


FONT = "assets/DejaVuSans.ttf"
KEEP = object()  # update_primitive: leave this option as it is


def _subview_drawing(project: Project, view_class: str) -> ClassInfo:
    info = _class(project, view_class, Role.SUBVIEW)
    if info.drawing is None or not info.drawing.understood:
        raise EditError(f"The designer does not recognise how {view_class}.refresh() draws: it needs "
                        "image = Image.new(...), draw = ImageDraw.Draw(image) and self.texture = arcade.Texture(image).")
    return info


def _color_code(value: str) -> str:
    from PIL import ImageColor

    try:
        ImageColor.getrgb(value)
    except ValueError:
        raise EditError(f"{value!r} is not a colour Pillow knows, such as \"red\" or \"#ff8800\".") from None
    return '"' + value + '"'


def _geometry(kind: str, bounds: tuple[float, float, float, float]) -> list[str]:
    left, top, right, bottom = (float(v) for v in bounds)
    if kind in ("rectangle", "ellipse"):
        left, right = min(left, right), max(left, right)
        top, bottom = min(top, bottom), max(top, bottom)
    if kind in ("rectangle", "ellipse", "line"):
        return [f"({_number(left)}, {_number(top)}, {_number(right)}, {_number(bottom)})"]
    if kind == "circle":
        radius = min(abs(right - left), abs(bottom - top)) / 2
        return [f"({_number((left + right) / 2)}, {_number((top + bottom) / 2)})", _number(radius)]
    if kind == "text":
        return [f"({_number(left)}, {_number(top)})"]
    raise EditError(f"The designer cannot draw a {kind}.")


def _refresh_edit(changes: ChangeSet, info: ClassInfo, edit) -> None:
    """Apply ``edit(module, refresh, statements, draw_indexes) -> statements`` to the subview's refresh()."""
    variable = info.drawing.draw_variable

    def class_edit(module: cst.Module, cls: cst.ClassDef) -> cst.Module:
        refresh = _find_method(cls, "refresh")
        statements = list(refresh.body.body)
        draw_indexes = []
        for index, statement in enumerate(statements):
            small = _small(statement)
            if isinstance(small, cst.Expr) and isinstance(small.value, cst.Call):
                owner, _, method = _code(module, small.value.func).rpartition(".")
                if owner == variable and method in PRIMITIVES:
                    draw_indexes.append(index)
        return module.deep_replace(refresh, _set_body(refresh, edit(module, statements, draw_indexes)))

    _edit_class(changes, info, class_edit)


def add_primitive(
    changes: ChangeSet,
    project: Project,
    view_class: str,
    kind: str,
    bounds: tuple[float, float, float, float],
    *,
    fill: str | None = "black",
    outline: str | None = None,
    width: int | None = None,
    text: str = "Text",
    font_size: int = 18,
) -> None:
    """Add a primitive at the end of the drawing (on top), in Pillow coordinates of the sprite's image."""
    info = _subview_drawing(project, view_class)
    if kind not in EDITABLE:
        raise EditError(f"The designer cannot draw a {kind}.")
    arguments = _geometry(kind, bounds)
    if kind == "text":
        arguments.append(cst.SimpleString(_quote(text)).value)
    options = []
    if fill:
        options.append(f"fill={_color_code(fill)}")
    if outline and kind not in ("line", "text"):
        options.append(f"outline={_color_code(outline)}")
    if width and kind != "text":
        options.append(f"width={int(width)}")
    if kind == "text":
        options.append(f'font=ImageFont.truetype("{FONT}", {int(font_size)})')
    code = f"{info.drawing.draw_variable}.{kind}({', '.join(arguments + options)})"

    def edit(module, statements, draw_indexes):
        # Just before "self.texture = ...": drawn last, so on top. The texture line keeps
        # its blank line, which now separates the drawing from the texture.
        texture_at = next(i for i, s in enumerate(statements)
                          if (_assign_target(module, s) or ("",))[0] == "self.texture")
        statements.insert(texture_at, _statement(code))
        return statements

    _refresh_edit(changes, info, edit)
    if kind == "text":
        _add_import(changes, info.file, "PIL", "ImageFont")


def update_primitive(
    changes: ChangeSet,
    project: Project,
    view_class: str,
    index: int,
    *,
    bounds: tuple[float, float, float, float] | None = None,
    fill=KEEP,
    outline=KEEP,
    width=KEEP,
    text: str | None = None,
) -> None:
    """Change a primitive in place; options the designer does not know about are kept."""
    info = _subview_drawing(project, view_class)
    primitive = _primitive(info, index)
    if bounds is not None and not (primitive.movable and primitive.bounds is not None):
        raise EditError(f"The position of this {primitive.kind} is computed in code (line {primitive.line}).")

    def edit(module, statements, draw_indexes):
        statement = statements[draw_indexes[index]]
        small = _small(statement)
        call: cst.Call = small.value
        args = list(call.args)
        positional = [i for i, a in enumerate(args) if a.keyword is None]
        if bounds is not None:
            for position, code in enumerate(_geometry(primitive.kind, bounds)):
                args[positional[position]] = args[positional[position]].with_changes(value=cst.parse_expression(code))
        if text is not None and primitive.kind == "text" and len(positional) > 1:
            args[positional[1]] = args[positional[1]].with_changes(value=cst.parse_expression(_quote(text)))
        for name, value in (("fill", fill), ("outline", outline), ("width", width)):
            if value is KEEP:
                continue
            code = None if value in (None, "") else (_color_code(value) if name != "width" else str(int(value)))
            args = _set_keyword(args, name, code)
        new_call = call.with_changes(args=_fix_commas(args))
        statements[draw_indexes[index]] = statement.with_changes(body=[small.with_changes(value=new_call)])
        return statements

    _refresh_edit(changes, info, edit)


@dataclass(frozen=True)
class Expression:
    """A slot value that is code: ``Expression("self.model.count * 5")``."""

    code: str


def set_slots(changes: ChangeSet, project: Project, view_class: str, index: int,
              values: dict[str, "float | str | Expression"]) -> None:
    """Set named slots of a primitive (see :mod:`drawing`): ``{"radius": Expression("self.model.count * 5")}``.

    A number is written as a number; for the ``text`` slot a str is plain text. An
    :class:`Expression` is checked first (:mod:`view_expressions`): the view may only
    read the model. A text expression that is not surely a string gets ``str(...)``.
    """
    info = _subview_drawing(project, view_class)
    primitive = _primitive(info, index)
    slots = primitive.slots
    if slots is None:
        raise EditError(f"The designer does not understand this {primitive.kind} (line {primitive.line}): "
                        "change it in the code.")
    codes: dict[str, str] = {}
    for name, value in values.items():
        if name not in slots:
            raise EditError(f"A {primitive.kind} has no {name}; it has {', '.join(slots)}.")
        if isinstance(value, Expression):
            try:
                code = view_expressions.check(project, view_class, value.code)
            except view_expressions.ExpressionError as error:
                raise EditError(str(error)) from None
            if name == "text" and not view_expressions.is_text(code):
                code = f"str({code})"
            elif name != "text" and view_expressions.is_text(code):
                raise EditError(f"The {name} must be a number, not text.")
            codes[name] = code
        elif name == "text":
            codes[name] = cst.SimpleString(_quote(str(value))).value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            codes[name] = _number(value)
        else:
            raise EditError(f"The {name} must be a number or an expression.")
    if not codes:
        return
    arguments = primitive.arguments_with(codes)

    def edit(module, statements, draw_indexes):
        statement = statements[draw_indexes[index]]
        small = _small(statement)
        call: cst.Call = small.value
        args = list(call.args)
        positional = [i for i, a in enumerate(args) if a.keyword is None]
        for position, code in enumerate(arguments):
            args[positional[position]] = args[positional[position]].with_changes(value=cst.parse_expression(code))
        new_call = call.with_changes(args=_fix_commas(args))
        statements[draw_indexes[index]] = statement.with_changes(body=[small.with_changes(value=new_call)])
        return statements

    _refresh_edit(changes, info, edit)


def remove_primitive(changes: ChangeSet, project: Project, view_class: str, index: int) -> None:
    info = _subview_drawing(project, view_class)
    _primitive(info, index)

    def edit(module, statements, draw_indexes):
        removed = statements.pop(draw_indexes[index])
        if removed.leading_lines and draw_indexes[index] < len(statements):
            following = statements[draw_indexes[index]]
            if not following.leading_lines:
                statements[draw_indexes[index]] = following.with_changes(leading_lines=removed.leading_lines)
        return statements

    _refresh_edit(changes, info, edit)


def _primitive(info: ClassInfo, index: int):
    primitives = info.drawing.primitives
    if not 0 <= index < len(primitives):
        raise EditError(f"{info.name} has no primitive number {index + 1}.")
    return primitives[index]


def _set_keyword(args: list[cst.Arg], name: str, code: str | None) -> list[cst.Arg]:
    no_space = cst.AssignEqual(cst.SimpleWhitespace(""), cst.SimpleWhitespace(""))
    for position, arg in enumerate(args):
        if arg.keyword is not None and arg.keyword.value == name:
            if code is None:
                return args[:position] + args[position + 1:]
            args[position] = arg.with_changes(value=cst.parse_expression(code))
            return args
    if code is not None:
        args.append(cst.Arg(cst.parse_expression(code), keyword=cst.Name(name), equal=no_space))
    return args


def set_image(changes: ChangeSet, project: Project, view_class: str, source: Path) -> str:
    """Let the sprite start from a picture: copy it into assets/ and open it in refresh().

    Primitives are still drawn on top of the picture. Returns the path used in the code.
    """
    info = _subview_drawing(project, view_class)
    source = Path(source)
    if not source.is_file():
        raise EditError(f"{source} is not a file.")
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(source):
            pass
    except (UnidentifiedImageError, OSError):
        raise EditError(f"{source.name} is not a picture Pillow can open.") from None

    assets = project.folder / "assets"
    target = assets / source.name
    counter = 2
    while target.exists() and target.read_bytes() != source.read_bytes():
        target = assets / f"{source.stem}_{counter}{source.suffix}"
        counter += 1
    if target.resolve() != source.resolve():
        changes.copy(source, target)
    relative = f"assets/{target.name}"

    def edit(module, statements, draw_indexes):
        index, assign = _image_statement(module, statements)
        size = _image_size(module, assign.value)
        code = f'Image.open({_quote(relative)}).convert("RGBA").resize({size})'
        statements[index] = statements[index].with_changes(
            body=[assign.with_changes(value=cst.parse_expression(code))])
        return statements

    _refresh_edit(changes, info, edit)
    return relative


def clear_image(changes: ChangeSet, project: Project, view_class: str) -> None:
    """Start from an empty, transparent image again (the picture stays in assets/)."""
    info = _subview_drawing(project, view_class)

    def edit(module, statements, draw_indexes):
        index, assign = _image_statement(module, statements)
        size = _image_size(module, assign.value)
        code = f'Image.new("RGBA", {size}, (255, 255, 255, 0))'
        statements[index] = statements[index].with_changes(
            body=[assign.with_changes(value=cst.parse_expression(code))])
        return statements

    _refresh_edit(changes, info, edit)


def set_background(changes: ChangeSet, project: Project, view_class: str, color: str | None) -> None:
    """The colour the sprite's image starts with: a Pillow colour, or None for transparent."""
    info = _subview_drawing(project, view_class)
    if info.drawing.image_file is not None:
        raise EditError(f"{view_class} starts from a picture; remove the picture to give it a background colour.")
    code = "(255, 255, 255, 0)" if color in (None, "") else _color_code(color)

    def edit(module, statements, draw_indexes):
        index, assign = _image_statement(module, statements)
        call = assign.value
        if not (isinstance(call, cst.Call) and _code(module, call.func) == "Image.new" and len(call.args) >= 2):
            raise EditError(f"{view_class}.refresh() does not start from Image.new(...).")
        args = list(call.args[:2]) + [cst.Arg(cst.parse_expression(code))] + list(call.args[3:])
        statements[index] = statements[index].with_changes(
            body=[assign.with_changes(value=call.with_changes(args=_fix_commas(args)))])
        return statements

    _refresh_edit(changes, info, edit)


def _image_statement(module: cst.Module, statements: list) -> tuple[int, cst.Assign]:
    for index, statement in enumerate(statements):
        found = _assign_target(module, statement)
        if found and _code(module, found[1].value).startswith(("Image.new(", "Image.open(")):
            return index, found[1]
    raise EditError("refresh() does not create its image with Image.new(...) or Image.open(...).")


def _image_size(module: cst.Module, value: cst.BaseExpression) -> str:
    """The size expression: Image.new(mode, SIZE, ...) or Image.open(...)....resize(SIZE)."""
    if isinstance(value, cst.Call) and _code(module, value.func) == "Image.new" and len(value.args) >= 2:
        return _code(module, value.args[1].value)
    node = value
    while isinstance(node, cst.Call) and isinstance(node.func, cst.Attribute):
        if node.func.attr.value == "resize" and node.args:
            return _code(module, node.args[0].value)
        node = node.func.value
    raise EditError("The designer cannot tell the size of the sprite's image.")
