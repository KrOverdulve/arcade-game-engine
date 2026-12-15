"""Read a project folder and recognise the Arcade-method structure in it.

The code in the folder is the single source of truth. This module never changes
it: it only builds a :class:`Project` description that the editor (and the
code writer) can use. Code it does not understand is left alone and reported,
never guessed at.

Recognition follows the course conventions (chapter 7):

* controller: a class inheriting from ``arcade.Window``
* subview:    a class inheriting from ``arcade.Sprite``
* main view:  the type of the controller's ``my_view`` member
* model:      the type of the controller's ``my_model`` member, every class it
              (indirectly) refers to, every subview's ``model`` type, and any
              other class in a file that imports neither arcade nor PIL
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import libcst as cst
from libcst.metadata import MetadataWrapper, PositionProvider

from .drawing import Drawing, read_drawing

WINDOW_BASES = {"arcade.Window", "Window"}
SPRITE_BASES = {"arcade.Sprite", "Sprite"}
VIEW_LIBRARIES = {"arcade", "PIL", "pyglet"}
WINDOW_POSITIONAL = ("width", "height", "title")


class Role(StrEnum):
    MODEL = "model"
    SUBVIEW = "subview"
    MAIN_VIEW = "main view"
    CONTROLLER = "controller"
    OTHER = "other"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    HINT = "hint"


@dataclass
class Issue:
    severity: Severity
    file: Path
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.file.name}:{self.line}: {self.severity}: {self.message}"


@dataclass
class Member:
    """A public data member exposed at the top of a class: ``teller: int``."""

    name: str
    type: str
    line: int


@dataclass
class Method:
    name: str
    params: list[str]
    returns: str | None
    line: int
    defaults: dict[str, str] = field(default_factory=dict)

    @property
    def param_names(self) -> list[str]:
        return [re.split(r"[:=]", p)[0].strip() for p in self.params]


@dataclass
class ClassInfo:
    name: str
    file: Path
    line: int
    bases: list[str]
    members: dict[str, Member]
    methods: dict[str, Method]
    init_assignments: dict[str, str]
    role: Role = Role.OTHER
    node: cst.ClassDef = field(repr=False, default=None)
    drawing: Drawing | None = None  # subviews only: what refresh() draws


@dataclass
class Placement:
    """A subview created in the main view, e.g. ``cirkelview = CirkelView(self.model, 400, 400)``."""

    variable: str
    view_class: str
    arguments: dict[str, str]  # as written in the call
    defaults: dict[str, str]   # from the subview's __init__, for arguments left out
    center_x: str | None
    center_y: str | None
    line: int
    end_line: int = 0  # last line of the constructor call
    appended: bool = False
    computed: bool = False

    def covers(self, line: int) -> bool:
        return self.line <= line <= max(self.line, self.end_line)

    def value(self, name: str) -> str | None:
        return self.arguments.get(name, self.defaults.get(name))

    @property
    def square(self) -> bool:
        """Square subviews take one ``size`` parameter, like DotsView in the course."""
        return "size" in self.arguments or "size" in self.defaults

    @property
    def width(self) -> str | None:
        return self.value("size") if self.square else self.value("width")

    @property
    def height(self) -> str | None:
        return self.value("size") if self.square else self.value("height")

    @property
    def movable(self) -> bool:
        """The editor may drag it: both coordinates are plain numbers."""
        return not self.computed and _is_number(self.center_x) and _is_number(self.center_y)

    @property
    def resizable(self) -> bool:
        return not self.computed and _is_number(self.width) and _is_number(self.height)


@dataclass
class Branch:
    """One part of an event handler: an ``if``/``elif``/``else`` branch, or code that always runs."""

    kind: str  # "if", "elif", "else" or "always"
    condition: str | None
    model_calls: list[str]
    line: int

    @property
    def key(self) -> str | None:
        """``symbol == arcade.key.ESCAPE`` -> ``ESCAPE``."""
        match = re.fullmatch(r"\w+\s*==\s*arcade\.key\.(\w+)", self.condition or "")
        return match.group(1) if match else None

    @property
    def mouse_button(self) -> str | None:
        match = re.fullmatch(r"\w+\s*(?:==|&)\s*arcade\.(MOUSE_BUTTON_\w+)", self.condition or "")
        return match.group(1) if match else None


@dataclass
class Handler:
    name: str
    params: list[str]
    branches: list[Branch]
    line: int


@dataclass
class WindowSettings:
    width: str | None = None
    height: str | None = None
    title: str | None = None
    options: dict[str, str] = field(default_factory=dict)
    background: str | None = None
    line: int = 0


@dataclass
class Project:
    folder: Path
    classes: dict[str, ClassInfo] = field(default_factory=dict)
    controller: str | None = None
    main_model: str | None = None
    main_view: str | None = None
    main_file: Path | None = None
    window: WindowSettings = field(default_factory=WindowSettings)
    handlers: dict[str, Handler] = field(default_factory=dict)
    placements: list[Placement] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    def by_role(self, role: Role) -> list[ClassInfo]:
        return [c for c in self.classes.values() if c.role == role]

    @property
    def has_errors(self) -> bool:
        return any(i.severity == Severity.ERROR for i in self.issues)


class _Source:
    """One parsed file, with helpers for source text and line numbers."""

    def __init__(self, path: Path, module: cst.Module):
        self.path = path
        self.module = module
        wrapper = MetadataWrapper(module, unsafe_skip_copy=True)
        self.positions = wrapper.resolve(PositionProvider)
        self.imports = _imported_libraries(module, self)

    def code(self, node: cst.CSTNode) -> str:
        return self.module.code_for_node(node).strip()

    def line(self, node: cst.CSTNode) -> int:
        return self.positions[node].start.line

    def end_line(self, node: cst.CSTNode) -> int:
        return self.positions[node].end.line


def analyze(folder: Path) -> Project:
    folder = Path(folder)
    project = Project(folder=folder)
    sources: dict[str, _Source] = {}

    for path in sorted(folder.glob("*.py")):
        try:
            module = cst.parse_module(path.read_text(encoding="utf-8"))
        except cst.ParserSyntaxError as error:
            project.issues.append(Issue(Severity.ERROR, path, error.raw_line, f"Syntax error: {error.message}"))
            continue
        except UnicodeDecodeError:
            project.issues.append(Issue(Severity.ERROR, path, 1, "The file is not UTF-8 text."))
            continue
        source = _Source(path, module)
        sources[path.name] = source
        for statement in module.body:
            if isinstance(statement, cst.ClassDef):
                info = _read_class(statement, source)
                if info.name in project.classes:
                    other = project.classes[info.name]
                    project.issues.append(Issue(Severity.ERROR, path, info.line,
                                                f"Class {info.name} is also defined in {other.file.name}."))
                    continue
                project.classes[info.name] = info
            elif _is_main_block(statement, source):
                project.main_file = path

    _assign_roles(project, sources)
    for info in project.by_role(Role.SUBVIEW):
        refresh = next((s for s in info.node.body.body
                        if isinstance(s, cst.FunctionDef) and s.name.value == "refresh"), None)
        if refresh is not None:
            source = sources[info.file.name]
            info.drawing = read_drawing(refresh, source.code, source.line)
    _read_controller(project, sources)
    _read_main_view(project, sources)
    _check_rules(project, sources)
    return project


# ---------------------------------------------------------------- reading


def _imported_libraries(module: cst.Module, source: "_Source") -> set[str]:
    libraries: set[str] = set()
    for statement in module.body:
        if not isinstance(statement, cst.SimpleStatementLine):
            continue
        for small in statement.body:
            if isinstance(small, cst.Import):
                for alias in small.names:
                    libraries.add(source.code(alias.name).split(".")[0])
            elif isinstance(small, cst.ImportFrom) and small.module is not None and not small.relative:
                libraries.add(source.code(small.module).split(".")[0])
    return libraries


def _read_class(node: cst.ClassDef, source: _Source) -> ClassInfo:
    members: dict[str, Member] = {}
    methods: dict[str, Method] = {}
    init_assignments: dict[str, str] = {}

    for statement in node.body.body:
        if isinstance(statement, cst.SimpleStatementLine):
            for small in statement.body:
                if isinstance(small, cst.AnnAssign) and isinstance(small.target, cst.Name):
                    name = small.target.value
                    members[name] = Member(name, source.code(small.annotation.annotation), source.line(statement))
        elif isinstance(statement, cst.FunctionDef):
            methods[statement.name.value] = _read_method(statement, source)
            if statement.name.value == "__init__":
                init_assignments = _self_assignments(statement, source)

    return ClassInfo(
        name=node.name.value,
        file=source.path,
        line=source.line(node),
        bases=[source.code(arg.value) for arg in node.bases],
        members=members,
        methods=methods,
        init_assignments=init_assignments,
        node=node,
    )


def _read_method(node: cst.FunctionDef, source: _Source) -> Method:
    nodes = list(node.params.params)
    if nodes and nodes[0].name.value == "self":
        nodes = nodes[1:]
    params = [source.code(p.with_changes(comma=cst.MaybeSentinel.DEFAULT)) for p in nodes]
    defaults = {p.name.value: source.code(p.default) for p in nodes if p.default is not None}
    returns = source.code(node.returns.annotation) if node.returns else None
    return Method(node.name.value, params, returns, source.line(node), defaults)


def _self_assignments(function: cst.FunctionDef, source: _Source) -> dict[str, str]:
    """``self.x = value`` statements directly in a method body: {"x": "value"}."""
    result: dict[str, str] = {}
    for statement in function.body.body:
        if not isinstance(statement, cst.SimpleStatementLine):
            continue
        for small in statement.body:
            targets: list[cst.BaseExpression] = []
            if isinstance(small, cst.Assign):
                targets = [t.target for t in small.targets]
            elif isinstance(small, cst.AnnAssign) and small.value is not None:
                targets = [small.target]
            for target in targets:
                if _is_self_attribute(target):
                    result[target.attr.value] = source.code(small.value)
    return result


def _is_self_attribute(node: cst.BaseExpression) -> bool:
    return isinstance(node, cst.Attribute) and isinstance(node.value, cst.Name) and node.value.value == "self"


def _is_main_block(statement: cst.CSTNode, source: _Source) -> bool:
    if not isinstance(statement, cst.If):
        return False
    test = source.code(statement.test).replace("'", '"').replace(" ", "")
    return test == '__name__=="__main__"'


# ---------------------------------------------------------------- roles


def _type_names(annotation: str, known: dict[str, ClassInfo]) -> set[str]:
    return {name for name in re.findall(r"[A-Za-z_]\w*", annotation) if name in known}


def _assign_roles(project: Project, sources: dict[str, _Source]) -> None:
    classes = project.classes

    controllers = [c for c in classes.values() if set(c.bases) & WINDOW_BASES]
    for controller in controllers:
        controller.role = Role.CONTROLLER
    if len(controllers) > 1:
        names = ", ".join(c.name for c in controllers)
        project.issues.append(Issue(Severity.WARNING, controllers[1].file, controllers[1].line,
                                    f"More than one class inherits from arcade.Window ({names}); using {controllers[0].name}."))
    if controllers:
        controller = controllers[0]
        project.controller = controller.name
        project.main_model = _member_class(controller, "my_model", classes)
        project.main_view = _member_class(controller, "my_view", classes)

    for info in classes.values():
        if info.role == Role.OTHER and set(info.bases) & SPRITE_BASES:
            info.role = Role.SUBVIEW

    if project.main_view in classes and classes[project.main_view].role == Role.OTHER:
        classes[project.main_view].role = Role.MAIN_VIEW

    # Models: the main model, everything the models refer to, every subview's model type.
    pending: list[str] = []
    if project.main_model:
        pending.append(project.main_model)
    for subview in project.by_role(Role.SUBVIEW):
        if "model" in subview.members:
            pending.extend(_type_names(subview.members["model"].type, classes))
    if project.main_view in classes and "model" in classes[project.main_view].members:
        pending.extend(_type_names(classes[project.main_view].members["model"].type, classes))
    while pending:
        info = classes[pending.pop()]
        if info.role != Role.OTHER:
            continue
        info.role = Role.MODEL
        for member in info.members.values():
            pending.extend(_type_names(member.type, classes))

    # Remaining classes in files without arcade/PIL are model helpers too.
    for info in classes.values():
        if info.role == Role.OTHER and not (sources[info.file.name].imports & VIEW_LIBRARIES):
            info.role = Role.MODEL


def _member_class(info: ClassInfo, member: str, classes: dict[str, ClassInfo]) -> str | None:
    if member not in info.members:
        return None
    names = _type_names(info.members[member].type, classes)
    return next(iter(names)) if len(names) == 1 else None


# ---------------------------------------------------------------- controller


class _ModelCallCollector(cst.CSTVisitor):
    """Collects ``self.my_model.something(...)`` calls, in source order."""

    def __init__(self, source: _Source, model_member: str):
        self.source = source
        self.prefix = f"self.{model_member}."
        self.calls: list[str] = []

    def visit_Call(self, node: cst.Call) -> None:
        function = self.source.code(node.func)
        if function.startswith(self.prefix):
            self.calls.append(function.removeprefix(self.prefix))


def _model_calls(nodes: list[cst.CSTNode], source: _Source, model_member: str) -> list[str]:
    collector = _ModelCallCollector(source, model_member)
    for node in nodes:
        node.visit(collector)
    return collector.calls


def _read_controller(project: Project, sources: dict[str, _Source]) -> None:
    if project.controller is None:
        return
    info = project.classes[project.controller]
    source = sources[info.file.name]

    for statement in info.node.body.body:
        if not isinstance(statement, cst.FunctionDef):
            continue
        name = statement.name.value
        if name == "__init__":
            project.window = _read_window_settings(statement, source)
        elif name.startswith("on_"):
            method = info.methods[name]
            project.handlers[name] = Handler(name, method.param_names,
                                             _read_branches(statement, source, "my_model"), method.line)


def _read_window_settings(init: cst.FunctionDef, source: _Source) -> WindowSettings:
    settings = WindowSettings(line=source.line(init))
    for statement in init.body.body:
        if not isinstance(statement, cst.SimpleStatementLine):
            continue
        for small in statement.body:
            if isinstance(small, cst.Expr) and isinstance(small.value, cst.Call):
                call = small.value
                function = source.code(call.func)
                if function == "super().__init__":
                    settings.line = source.line(statement)
                    positional = [a for a in call.args if a.keyword is None]
                    for name, arg in zip(WINDOW_POSITIONAL, positional):
                        setattr(settings, name, source.code(arg.value))
                    for arg in call.args:
                        if arg.keyword is None:
                            continue
                        key = arg.keyword.value
                        if key in WINDOW_POSITIONAL:
                            setattr(settings, key, source.code(arg.value))
                        else:
                            settings.options[key] = source.code(arg.value)
                elif function == "arcade.set_background_color" and call.args:
                    settings.background = source.code(call.args[0].value)
            elif isinstance(small, cst.Assign) and source.code(small.targets[0].target) == "self.background_color":
                settings.background = source.code(small.value)
    return settings


def _read_branches(function: cst.FunctionDef, source: _Source, model_member: str) -> list[Branch]:
    branches: list[Branch] = []
    for statement in function.body.body:
        if isinstance(statement, cst.If):
            kind = "if"
            node: cst.If | cst.Else | None = statement
            while node is not None:
                if isinstance(node, cst.If):
                    branches.append(Branch(kind, source.code(node.test),
                                           _model_calls([node.test, node.body], source, model_member),
                                           source.line(node)))
                    kind = "elif"
                    node = node.orelse
                else:
                    branches.append(Branch("else", None,
                                           _model_calls([node.body], source, model_member), source.line(node)))
                    node = None
        else:
            calls = _model_calls([statement], source, model_member)
            if branches and branches[-1].kind == "always":
                branches[-1].model_calls.extend(calls)
            else:
                branches.append(Branch("always", None, calls, source.line(statement)))
    return branches


# ---------------------------------------------------------------- main view


class _SubviewCallFinder(cst.CSTVisitor):
    def __init__(self, source: _Source, subviews: set[str]):
        self.source = source
        self.subviews = subviews
        self.found: list[tuple[str, cst.Call]] = []

    def visit_Call(self, node: cst.Call) -> None:
        name = self.source.code(node.func)
        if name in self.subviews:
            self.found.append((name, node))


def _read_main_view(project: Project, sources: dict[str, _Source]) -> None:
    if project.main_view not in project.classes:
        return
    info = project.classes[project.main_view]
    init = next((s for s in info.node.body.body
                 if isinstance(s, cst.FunctionDef) and s.name.value == "__init__"), None)
    if init is None:
        return
    source = sources[info.file.name]
    subviews = {c.name: c for c in project.by_role(Role.SUBVIEW)}
    by_variable: dict[str, Placement] = {}

    for statement in init.body.body:
        if not isinstance(statement, cst.SimpleStatementLine):
            # Subviews made inside a loop or if: shown, but their position is computed.
            finder = _SubviewCallFinder(source, set(subviews))
            statement.visit(finder)
            for name, call in finder.found:
                project.placements.append(Placement(
                    variable="", view_class=name, arguments=_call_arguments(call, subviews[name], source),
                    defaults=_defaults(subviews[name]), center_x=None, center_y=None, line=source.line(call), end_line=source.end_line(call), computed=True))
            continue

        for small in statement.body:
            if isinstance(small, cst.Assign) and len(small.targets) == 1:
                target = source.code(small.targets[0].target)
                value = small.value
                if isinstance(value, cst.Call) and source.code(value.func) in subviews:
                    name = source.code(value.func)
                    placement = Placement(
                        variable=target, view_class=name,
                        arguments=_call_arguments(value, subviews[name], source),
                        defaults=_defaults(subviews[name]), center_x=None, center_y=None, line=source.line(statement),
                        end_line=source.end_line(statement))
                    by_variable[target] = placement
                    project.placements.append(placement)
                    if target.startswith("self."):
                        placement.appended = True  # the single-subview variant: drawn directly
                elif "." in target:
                    owner, _, attribute = target.rpartition(".")
                    if owner in by_variable and attribute in ("center_x", "center_y"):
                        setattr(by_variable[owner], attribute, source.code(value))
            elif isinstance(small, cst.Expr) and isinstance(small.value, cst.Call):
                call = small.value
                if source.code(call.func).endswith(".append") and len(call.args) == 1:
                    variable = source.code(call.args[0].value)
                    if variable in by_variable:
                        by_variable[variable].appended = True


def _call_arguments(call: cst.Call, subview: ClassInfo, source: _Source) -> dict[str, str]:
    """Map the call's arguments onto the parameter names of the subview's __init__."""
    names = subview.methods["__init__"].param_names if "__init__" in subview.methods else []
    arguments: dict[str, str] = {}
    positional = [a for a in call.args if a.keyword is None and not a.star]
    for name, arg in zip(names, positional):
        arguments[name] = source.code(arg.value)
    for arg in call.args:
        if arg.keyword is not None:
            arguments[arg.keyword.value] = source.code(arg.value)
    return arguments


def _defaults(subview: ClassInfo) -> dict[str, str]:
    return subview.methods["__init__"].defaults if "__init__" in subview.methods else {}


def _is_number(text: str | None) -> bool:
    if text is None:
        return False
    try:
        expression = cst.parse_expression(text)
    except cst.ParserSyntaxError:
        return False
    if isinstance(expression, cst.UnaryOperation) and isinstance(expression.operator, cst.Minus):
        expression = expression.expression
    return isinstance(expression, (cst.Integer, cst.Float))


# ---------------------------------------------------------------- rules


class _AssignmentFinder(cst.CSTVisitor):
    """Finds assignments whose target starts with a prefix, e.g. ``self.my_model.``."""

    def __init__(self, source: _Source, prefix: str):
        self.source = source
        self.prefix = prefix
        self.lines: list[tuple[int, str]] = []

    def _check(self, target: cst.BaseExpression, node: cst.CSTNode) -> None:
        text = self.source.code(target)
        if text.startswith(self.prefix):
            self.lines.append((self.source.line(node), text))

    def visit_Assign(self, node: cst.Assign) -> None:
        for target in node.targets:
            self._check(target.target, node)

    def visit_AugAssign(self, node: cst.AugAssign) -> None:
        self._check(node.target, node)

    def visit_AnnAssign(self, node: cst.AnnAssign) -> None:
        self._check(node.target, node)


def _assignments_to(info: ClassInfo, source: _Source, prefix: str) -> list[tuple[int, str]]:
    finder = _AssignmentFinder(source, prefix)
    info.node.visit(finder)
    return finder.lines


def _check_rules(project: Project, sources: dict[str, _Source]) -> None:
    issues = project.issues
    error, warning, hint = Severity.ERROR, Severity.WARNING, Severity.HINT

    if project.controller is None:
        issues.append(Issue(error, project.folder, 0, "No controller found: no class inherits from arcade.Window."))
    else:
        controller = project.classes[project.controller]
        if project.main_model is None:
            issues.append(Issue(error, controller.file, controller.line,
                                f"{controller.name} needs a data member my_model with the type of the main model."))
        if project.main_view is None:
            issues.append(Issue(error, controller.file, controller.line,
                                f"{controller.name} needs a data member my_view with the type of the main view."))
        if "view" in controller.members or "view" in controller.init_assignments:
            issues.append(Issue(error, controller.file, controller.line,
                                "Call the view data member my_view: arcade.Window already has a member called view."))
        if "on_draw" not in controller.methods:
            issues.append(Issue(error, controller.file, controller.line,
                                "The controller must define on_draw(), otherwise the window stays empty."))
        for line, target in _assignments_to(controller, sources[controller.file.name], "self.my_model."):
            issues.append(Issue(error, controller.file, line,
                                f"Rule 7: the controller changes the model only through methods, not `{target} = ...`."))
        if project.window.options.get("pixel_perfect") == "True":
            issues.append(Issue(warning, controller.file, project.window.line,
                                "pixel_perfect=True: on high-DPI screens (Retina Macs, scaled Windows laptops) "
                                "the game is drawn smaller, in the corner of the window. Leave it out."))
        for line, call in _pixels_to_model(controller, sources[controller.file.name]):
            issues.append(Issue(warning, controller.file, line,
                                f"Rule 3: `{call}` gives the model pixels. Let the view translate x and y first: "
                                "`model_x, model_y = self.my_view.model_position(x, y)`."))

    if project.main_file is None:
        issues.append(Issue(warning, project.folder, 0, 'No `if __name__ == "__main__":` block found.'))

    for info in project.by_role(Role.MODEL):
        libraries = sources[info.file.name].imports & VIEW_LIBRARIES
        if libraries:
            issues.append(Issue(error, info.file, info.line,
                                f"Rule 1: the model {info.name} must not know about {', '.join(sorted(libraries))}."))

    views = project.by_role(Role.SUBVIEW) + project.by_role(Role.MAIN_VIEW)
    for info in views:
        for line, target in _assignments_to(info, sources[info.file.name], "self.model."):
            issues.append(Issue(error, info.file, line,
                                f"Rule 2: the view only reads the model; `{target} = ...` changes it."))
        if "model" not in info.members:
            issues.append(Issue(warning, info.file, info.line,
                                f"{info.name} should expose its model at the top: `model: ...`."))

    for info in project.by_role(Role.MAIN_VIEW):
        for method in ("refresh", "draw"):
            if method not in info.methods:
                issues.append(Issue(error, info.file, info.line, f"Rule 4: the main view needs a {method}() method."))
        for method in _unfinished_translations(info, sources[info.file.name]):
            issues.append(Issue(hint, info.file, info.methods[method].line,
                                f"{info.name}.{method} still returns the pixels unchanged: "
                                "convert them to the model's units."))

    for info in project.by_role(Role.SUBVIEW):
        if "refresh" not in info.methods:
            issues.append(Issue(error, info.file, info.line, f"Rule 5: the subview {info.name} needs a refresh() method."))
        elif not _calls_self_refresh(info, sources[info.file.name]):
            issues.append(Issue(warning, info.file, info.line,
                                f"Rule 5: call self.refresh() at the end of {info.name}.__init__."))
        if "draw" in info.methods:
            issues.append(Issue(warning, info.file, info.methods["draw"].line,
                                f"Rule 4: a subview needs no draw(); the main view draws it."))

    for info in project.classes.values():
        if info.role == Role.CONTROLLER:
            continue
        for name in info.init_assignments:
            if not name.startswith("_") and name not in info.members:
                issues.append(Issue(hint, info.file, info.methods["__init__"].line,
                                    f"Expose `{name}` at the top of {info.name} with a type hint (5.7.1)."))

    for placement in project.placements:
        if not placement.appended and not placement.computed:
            issues.append(Issue(warning, project.classes[project.main_view].file, placement.line,
                                f"{placement.variable} is created but never added to the sprite list."))

    for source in sources.values():
        for number, text in enumerate(source.module.code.splitlines(), start=1):
            if re.search(r"""["']arial\.ttf["']""", text, re.IGNORECASE):
                issues.append(Issue(warning, source.path, number,
                                    'arial.ttf does not exist on macOS; use "assets/DejaVuSans.ttf".'))


MOUSE_HANDLERS = ("on_mouse_press", "on_mouse_release", "on_mouse_motion", "on_mouse_drag")


def _pixels_to_model(controller: ClassInfo, source: _Source) -> list[tuple[int, str]]:
    """Model calls in the mouse handlers that get ``x`` or ``y``, the mouse position in pixels."""
    found = []
    for statement in controller.node.body.body:
        if not (isinstance(statement, cst.FunctionDef) and statement.name.value in MOUSE_HANDLERS):
            continue
        for call in _calls_in(statement):
            name = source.code(call.func)
            if name.startswith("self.my_model.") and any(
                    isinstance(a.value, cst.Name) and a.value.value in ("x", "y") for a in call.args):
                found.append((source.line(call), source.code(call)))
    return found


def _unfinished_translations(info: ClassInfo, source: _Source) -> list[str]:
    """Methods ``name(self, x, y)`` whose body only returns ``x, y``: a stub the designer wrote."""
    names = []
    for statement in info.node.body.body:
        if not isinstance(statement, cst.FunctionDef):
            continue
        method = info.methods.get(statement.name.value)
        body = statement.body.body
        if (method and method.param_names == ["x", "y"] and len(body) == 1
                and isinstance(body[0], cst.SimpleStatementLine) and len(body[0].body) == 1
                and re.fullmatch(r"return\s*\(?\s*x\s*,\s*y\s*\)?", source.code(body[0].body[0]).strip())):
            names.append(statement.name.value)
    return names


def _calls_in(node: cst.CSTNode) -> list[cst.Call]:
    calls: list[cst.Call] = []

    class Visitor(cst.CSTVisitor):
        def visit_Call(self, call: cst.Call) -> None:
            calls.append(call)

    node.visit(Visitor())
    return calls


def _calls_self_refresh(info: ClassInfo, source: _Source) -> bool:
    init = next((s for s in info.node.body.body
                 if isinstance(s, cst.FunctionDef) and s.name.value == "__init__"), None)
    return init is not None and "self.refresh" in _call_names(init, source)


def _call_names(node: cst.CSTNode, source: _Source) -> set[str]:
    names: set[str] = set()

    class Collector(cst.CSTVisitor):
        def visit_Call(self, call: cst.Call) -> None:
            names.add(source.code(call.func))

    node.visit(Collector())
    return names
