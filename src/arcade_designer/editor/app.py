"""The designer's main window.

The loop is always the same: read the code (analyzer), run it (previewer, in a
background thread), show it. Every change, by the designer or by the student
in PyCharm, goes through the files and starts that loop again.
"""

import os
import re
import shutil
import sys
import tempfile
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QInputDialog, QLabel, QMainWindow, QMessageBox,
                               QMenu, QPlainTextEdit, QPushButton, QToolButton, QVBoxLayout, QWidget)

from .. import codewriter as cw, environment, gitrepo, recent
from ..history import History, HistoryError, snapshot
from .. import naming
from ..analyzer import Placement, Project, analyze
from ..preview import Preview, run_preview
from ..scaffold import ARCADE_REQUIREMENT, CONFIG_FILE, adopt_project, init_project, is_initialized, project_python
from .canvas import Canvas
from .dialogs import BindingDialog, GameObjectDialog, MethodDialog, PropertyDialog
from .panels import (WINDOW, EventsPanel, HierarchyPanel, IssuesPanel, PropertiesPanel, ShapesPalette,
                     model_key, placement_key, shape_key)
from .support import open_in_editor, parse_color

RELOAD_DELAY_MS = 300


class PreviewRunner(QObject):
    """Runs previews in a background thread; results come back on the GUI thread."""

    finished = Signal(int, object)  # generation, Preview

    def start(self, generation: int, project: Project, output: Path, python: str | None) -> None:
        def work() -> None:
            self.finished.emit(generation, run_preview(project, output, python=python))

        threading.Thread(target=work, daemon=True).start()


class GitChecker(QObject):
    """Asks git what the toolbar should show, in a background thread: on Windows starting
    git takes long enough to make the window stutter."""

    finished = Signal(int, object)  # generation, (repository, changes, remote)

    def start(self, generation: int, folder: Path | None) -> None:
        def work() -> None:
            self.finished.emit(generation, gitrepo.state(folder))

        threading.Thread(target=work, daemon=True).start()


class MainWindow(QMainWindow):
    auto_environment = True  # a new game gets its own .venv with arcade (tests switch this off)
    auto_git = True  # a new game becomes a git repository with a first commit
    smoke_test: Path | None = None  # see main(): checks a built app from start to preview

    def __init__(self, folder: Path | None = None):
        super().__init__()
        self.folder: Path | None = None
        self.project: Project | None = None
        self.last_good: Preview | None = None
        self.preview_error = None
        self.generation = 0
        self.selection = None
        self.primitive_index: int | None = None  # the selected shape of the selected sprite
        self.process: QProcess | None = None
        self._signature: tuple = ()
        self._temp = Path(tempfile.mkdtemp(prefix="arcade_designer_"))

        self.resize(1400, 860)
        self._build_ui()
        self.runner = PreviewRunner()
        self.runner.finished.connect(self._preview_finished)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self._schedule_reload)
        self.watcher.fileChanged.connect(self._schedule_reload)
        self.reload_timer = QTimer(self, singleShot=True, interval=RELOAD_DELAY_MS)
        self.reload_timer.timeout.connect(self.reload)
        self._update_actions()
        if folder is not None:
            self.open_folder(folder)
        else:
            self.setWindowTitle("Arcade Designer")

    # ================================================================== UI

    def _build_ui(self) -> None:
        center = QWidget()
        layout = QVBoxLayout(center)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet("background: #fde7e9; color: #8b0016; padding: 6px; border-bottom: 1px solid #e0a0a8")
        self.banner.hide()
        self.canvas = Canvas()
        self.canvas.selection_changed.connect(self._canvas_selection)
        self.canvas.edited.connect(self.apply_geometry, Qt.ConnectionType.QueuedConnection)
        self.canvas.primitive_dropped.connect(self.drop_primitive, Qt.ConnectionType.QueuedConnection)
        self.canvas.primitive_selected.connect(lambda _placement, index: self.select_primitive(index))
        self.canvas.primitive_edited.connect(self.move_primitive, Qt.ConnectionType.QueuedConnection)
        layout.addWidget(self.banner)
        layout.addWidget(self.canvas)
        self.setCentralWidget(center)

        self.hierarchy = HierarchyPanel()
        self.hierarchy.selected.connect(self.select)
        self.properties = PropertiesPanel(self)
        self.events = EventsPanel(self)
        self.issues = IssuesPanel(self)
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setMaximumBlockCount(5000)

        self.hierarchy_dock = self._dock("Hierarchy", self.hierarchy, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.shapes = ShapesPalette(self)
        self.shapes_dock = self._dock("Shapes", self.shapes, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.properties_dock = self._dock("Properties", self.properties, Qt.DockWidgetArea.RightDockWidgetArea)
        self.events_dock = self._dock("Events", self.events, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.issues_dock = self._dock("Issues", self.issues, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.output_dock = self._dock("Game output", self.output, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.tabifyDockWidget(self.events_dock, self.issues_dock)
        self.tabifyDockWidget(self.issues_dock, self.output_dock)
        self.events_dock.raise_()
        self.resizeDocks([self.hierarchy_dock, self.properties_dock], [260, 360], Qt.Orientation.Horizontal)
        self.resizeDocks([self.events_dock], [200], Qt.Orientation.Vertical)

        toolbar = self.addToolBar("Main")
        toolbar.setMovable(False)
        self.open_action = self._action(toolbar, "Open folder…", self.choose_folder, QKeySequence.StandardKey.Open)
        self.recent_menu = QMenu("Recent games", self)
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        self.open_action.setMenu(self.recent_menu)
        open_button = toolbar.widgetForAction(self.open_action)
        if isinstance(open_button, QToolButton):
            open_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)  # click opens, arrow lists
        toolbar.addSeparator()
        self.add_action = self._action(toolbar, "Add game object…", self.add_game_object, "Ctrl+N")
        toolbar.addSeparator()
        self.undo_action = self._action(toolbar, "↶ Undo", self.undo, QKeySequence.StandardKey.Undo)
        self.redo_action = self._action(toolbar, "↷ Redo", self.redo, QKeySequence.StandardKey.Redo)
        toolbar.addSeparator()
        self.run_action = self._action(toolbar, "▶ Run game", self.run_game, "Ctrl+R")
        self.stop_action = self._action(toolbar, "■ Stop", self.stop_game, None)
        toolbar.addSeparator()
        self.code_action = self._action(toolbar, "Open in PyCharm", self.open_project_in_editor, None)
        self.reload_action = self._action(toolbar, "Reload", self.reload, QKeySequence.StandardKey.Refresh)
        self.fit_action = self._action(toolbar, "Zoom to fit", self.canvas.zoom_to_fit, "Ctrl+0")
        self.snap_action = self._action(toolbar, "Snap to 10 px", self._toggle_snap, None)
        self.snap_action.setCheckable(True)
        self.snap_action.setChecked(True)
        toolbar.addSeparator()
        self.git_init_action = self._action(toolbar, "Start using git", self.start_git, None)
        self.git_init_action.setToolTip("Make the game's folder a git repository, so you can commit your work.")
        self.commit_action = self._action(toolbar, "Commit changes…", self.commit_changes, None)
        self.pull_action = self._action(toolbar, "Pull", self.pull, None)
        self.push_action = self._action(toolbar, "Push", self.push, None)
        self.commit_action.setToolTip("Save all your changes in git, with a message that says what you changed.")
        self.pull_action.setToolTip("Get the commits from the remote repository (for example GitHub).")
        self.push_action.setToolTip("Send your commits to the remote repository (for example GitHub).")
        for action in (self.git_init_action, self.commit_action, self.pull_action, self.push_action):
            action.setVisible(False)  # until git has said which ones fit
        self.git_process: QProcess | None = None
        self.git_checker = GitChecker()
        self.git_checker.finished.connect(self._git_checked)
        self._git_generation = 0
        self._git_checking = False
        self._git_again = False
        self.git_timer = QTimer(self)
        self.git_timer.setInterval(3000)
        self.git_timer.timeout.connect(self._show_git)
        self.git_timer.start()
        self.history = History()
        # Delete and Backspace only where they cannot mean "delete a character".
        for widget in (self.canvas, self.hierarchy):
            for key in (QKeySequence.StandardKey.Delete, QKeySequence(Qt.Key.Key_Backspace)):
                shortcut = QShortcut(key, widget)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(self.delete_selection)
        self.python_label = QLabel()
        self.statusBar().addPermanentWidget(self.python_label)
        self.venv_button = QPushButton(f"Create {environment.VENV} with arcade")
        self.venv_button.setToolTip("Give the game its own Python environment in the game folder. "
                                    "PyCharm and the designer then both use it.")
        self.venv_button.clicked.connect(self.create_environment)
        self.venv_button.hide()
        self.statusBar().addPermanentWidget(self.venv_button)
        self.env_process: QProcess | None = None
        self._env_steps: list = []

    def _dock(self, title: str, widget: QWidget, area) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(title)
        dock.setWidget(widget)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(area, dock)
        return dock

    def _action(self, toolbar, text: str, slot, shortcut) -> QAction:
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(slot)
        toolbar.addAction(action)
        return action

    def _update_actions(self) -> None:
        has_project = self.project is not None
        running = self.process is not None and self.process.state() != QProcess.ProcessState.NotRunning
        for action in (self.add_action, self.code_action, self.reload_action):
            action.setEnabled(has_project)
        self.run_action.setEnabled(has_project and not running and self.project.main_file is not None)
        self.stop_action.setEnabled(running)
        self._show_history()
        self._show_git()

    # ================================================================== undo

    def _show_history(self) -> None:
        for action, verb, label in ((self.undo_action, "Undo", self.history.undo_label),
                                    (self.redo_action, "Redo", self.history.redo_label)):
            action.setEnabled(label is not None)
            action.setToolTip(f"{verb} {label}" if label else f"Nothing to {verb.lower()}")

    def undo(self) -> None:
        self._step(self.history.undo)

    def redo(self) -> None:
        self._step(self.history.redo)

    def _step(self, step) -> None:
        try:
            done = step()
        except HistoryError as error:
            self._show_history()
            self.show_message(str(error))
            return
        self.statusBar().showMessage(f"{done.label}: done" if step == self.history.redo else f"Undone: {done.label}", 4000)
        self.reload_timer.stop()
        self.reload()

    # ================================================================== git

    def _show_git(self, background: bool = True) -> None:
        """Show the git buttons that fit. In the background for the regular checks; at once after a git action."""
        self._git_generation += 1
        if not background:
            self._show_git_state(gitrepo.state(self.folder))
            return
        if self._git_checking:
            self._git_again = True  # one check at a time; check once more when this one is done
            return
        self._git_checking = True
        self.git_checker.start(self._git_generation, self.folder)

    def _git_checked(self, generation: int, state) -> None:
        self._git_checking = False
        if generation == self._git_generation:  # else the code or the repository changed since
            self._show_git_state(state)
        if self._git_again:
            self._git_again = False
            self._show_git()

    def _show_git_state(self, state) -> None:
        repository, changes, remote = state
        busy = self.git_process is not None
        self.git_init_action.setVisible(self.folder is not None and gitrepo.available() and not repository)
        self.commit_action.setVisible(changes)
        self.pull_action.setVisible(remote)
        self.push_action.setVisible(remote)
        for action in (self.git_init_action, self.commit_action, self.pull_action, self.push_action):
            action.setEnabled(not busy)

    def start_git(self, first_commit: str | None = None) -> None:
        """Make the folder a git repository; with a message, also commit what is there."""
        if self.folder is None or gitrepo.is_repository(self.folder):
            return
        try:
            gitrepo.init(self.folder)
        except gitrepo.GitError as error:
            self.show_message(f"Could not start using git.\n\n{error}")
            return
        self.output.appendPlainText(f"git: {self.folder.name} is now a git repository.")
        if first_commit:
            try:
                gitrepo.commit_all(self.folder, first_commit)
                self.output.appendPlainText(f"git: committed \"{first_commit}\".")
            except gitrepo.GitError as error:  # e.g. git does not know the student's name yet
                self.output.appendPlainText(f"git: could not commit yet.\n{error}")
        self.statusBar().showMessage("The game's folder is now a git repository.", 4000)
        self._show_git(background=False)

    def commit_changes(self) -> None:
        if self.folder is None:
            return
        message, ok = QInputDialog.getText(self, "Commit changes",
                                           "What did you change? (for example: Ball bounces off the walls)")
        if not ok:
            return
        try:
            gitrepo.commit_all(self.folder, message)
        except gitrepo.GitError as error:
            self.show_message(f"Could not commit.\n\n{error}")
        else:
            self.statusBar().showMessage("Committed all changes.", 4000)
        self._show_git(background=False)

    def pull(self) -> None:
        if self.folder is None:
            return
        try:
            if gitrepo.has_changes(self.folder):
                self.show_message("Commit your changes first, then pull.")
                return
            arguments = gitrepo.pull_arguments(self.folder)
        except gitrepo.GitError as error:
            self.show_message(str(error))
            return
        self._run_git(arguments, "Pull")

    def push(self) -> None:
        if self.folder is None:
            return
        try:
            arguments = gitrepo.push_arguments(self.folder)
        except gitrepo.GitError as error:
            self.show_message(str(error))
            return
        if self.folder is not None and gitrepo.has_changes(self.folder):
            self.statusBar().showMessage("Pushing only what is committed: commit your other changes first.", 6000)
        self._run_git(arguments, "Push")

    def _run_git(self, arguments: list[str], verb: str) -> None:
        if self.git_process is not None:
            return
        process = QProcess(self)
        process.setWorkingDirectory(str(self.folder))
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        environment_ = process.processEnvironment()
        for key, value in gitrepo.environment().items():
            environment_.insert(key, value)
        process.setProcessEnvironment(environment_)
        self.git_process = process
        self.output.appendPlainText(f"$ git {' '.join(arguments)}")
        self.output_dock.raise_()
        self.statusBar().showMessage(f"{verb}ing…")
        process.finished.connect(lambda code, _status: self._git_finished(verb, code))
        process.start("git", arguments)
        self._show_git(background=False)

    def _git_finished(self, verb: str, code: int) -> None:
        process, self.git_process = self.git_process, None
        output = bytes(process.readAll()).decode(errors="replace").strip()
        process.deleteLater()
        if output:
            self.output.appendPlainText(output)
        if code == 0:
            self.statusBar().showMessage(f"{verb} done.", 4000)
        else:
            self.statusBar().clearMessage()
            self.show_message(f"{verb} did not work.\n\n{gitrepo.explain(output)}")
        if verb == "Pull":
            self.history.clear()  # the code now comes from elsewhere: the designer's steps no longer fit
            self.reload()
        self._show_git(background=False)

    def _toggle_snap(self, on: bool) -> None:
        self.canvas.snap = 10 if on else 1

    # ================================================================== opening

    def choose_folder(self) -> None:
        start = self.folder or recent.last_folder() or Path.home()
        folder = QFileDialog.getExistingDirectory(self, "Choose the folder for your game", str(start))
        if folder:
            self.open_folder(Path(folder))

    def _fill_recent_menu(self) -> None:
        self.recent_menu.clear()
        folders = recent.recent_folders()
        for folder in folders:
            action = self.recent_menu.addAction(f"{folder.name}  —  {folder.parent}")
            action.triggered.connect(lambda _=False, f=folder: self.open_folder(f))
            action.setEnabled(folder != self.folder)
        if not folders:
            self.recent_menu.addAction("No recent games").setEnabled(False)
        else:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear the list", recent.forget)

    def open_folder(self, folder: Path) -> bool:
        """Open a project folder, offering to generate the starter code the first time."""
        folder = Path(folder).resolve()
        new_game = False
        if not is_initialized(folder):
            if any(folder.glob("*.py")):
                answer = QMessageBox.question(
                    self, "Open existing code",
                    f"{folder.name} already contains Python code that the designer did not create.\n\n"
                    "Open it as it is? The designer will only change what you ask it to.")
                if answer != QMessageBox.StandardButton.Yes:
                    return False
                adopt_project(folder)
            else:
                answer = QMessageBox.question(
                    self, "New game", f"Generate the starter code for a new game in\n{folder}?")
                if answer != QMessageBox.StandardButton.Yes:
                    return False
                title = folder.name.replace("_", " ").replace("-", " ").strip().title() or "My Game"
                init_project(folder, title=title)
                new_game = True

        self.folder = folder
        recent.remember(folder)
        self.history.clear()
        self.last_good = None
        self.selection = None
        self.canvas._fitted_size = None
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        if self.watcher.files():
            self.watcher.removePaths(self.watcher.files())
        self.watcher.addPath(str(folder))
        self._show_python()
        self.reload()
        if new_game and self.auto_git and gitrepo.available():
            self.start_git(first_commit="Start of the game")
        if new_game and self.auto_environment:
            self.create_environment()
        return True

    # ================================================================== the game's Python

    def _show_python(self) -> None:
        busy = self.env_process is not None
        self.python_label.setText("Python: setting up .venv…" if busy else f"Python: {self.python_description()}")
        self.python_label.setToolTip("Previews and Run game use this Python, the same one as PyCharm's project "
                                     "(a venv or .venv in the game folder).")
        self.venv_button.setVisible(self.folder is not None and not busy and project_python(self.folder) is None)

    def create_environment(self) -> None:
        """Make .venv in the game folder and install arcade into it, in the background."""
        if self.folder is None or self.env_process is not None or project_python(self.folder) is not None:
            return
        try:
            self._env_steps = environment.setup_steps(self.folder)
        except RuntimeError as error:
            self.show_message(str(error))
            return
        self.output.clear()
        self.output_dock.raise_()
        self.output.appendPlainText("Setting up the game's own Python, so PyCharm and the designer use the same one.\n")
        self._next_env_step()

    def _next_env_step(self) -> None:
        what, program, arguments = self._env_steps.pop(0)
        self.output.appendPlainText(f"▸ {what}…")
        process = QProcess(self)
        process.setWorkingDirectory(str(self.folder))
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(
            lambda: self.output.appendPlainText(bytes(process.readAllStandardOutput()).decode(errors="replace").rstrip()))
        process.finished.connect(self._env_step_finished)
        process.errorOccurred.connect(lambda _error: self._env_step_finished(-1, None))
        self.env_process = process
        self._show_python()
        process.start(program, arguments)

    def _env_step_finished(self, code: int, _status) -> None:
        if self.env_process is None:
            return  # already handled (errorOccurred and finished can both arrive)
        self.env_process = None
        if code != 0:
            self._env_steps = []
            self.output.appendPlainText(
                f"\nThat did not work (exit code {code}). Without the internet arcade cannot be installed: "
                f"try again later with the button in the status bar, or in PyCharm's Terminal run\n"
                f"    pip install {ARCADE_REQUIREMENT}")
        elif self._env_steps:
            self._next_env_step()
            return
        else:
            self.output.appendPlainText(f"\nReady: the game runs with {environment.VENV}. "
                                        "Open in PyCharm uses the same Python.")
        self._show_python()
        self.reload()

    @property
    def python(self) -> str | None:
        """The interpreter for previews and runs: the one PyCharm uses (the folder's venv), else the designer's own."""
        if self.folder is None or self.env_process is not None:
            return None  # no venv yet, or one that arcade is still being installed into
        found = project_python(self.folder)
        return str(found) if found else None

    def python_description(self) -> str:
        python = self.python
        if python is None:
            own = environment.designer_python()
            if own is None:
                return "none found: install Python 3.13 from python.org"
            label = "this computer's Python" if environment.FROZEN else "the designer's own Python"
            return f"{label} ({own}): the game folder has no venv"
        try:
            return str(Path(python).relative_to(self.folder))
        except ValueError:
            return python

    # ================================================================== the loop

    def _code_signature(self) -> tuple:
        """What the code looks like on disk; other changes (assets, __pycache__) need no reload."""
        files = []
        for path in sorted(self.folder.glob("*.py")):
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append((path.name, stat.st_mtime_ns, stat.st_size))
        return tuple(files)

    def _schedule_reload(self, *_args) -> None:
        if self.folder is not None and self._code_signature() != self._signature:
            self.reload_timer.start()

    def reload(self) -> None:
        if self.folder is None:
            return
        self._signature = self._code_signature()
        self.project = analyze(self.folder)
        project = self.project
        self.setWindowTitle(f"{self.folder.name} – Arcade Designer")

        files = [str(p) for p in self.folder.glob("*.py")]
        stale = set(self.watcher.files()) - set(files)
        if stale:
            self.watcher.removePaths(list(stale))
        new = [f for f in files if f not in self.watcher.files()]
        if new:
            self.watcher.addPaths(new)

        self.hierarchy.show_project(project)
        self.events.show_project(project)
        if self.selection is not None and not self._selection_exists(self.selection):
            self.selection = None
        self.hierarchy.select_key(self._hierarchy_key())
        self.properties.show_key(project, self.selection)
        self._show_issues()
        self._update_actions()

        self.generation += 1
        output = self._temp / f"preview_{self.generation}"
        self.statusBar().showMessage("Running your model and view…")
        self.runner.start(self.generation, project, output, self.python)

    def _selection_exists(self, key) -> bool:
        if key == WINDOW:
            return True
        if key[0] == "placement":
            return any(placement_key(p) == key for p in self.project.placements)
        return key[1] in self.project.classes

    def _preview_finished(self, generation: int, preview: Preview) -> None:
        if generation != self.generation:
            shutil.rmtree(preview.output, ignore_errors=True)
            return  # an older run: the code changed in the meantime
        old = self.last_good
        self.preview_error = preview.error
        if preview.ok:
            self.last_good = preview
            self.banner.hide()
            self.statusBar().showMessage(f"Preview updated ({preview.seconds:.2f} s)", 4000)
        else:
            self.banner.setText(f"Your code could not run: {preview.error}\n"
                                "The picture shows the last version that worked. Double-click the issue to open the code.")
            self.banner.show()
            self.statusBar().clearMessage()
        if old is not None and old is not self.last_good and old.output:
            shutil.rmtree(old.output, ignore_errors=True)
        self._show_scene()
        self._show_issues()
        if self.smoke_test is not None and self.env_process is None and not self._env_steps:
            self._finish_smoke_test(preview.error)

    def _finish_smoke_test(self, error) -> None:
        """Save a screenshot and a report next to it, then quit: exit code 0 when the preview worked."""
        target, self.smoke_test = self.smoke_test, None
        if target is None:
            return
        QApplication.processEvents()
        self.grab().save(str(target))
        sprites = len(self.last_good.sprites) if self.last_good else 0
        if error is None and sprites == 0:
            error = "no sprites were drawn"
        if error is None:
            error = self._open_every_dialog()
        report = [f"python: {self.python_description()}", f"sprites: {sprites}",
                  "result: ok" if error is None else f"result: failed: {error}", "", self.output.toPlainText()]
        target.with_suffix(".txt").write_text("\n".join(report), encoding="utf-8")
        QApplication.exit(0 if error is None else 1)

    def _open_every_dialog(self) -> str | None:
        """Smoke test: build each dialog, which in the app can fail where the tests cannot (no arcade)."""
        model = self.project.main_model if self.project else None
        makers = {"Bind event": lambda: BindingDialog(self.project, self),
                  "Add game object": lambda: GameObjectDialog(self.project, self)}
        if model:
            makers["Add property"] = lambda: PropertyDialog(self.project, model, self)
            makers["Add method"] = lambda: MethodDialog(self.project, model, self)
        for name, make in makers.items():
            try:
                make().deleteLater()
            except Exception as problem:  # report every failure, not only the expected ones
                return f"the {name} dialog does not open: {problem!r}"
        return None

    def _show_scene(self) -> None:
        project = self.project
        width = _int_or(project.window.width, 800)
        height = _int_or(project.window.height, 600)
        sprites = self.last_good.sprites if self.last_good else []
        if self.last_good is not None:
            # Link to the current analysis, so dragging uses today's code.
            by_line = {(p.view_class, p.line): p for p in project.placements}
            for sprite in sprites:
                if sprite.placement is not None:
                    sprite.placement = by_line.get((sprite.placement.view_class, sprite.placement.line))
        variable = self.selection[1] if self.selection and self.selection[0] == "placement" else None
        self.canvas.show_scene(width, height, parse_color(project.window.background), sprites, variable)
        self._show_primitive_outlines()

    def _selected_placement(self) -> Placement | None:
        if self.project is None or not self.selection or self.selection[0] != "placement":
            return None
        return next((p for p in self.project.placements if placement_key(p) == self.selection), None)

    def _show_primitive_outlines(self) -> None:
        placement = self._selected_placement()
        if placement is None:
            self.canvas.set_primitives(None, [])
            return
        view = self.project.classes.get(placement.view_class)
        drawing = view.drawing if view else None
        primitives = drawing.primitives if drawing else []
        if self.primitive_index is not None and self.primitive_index >= len(primitives):
            self.primitive_index = None
        self.canvas.set_primitives(placement.variable, primitives, self.primitive_index)

    def _show_issues(self) -> None:
        errors = self.issues.show_issues(self.project, self.preview_error)
        self.issues_dock.setWindowTitle(f"Issues ({errors})" if errors else "Issues")

    # ================================================================== selection

    def select(self, key) -> None:
        if key and key[0] == "shape":  # a shape in the hierarchy: its game object, then the shape
            _kind, variable, index = key
            self.select(("placement", variable))
            self.select_primitive(index)
            return
        if key != self.selection:
            self.primitive_index = None
        self.selection = key
        if key and key[0] == "placement":
            self.canvas.blockSignals(True)
            self.canvas.select_variable(key[1])
            self.canvas.blockSignals(False)
        else:
            self.canvas.blockSignals(True)
            self.canvas.scene().clearSelection()
            self.canvas.blockSignals(False)
        self.properties.show_key(self.project, key)
        self._show_primitive_outlines()

    def select_primitive(self, index: int | None) -> None:
        if index == self.primitive_index:
            return
        self.primitive_index = index
        self._show_primitive_outlines()
        self.hierarchy.select_key(self._hierarchy_key())
        # Rebuild the properties after the list's signal has finished.
        QTimer.singleShot(0, lambda: self.properties.show_key(self.project, self.selection))

    def _hierarchy_key(self):
        if self.selection and self.selection[0] == "placement" and self.primitive_index is not None:
            return shape_key(self.selection, self.primitive_index)
        return self.selection

    def _canvas_selection(self, placement: Placement | None) -> None:
        if placement is None:
            if self.selection and self.selection[0] == "placement":
                self.selection = None
                self.hierarchy.select_key(None)
                self.properties.show_key(self.project, None)
            return
        if placement_key(placement) != self.selection:
            self.primitive_index = None
        self.selection = placement_key(placement)
        self.hierarchy.select_key(self._hierarchy_key())
        self.properties.show_key(self.project, self.selection)
        self._show_primitive_outlines()

    # ================================================================== edits

    def run_edit(self, operation, *args, **kwargs):
        """Run a code writer operation on the current code; show problems instead of raising."""
        if self.project is None:
            return None
        changes = cw.ChangeSet()
        try:
            result = operation(changes, self.project, *args, **kwargs)
            before = snapshot([*changes.files, *(target for _source, target in changes.copies)])
            changes.apply()
            self.history.record(_edit_label(operation), before)
        except cw.EditError as error:
            self.show_message(str(error))
            return None
        except Exception as error:  # e.g. a syntax error in the file the edit needs
            self.show_message(f"The designer could not change the code: {error}")
            return None
        self.reload_timer.stop()
        self.reload()
        return result if result is not None else True

    def apply_geometry(self, placement: Placement | None, x: float, y: float, width: float, height: float) -> None:
        if placement is None or self.project is None:
            return
        old_size = (_float_or(placement.width), _float_or(placement.height))
        old_center = (_float_or(placement.center_x), _float_or(placement.center_y))

        def edit(changes: cw.ChangeSet, project: Project) -> None:
            if placement.resizable and (round(width), round(height)) != tuple(map(_round_or, old_size)):
                cw.resize_subview(changes, project, placement, width, height)
            if placement.movable and (round(x), round(y)) != tuple(map(_round_or, old_center)):
                cw.move_subview(changes, project, placement, round(x), round(y))

        if self.run_edit(edit) is None:
            self._show_scene()  # put the sprite back where the code says it is

    def add_game_object(self) -> None:
        if self.project is None:
            return
        dialog = GameObjectDialog(self.project, self)
        if not dialog.exec():
            return
        name, width, height = dialog.values()
        x = _int_or(self.project.window.width, 800) // 2
        y = _int_or(self.project.window.height, 600) // 2
        if self.run_edit(cw.add_game_object, name, x=x, y=y, width=width, height=height):
            variable = f"{naming.snake_case(name)}_view"
            placement = next((p for p in self.project.placements if p.variable == variable), None)
            self.select(placement_key(placement) if placement else model_key(name))
            self.hierarchy.select_key(self._hierarchy_key())

    def delete_selection(self) -> None:
        """Delete or Backspace: remove the selected shape, or else the selected game object."""
        placement = self._selected_placement()
        if placement is None or self.project is None:
            return
        if self.primitive_index is not None:
            self.remove_primitive(placement.view_class, self.primitive_index)
            return
        model = next((name for name in self.project.classes
                      if naming.view_class_name(name) == placement.view_class), None)
        if model is not None:
            self.remove_game_object(model)

    def remove_game_object(self, name: str) -> None:
        answer = QMessageBox.question(
            self, "Remove game object",
            f"Remove {name} from the game? It disappears from {self.project.main_model} and {self.project.main_view}.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        files = self.run_edit(cw.remove_game_object, name)
        if not isinstance(files, list):
            return
        existing = [f for f in files if f.exists()]
        if existing:
            names = ", ".join(f.name for f in existing)
            answer = QMessageBox.question(self, "Delete files", f"Also delete {names}? Any code you wrote there is lost.")
            if answer == QMessageBox.StandardButton.Yes:
                before = snapshot(existing)
                for file in existing:
                    file.unlink()
                self.history.amend(before)  # one undo brings back the game object and its files
        self.reload()

    def add_binding(self) -> None:
        if self.project is None:
            return
        dialog = BindingDialog(self.project, self)
        if dialog.exec():
            self.run_edit(cw.add_binding, *dialog.values())
            self.events_dock.raise_()

    # ------------------------------------------------------------ drawing

    def drop_primitive(self, placement: Placement | None, kind: str, x: float, y: float) -> None:
        """A shape dropped on a sprite at (x, y) in its image: draw a default-sized one there."""
        if placement is None or self.project is None:
            return
        half = 20
        defaults = {
            "rectangle": dict(bounds=(x - half, y - half, x + half, y + half), fill="royalblue"),
            "ellipse": dict(bounds=(x - half, y - half, x + half, y + half), fill="orange"),
            "circle": dict(bounds=(x - half, y - half, x + half, y + half), fill="red"),
            "line": dict(bounds=(x - half, y, x + half, y), fill="black", width=3),
            "text": dict(bounds=(x, y, x, y), fill="black", text="Text"),
        }
        if kind not in defaults:
            return
        values = defaults[kind]
        values["bounds"] = tuple(round(v) for v in values["bounds"])
        view = self.project.classes.get(placement.view_class)
        count = len(view.drawing.primitives) if view and view.drawing else 0
        # Select the sprite and its new shape first: the reload after the edit shows both.
        self.selection = placement_key(placement)
        self.primitive_index = count
        if not self.run_edit(cw.add_primitive, placement.view_class, kind, **values):
            self.primitive_index = None

    def move_primitive(self, placement: Placement | None, index: int, values: dict) -> None:
        """A shape dragged or resized on the canvas: write the numbers that changed into refresh()."""
        if placement is None or self.project is None:
            return
        self.primitive_index = index
        if self.run_edit(cw.set_slots, placement.view_class, index, dict(values)) is None:
            self._show_primitive_outlines()  # put the outline back where the code says it is

    def add_primitive_to_selection(self, kind: str) -> None:
        placement = self._selected_placement()
        if placement is None:
            self.show_message("Select a game object first, or drag the shape onto it.")
            return
        width = _float_or(placement.width) or 100
        height = _float_or(placement.height) or 100
        self.drop_primitive(placement, kind, width / 2, height / 2)

    def remove_primitive(self, view_class: str, index: int) -> None:
        if self.run_edit(cw.remove_primitive, view_class, index):
            self.primitive_index = None
            self.properties.show_key(self.project, self.selection)
            self._show_primitive_outlines()

    def show_message(self, text: str) -> None:
        QMessageBox.information(self, "Arcade Designer", text)

    # ================================================================== code and running

    def open_code(self, path: Path, line: int | None = None) -> None:
        """Open a file of the game in PyCharm, inside the PyCharm project of the game's folder."""
        if self.folder is not None:
            open_in_editor(self.folder, Path(path), line)

    def open_project_in_editor(self) -> None:
        if self.folder is not None:
            main = self.project.main_file if self.project is not None else None
            open_in_editor(self.folder, Path(main) if main else None)

    def run_game(self) -> None:
        if self.project is None or self.project.main_file is None:
            return
        self.output.clear()
        self.output_dock.raise_()
        self.output.appendPlainText(f"Running {self.project.main_file.name} with {self.python_description()}\n")
        process = QProcess(self)
        process.setWorkingDirectory(str(self.folder))
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(
            lambda: self.output.appendPlainText(bytes(process.readAllStandardOutput()).decode(errors="replace").rstrip()))
        process.finished.connect(self._game_finished)
        self.process = process
        python = self.python or environment.designer_python()
        if python is None:
            self.show_message(environment.NO_PYTHON)
            self.process = None
            return
        process.start(python, ["-u", self.project.main_file.name])
        self._update_actions()

    def _game_finished(self, code: int, _status) -> None:
        self.output.appendPlainText(f"\n— the game stopped (exit code {code}) —")
        self._update_actions()

    def stop_game(self) -> None:
        if self.process is not None:
            self.process.kill()

    def closeEvent(self, event) -> None:
        self.stop_game()
        if self.env_process is not None:
            self.env_process.kill()
            self.env_process.waitForFinished(2000)
        shutil.rmtree(self._temp, ignore_errors=True)
        super().closeEvent(event)


def _int_or(text: str | None, default: int) -> int:
    return int(text) if text and re.fullmatch(r"\d+", text.strip()) else default


def _float_or(text: str | None) -> float | None:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def _round_or(value: float | None) -> int | None:
    return round(value) if value is not None else None


def _show_error(window: MainWindow, kind, value, trace) -> None:
    """An unexpected error, e.g. in a button's handler: the built app has no terminal to print it in."""
    text = "".join(traceback.format_exception(kind, value, trace))
    if sys.stderr is not None:
        sys.stderr.write(text)
    if window.smoke_test is not None:
        window._finish_smoke_test(f"unexpected error: {value!r}")
        return
    box = QMessageBox(QMessageBox.Icon.Critical, "Something went wrong",
                      f"The designer ran into a problem it did not expect:\n\n{value!r}\n\n"
                      "Please tell your teacher what you were doing, with the details below.", parent=window)
    box.setDetailedText(text)
    box.exec()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("Arcade Designer")
    folder = Path(argv[1]) if len(argv) > 1 else None
    window = MainWindow()
    sys.excepthook = lambda kind, value, trace: _show_error(window, kind, value, trace)
    window.show()
    smoke = os.environ.get("ARCADE_DESIGNER_SMOKE_TEST")
    if smoke and folder is not None:
        # Checks a built app without anyone clicking: make a game, its .venv with arcade, and a preview.
        window.smoke_test = Path(smoke).resolve()
        QTimer.singleShot(300_000, lambda: window._finish_smoke_test("timed out"))
        if not is_initialized(folder):
            init_project(folder)
        window.open_folder(folder)
        if window.project is not None and not window.project.placements:
            window.run_edit(cw.add_game_object, "Ball", x=400, y=300, width=100, height=100)
            window.run_edit(cw.add_primitive, "BallView", "circle", (10, 10, 90, 90), fill="red")
        window.create_environment()
    elif folder is not None:
        window.open_folder(folder)
    elif (last := recent.last_folder()) is not None and is_initialized(last):
        window.open_folder(last)  # carry on where the student stopped
    else:
        QTimer.singleShot(0, window.choose_folder)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())


EDIT_LABELS = {
    "add_game_object": "add game object", "remove_game_object": "remove game object",
    "add_primitive": "add shape", "remove_primitive": "delete shape", "update_primitive": "change shape",
    "set_slots": "change shape", "set_background": "change background", "set_window": "change window",
    "fill_window": "fill the window", "add_binding": "add event", "remove_binding": "remove event",
    "add_property": "add property", "remove_property": "remove property",
}


def _edit_label(operation) -> str:
    name = getattr(operation, "__name__", "")
    return EDIT_LABELS.get(name, name.replace("_", " ") if name and not name.startswith(("_", "edit", "<")) else "change")
