"""Undo and redo for the designer's own edits to the code.

Every edit the designer makes is remembered as the files' contents before and after it.
Undo puts the "before" back, but only when the files are still exactly as the designer
left them: a change made in PyCharm in between is never thrown away.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

MAX_STEPS = 100

Contents = dict[Path, bytes | None]  # None: the file did not exist


class HistoryError(Exception):
    """Undo or redo is not possible, with an explanation for the student."""


def snapshot(paths) -> Contents:
    return {path: path.read_bytes() if path.exists() else None for path in paths}


@dataclass
class Step:
    label: str
    before: Contents
    after: Contents


@dataclass
class History:
    undo_steps: list[Step] = field(default_factory=list)
    redo_steps: list[Step] = field(default_factory=list)

    def record(self, label: str, before: Contents) -> None:
        """Remember an edit, given the files' contents before it; the files now hold the result."""
        after = snapshot(before)
        if after == before:
            return
        self.undo_steps.append(Step(label, before, after))
        del self.undo_steps[:-MAX_STEPS]
        self.redo_steps.clear()

    def amend(self, before: Contents) -> None:
        """More files changed as part of the last edit (given their contents before the change)."""
        if not self.undo_steps:
            return
        step = self.undo_steps[-1]
        for path, data in before.items():
            step.before.setdefault(path, data)
        step.after = snapshot(step.before)

    def clear(self) -> None:
        self.undo_steps.clear()
        self.redo_steps.clear()

    @property
    def undo_label(self) -> str | None:
        return self.undo_steps[-1].label if self.undo_steps else None

    @property
    def redo_label(self) -> str | None:
        return self.redo_steps[-1].label if self.redo_steps else None

    def undo(self) -> Step:
        step = self._take(self.undo_steps, "after", "undo")
        _restore(step.before)
        self.redo_steps.append(step)
        return step

    def redo(self) -> Step:
        step = self._take(self.redo_steps, "before", "redo")
        _restore(step.after)
        self.undo_steps.append(step)
        return step

    def _take(self, steps: list[Step], expected: str, verb: str) -> Step:
        if not steps:
            raise HistoryError(f"There is nothing to {verb}.")
        step = steps[-1]
        changed = [path.name for path, data in getattr(step, expected).items() if snapshot([path])[path] != data]
        if changed:
            self.clear()  # the code moved on without the designer: older steps no longer fit either
            raise HistoryError(f"Cannot {verb} \"{step.label}\": {', '.join(changed)} changed outside "
                               "the designer since then (in PyCharm?). Use PyCharm's undo for that.")
        return steps.pop()


def _restore(contents: Contents) -> None:
    for path, data in contents.items():
        if data is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
