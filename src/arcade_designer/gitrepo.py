"""The little bit of git the designer offers: commit everything, pull and push.

Students use git for their games. The designer only shows whether there is something to
commit and does the three everyday steps; everything else is done in PyCharm or a terminal.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .processes import NO_WINDOW

IGNORED = (".venv/", "venv/", "__pycache__/", ".idea/", ".DS_Store")
IGNORE_FILE = ".gitignore"


class GitError(Exception):
    """A git command failed; the message is git's own, explained where possible."""


def available() -> bool:
    return shutil.which("git") is not None


def environment() -> dict[str, str]:
    # Never wait for a password prompt that nobody can see: fail with a message instead.
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "",
            "GCM_INTERACTIVE": "never", "LC_ALL": "C"}


def run(folder: Path, *arguments: str) -> str:
    try:
        result = subprocess.run(["git", *arguments], cwd=folder, capture_output=True, text=True,
                                env=environment(), timeout=30, **NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise GitError(str(error)) from None
    if result.returncode != 0:
        raise GitError(explain(result.stderr.strip() or result.stdout.strip()))
    return result.stdout


def is_repository(folder: Path) -> bool:
    """The folder is (inside) a git repository."""
    if not available():
        return False
    try:
        return run(folder, "rev-parse", "--is-inside-work-tree").strip() == "true"
    except GitError:
        return False


def state(folder: Path | None) -> tuple[bool, bool, bool]:
    """(is a repository, has changes to commit, has a remote): what the toolbar shows."""
    if folder is None or not is_repository(folder):
        return False, False, False
    try:
        return True, has_changes(folder), remote(folder) is not None
    except GitError:
        return True, False, False


def has_changes(folder: Path) -> bool:
    return bool(run(folder, "status", "--porcelain", "--untracked-files=normal").strip())


def remote(folder: Path) -> str | None:
    """The remote to pull from and push to (origin if there is one), or None."""
    names = run(folder, "remote").split()
    if not names:
        return None
    return "origin" if "origin" in names else names[0]


def branch(folder: Path) -> str:
    return run(folder, "symbolic-ref", "--short", "HEAD").strip()


def ensure_ignored(folder: Path) -> bool:
    """Make sure the Python environment and caches are never committed. True if .gitignore changed."""
    path = folder / IGNORE_FILE
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    present = {line.strip() for line in text.splitlines()}
    missing = [entry for entry in IGNORED if entry not in present and entry.rstrip("/") not in present]
    if not missing:
        return False
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(text + "".join(f"{entry}\n" for entry in missing), encoding="utf-8")
    return True


def init(folder: Path) -> None:
    """Make the folder a git repository (branch main) that ignores the Python environment."""
    run(folder, "init", "--quiet", "--initial-branch=main")
    ensure_ignored(folder)


def commit_all(folder: Path, message: str) -> None:
    """Commit every change in the folder: new, changed and deleted files."""
    if not message.strip():
        raise GitError("Write a short message that says what you changed.")
    ensure_ignored(folder)
    run(folder, "add", "--all", ".")
    run(folder, "commit", "--quiet", "-m", message.strip())


def pull_arguments(folder: Path) -> list[str]:
    name = remote(folder)
    return ["pull", "--no-rebase", "--no-edit", name, branch(folder)]


def push_arguments(folder: Path) -> list[str]:
    name = remote(folder)
    return ["push", "--set-upstream", name, branch(folder)]


def explain(message: str) -> str:
    """git's message, with a hint for the problems students run into most."""
    hints = {
        "Please tell me who you are": "Git does not know your name yet. In PyCharm's Terminal, run:\n"
                                      "  git config --global user.name \"Your Name\"\n"
                                      "  git config --global user.email \"you@example.com\"",
        "terminal prompts disabled": "Git needs you to log in. Push or pull once from PyCharm "
                                     "(Git menu), which can ask for your password or token.",
        "could not read Username": "Git needs you to log in. Push or pull once from PyCharm "
                                   "(Git menu), which can ask for your password or token.",
        "Permission denied (publickey)": "Your SSH key is not set up for this remote. Ask your teacher, "
                                         "or push once from PyCharm.",
        "rejected": "The remote has commits you do not have yet. Pull first, then push.",
        "CONFLICT": "Someone else changed the same lines. Open PyCharm (Git > Resolve Conflicts) to "
                    "choose what to keep, then commit.",
        "would be overwritten by merge": "Commit your changes first, then pull.",
        "unmerged files": "There is an unfinished merge. Open PyCharm (Git > Resolve Conflicts) to finish it.",
    }
    for key, hint in hints.items():
        if key in message:
            return f"{hint}\n\n(git said: {message})"
    return message
