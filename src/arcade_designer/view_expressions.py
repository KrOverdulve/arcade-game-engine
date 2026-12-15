"""Expressions in a subview's drawing: how a shape follows its model.

A slot of a primitive (a circle's radius, a rectangle's right side, a text) can be
an expression instead of a plain value, for example ``self.model.count * 5`` or
``str(self.model.score)``. The view reads the model and never changes it (rule 2),
so an expression may only use:

* numbers and strings, ``+ - * / // % **`` and parentheses;
* ``self.model`` and the properties of the model (also of objects it holds);
* the view's own members (``self.sprite_width``) and the variables refresh() assigns;
* a few functions that only compute: ``int float str round abs min max len``.

Method calls are refused: a method could change the model.
"""

import ast
import re
from dataclasses import dataclass

from .analyzer import ClassInfo, Project, Role

FUNCTIONS = ("int", "float", "str", "round", "abs", "min", "max", "len")
OPERATORS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)


class ExpressionError(ValueError):
    pass


@dataclass(frozen=True)
class Name:
    """Something an expression can use, for autocompletion: ``self.model.count`` (int)."""

    code: str
    type: str = ""


def names(project: Project, view_class: str, depth: int = 3) -> list[Name]:
    """Everything an expression in ``view_class.refresh()`` may read, model properties first."""
    view = project.classes.get(view_class)
    if view is None:
        return []
    found: list[Name] = []

    def walk(info: ClassInfo, prefix: str, level: int) -> None:
        for member in _properties(info):
            found.append(Name(f"{prefix}.{member}", info.members[member].type if member in info.members else ""))
            child = _project_class(project, info.members[member].type if member in info.members else "")
            if child is not None and level < depth:
                walk(child, f"{prefix}.{member}", level + 1)

    model = _project_class(project, view.members["model"].type) if "model" in view.members else None
    found.append(Name("self.model", model.name if model else ""))
    if model is not None:
        walk(model, "self.model", 1)
    for member in _properties(view):
        if member != "model":
            found.append(Name(f"self.{member}", view.members[member].type if member in view.members else ""))
    if view.drawing is not None:
        found.extend(Name(local, "variable in refresh()") for local in view.drawing.local_names)
    found.extend(Name(f"{function}()", "function") for function in FUNCTIONS)
    return found


def check(project: Project, view_class: str, code: str) -> str:
    """The expression, tidied, or :class:`ExpressionError` saying what is wrong, in student terms."""
    code = code.strip()
    if not code:
        raise ExpressionError("The expression is empty.")
    try:
        tree = ast.parse(code, mode="eval")
    except SyntaxError:
        raise ExpressionError(f"`{code}` is not a valid Python expression.") from None
    view = project.classes.get(view_class)
    if view is None:
        raise ExpressionError(f"There is no class {view_class}.")
    _check(project, view, tree.body)
    return code


def is_text(code: str) -> bool:
    """The expression surely gives a string: a string, str(...), or strings joined with +."""
    try:
        node = ast.parse(code.strip(), mode="eval").body
    except SyntaxError:
        return False
    return _is_text(node)


def _is_text(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id == "str"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_text(node.left) or _is_text(node.right)
    return False


def _check(project: Project, view: ClassInfo, node: ast.AST) -> None:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float, str)):
            raise ExpressionError(f"`{node.value!r}` cannot be used here: use numbers or text.")
    elif isinstance(node, ast.BinOp):
        if not isinstance(node.op, OPERATORS):
            raise ExpressionError("Only + - * / // % and ** can be used.")
        _check(project, view, node.left)
        _check(project, view, node.right)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.USub, ast.UAdd)):
            raise ExpressionError("Only + - * / // % and ** can be used.")
        _check(project, view, node.operand)
    elif isinstance(node, ast.Call):
        if not (isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS):
            what = ast.unparse(node.func)
            raise ExpressionError(
                f"`{what}(...)` is a call the view may not make: a method could change the model (rule 2). "
                f"Use a property of the model, or one of {', '.join(FUNCTIONS)}.")
        if node.keywords:
            raise ExpressionError(f"{node.func.id}() is used here without name=value arguments.")
        for argument in node.args:
            _check(project, view, argument)
    elif isinstance(node, ast.Attribute):
        _check_path(project, view, node)
    elif isinstance(node, ast.Name):
        locals_ = view.drawing.local_names if view.drawing else []
        if node.id not in locals_:
            if node.id == "self":
                raise ExpressionError("Use a member of self, such as self.model.count.")
            raise ExpressionError(f"`{node.id}` is not known here. Use self.model.<property>"
                                  + (f" or one of {', '.join(locals_)}" if locals_ else "") + ".")
    elif isinstance(node, ast.Subscript):
        _check(project, view, node.value)
        _check(project, view, node.slice)
    else:
        raise ExpressionError(f"`{ast.unparse(node)}` is too complicated for the designer: write it in the code.")


def _check_path(project: Project, view: ClassInfo, node: ast.Attribute) -> None:
    """``self.model.player.lives``: every step must be a member that exists."""
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.insert(0, current.attr)
        current = current.value
    if not (isinstance(current, ast.Name) and current.id == "self"):
        if isinstance(current, ast.Name) and view.drawing and current.id in view.drawing.local_names:
            return
        raise ExpressionError(f"`{ast.unparse(node)}`: start from self, such as self.model.count.")
    if parts[0].startswith("_") or any(p.startswith("_") for p in parts):
        raise ExpressionError("Private members (starting with _) are not for the view.")
    info: ClassInfo | None = view
    path = "self"
    for part in parts:
        if info is None:
            return  # past the project's classes (a str, a list...): Python checks the rest
        if part not in _properties(info):
            if part in info.methods:
                raise ExpressionError(f"{path}.{part} is a method; the view reads properties only (rule 2).")
            known = ", ".join(sorted(_properties(info))) or "none"
            raise ExpressionError(f"{info.name} has no property {part} (it has: {known}).")
        type_ = info.members[part].type if part in info.members else ""
        info = _project_class(project, type_)
        path = f"{path}.{part}"


def _properties(info: ClassInfo) -> list[str]:
    """Public data members: exposed at the top or assigned in __init__."""
    names_ = [n for n in info.members if not n.startswith("_")]
    names_ += [n for n in info.init_assignments if not n.startswith("_") and n not in names_]
    return names_


def _project_class(project: Project, type_: str) -> ClassInfo | None:
    found = [n for n in re.findall(r"[A-Za-z_]\w*", type_ or "") if n in project.classes]
    if len(found) == 1 and not type_.startswith(("list", "dict", "set", "tuple")):
        info = project.classes[found[0]]
        return info if info.role in (Role.MODEL, Role.OTHER, Role.SUBVIEW, Role.MAIN_VIEW) else None
    return None
