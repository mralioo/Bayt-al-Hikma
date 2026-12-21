"""Projects: folders written in Obsidian on a node, kept in git, and synced to the brain to be indexed later.

Rules only: what a project may be called, what git's account of a folder means, and what a sync says it did."""

import re
from dataclasses import dataclass

NAME = re.compile(r"[\w][\w .-]{0,59}")
IGNORED = """# Obsidian's own state of this machine, not part of the notes
.obsidian/workspace.json
.obsidian/workspace-mobile.json
.obsidian/cache
.trash/
.DS_Store
Thumbs.db
desktop.ini
"""


def valid_name(name: str) -> str:
    name = name.strip()
    if not NAME.fullmatch(name) or name.endswith((".", " ")) or name.lower().endswith(".git"):
        raise ValueError("choose a plain project name: letters, numbers, spaces, dots and dashes, at most 60")
    return name


@dataclass(frozen=True)
class Changes:
    """What changed in a project since its last commit, as git counts files."""

    new: int = 0
    changed: int = 0
    removed: int = 0

    @property
    def any(self) -> bool:
        return bool(self.new or self.changed or self.removed)

    def words(self) -> str:
        parts = [f"{n} {w}" for n, w in ((self.new, "new"), (self.changed, "changed"), (self.removed, "removed")) if n]
        return ", ".join(parts) or "nothing changed"


def changes(porcelain: str) -> Changes:
    """Counts from `git status --porcelain=v1 -uall`: one line per file, two status letters first."""
    new = changed = removed = 0
    for line in porcelain.splitlines():
        code = line[:2]
        if code == "??" or "A" in code:
            new += 1
        elif "D" in code:
            removed += 1
        elif code.strip():
            changed += 1  # modified, renamed, copied, type changed
    return Changes(new, changed, removed)


def message(found: Changes, node: str) -> str:
    return f"{found.words()} on {node}"
