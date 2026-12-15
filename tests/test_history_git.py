"""Undo/redo of the designer's edits, and the small git integration."""

import subprocess

import pytest

from arcade_designer import gitrepo
from arcade_designer.history import History, HistoryError, snapshot


def test_undo_and_redo_restore_files(tmp_path):
    a, b = tmp_path / "a.py", tmp_path / "b.py"
    a.write_text("one")
    history = History()
    before = snapshot([a, b])
    a.write_text("two")
    b.write_text("new file")
    history.record("edit", before)

    history.undo()
    assert a.read_text() == "one" and not b.exists()
    history.redo()
    assert a.read_text() == "two" and b.read_text() == "new file"


def test_undo_refuses_to_throw_away_changes_made_elsewhere(tmp_path):
    a = tmp_path / "a.py"
    a.write_text("one")
    history = History()
    before = snapshot([a])
    a.write_text("two")
    history.record("edit", before)
    a.write_text("typed in PyCharm")
    with pytest.raises(HistoryError, match="changed outside"):
        history.undo()
    assert a.read_text() == "typed in PyCharm" and history.undo_label is None


def git(folder, *arguments):
    result = subprocess.run(["git", *arguments], cwd=folder, capture_output=True, text=True)
    assert result.returncode == 0, f"git {' '.join(arguments)}: {result.stderr or result.stdout}"


@pytest.fixture
def repository(tmp_path, monkeypatch):
    for key, value in {"GIT_AUTHOR_NAME": "Student", "GIT_AUTHOR_EMAIL": "s@example.com",
                       "GIT_COMMITTER_NAME": "Student", "GIT_COMMITTER_EMAIL": "s@example.com",
                       "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
                       "GIT_CONFIG_NOSYSTEM": "1"}.items():  # like a fresh computer (or CI): no settings
        monkeypatch.setenv(key, value)
    folder = tmp_path / "game"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    return folder


def test_commit_everything_but_the_environment(repository):
    (repository / "game.py").write_text("print('hi')\n")
    (repository / ".venv").mkdir()
    (repository / ".venv" / "python").write_text("binary")
    assert gitrepo.is_repository(repository) and gitrepo.has_changes(repository)
    assert gitrepo.remote(repository) is None

    gitrepo.commit_all(repository, "First version")
    assert not gitrepo.has_changes(repository)
    files = gitrepo.run(repository, "ls-files").split()
    assert files == [".gitignore", "game.py"]
    with pytest.raises(gitrepo.GitError, match="short message"):
        gitrepo.commit_all(repository, "  ")


def test_push_and_pull_with_a_remote(repository, tmp_path):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "--initial-branch=main", str(remote))  # like GitHub: main
    git(repository, "remote", "add", "origin", str(remote))
    (repository / "game.py").write_text("v1\n")
    gitrepo.commit_all(repository, "v1")
    assert gitrepo.remote(repository) == "origin"
    gitrepo.run(repository, *gitrepo.push_arguments(repository)[0:])

    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(remote), str(other))
    (other / "game.py").write_text("v2\n")
    git(other, "commit", "-qam", "v2")
    git(other, "push", "-q")

    gitrepo.run(repository, *gitrepo.pull_arguments(repository))
    assert (repository / "game.py").read_text() == "v2\n"


def test_git_messages_are_explained():
    assert "git config --global user.name" in gitrepo.explain("*** Please tell me who you are.")
    assert "Pull first" in gitrepo.explain("! [rejected] main -> main (fetch first)")
