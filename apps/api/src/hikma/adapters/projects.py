"""Projects on this node, kept in git, and their hub on the brain.

A project is a folder Obsidian opens as a vault, with git inside it. The brain holds, for each project, a bare repository
in .hikma/projects/<name>.git, the hub every node pushes to and pulls from, and a copy checked out in vaults/<name>,
next to the other vaults, for Dhakira to index. Git keeps the folders as they are, stores a file once however often it
is synced, and moves only what changed: a sync with nothing new copies nothing."""

import json
import os
import secrets
import subprocess
import time
from pathlib import Path

from ..domain import project
from ..domain.models import Conflict, HikmaError, NotFound
from .shelves import windows_path

HUBS = ".hikma/projects"
COPIES = "vaults"
SYNCED = "hikma-synced"  # in .git: the commit the brain last received from this node


def default_root(env: dict[str, str] | None = None) -> Path:
    """Where projects live on this node. Under WSL, in the Windows profile of the one who uses Obsidian there, so
    Obsidian on Windows works on a Windows folder; elsewhere in ~/Hikma. HIKMA_PROJECTS chooses another place."""
    env = os.environ if env is None else env
    if env.get("HIKMA_PROJECTS"):
        return Path(env["HIKMA_PROJECTS"]).expanduser()
    profiles = sorted(Path("/mnt/c/Users").glob("*/AppData/Roaming/obsidian/obsidian.json")) if Path("/mnt/c/Users").is_dir() else []
    if len(profiles) == 1:
        return profiles[0].parents[3] / "Hikma"
    return Path.home() / "Hikma"


def obsidian_configs() -> list[Path]:
    """Obsidian's list of vaults on this machine: on Linux, and under WSL that of Windows."""
    found = [Path.home() / ".config/obsidian/obsidian.json"]
    if Path("/mnt/c/Users").is_dir():
        found += sorted(Path("/mnt/c/Users").glob("*/AppData/Roaming/obsidian/obsidian.json"))
    return [p for p in found if p.is_file()]


class Obsidian:
    """Adds a project to Obsidian's list of vaults, so the button opens it. Obsidian reads the list when it starts."""

    def __init__(self, configs: list[Path] | None = None):
        self.configs = obsidian_configs() if configs is None else configs

    def register(self, folder: Path) -> str | None:
        """The vault's id in Obsidian, after adding it when it is new; None when Obsidian is not on this machine."""
        for config in self.configs:
            path = windows_path(str(folder)) if "/AppData/" in str(config) else str(folder)
            try:
                data = json.loads(config.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            vaults = data.setdefault("vaults", {})
            for vid, v in vaults.items():
                if isinstance(v, dict) and str(v.get("path", "")).rstrip("\\/").lower() == path.rstrip("\\/").lower():
                    return vid
            vid = secrets.token_hex(8)
            vaults[vid] = {"path": path, "ts": int(time.time() * 1000)}
            tmp = config.with_name(f".{config.name}.hikma")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, config)
            return vid
        return None


class GitProjects:
    """Projects in one folder of this node, and their hubs on the brain when it is plugged in."""

    def __init__(self, root: Path, brain: Path | None, node: str, obsidian: Obsidian | None = None):
        self.root, self.brain, self.node = root, brain, node
        self.obsidian = obsidian or Obsidian()

    # git, the same way everywhere: bytes as they are, no file modes (Windows drives), no questions

    def _run(self, args: tuple[str, ...], cwd: Path | None) -> subprocess.CompletedProcess:
        cmd = ["git", "-c", "safe.directory=*", "-c", "core.autocrlf=false", "-c", "core.fileMode=false",
               "-c", "core.quotePath=false", "-c", "user.name=Bayt al-Hikma", "-c", "user.email=hikma@localhost",
               "-c", "init.defaultBranch=main", *args]
        try:
            return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600,
                                  env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired) as e:
            raise HikmaError(f"git did not run: {e.__class__.__name__}") from None

    def _ok(self, *args: str, cwd: Path | None = None) -> bool:
        return self._run(args, cwd).returncode == 0

    def _git(self, *args: str, cwd: Path | None = None, check: bool = True) -> str:
        done = self._run(args, cwd)
        if check and done.returncode:
            raise HikmaError(f"git {args[0]}: {(done.stderr or done.stdout).strip().splitlines()[-1:] or ['failed']}")
        return done.stdout

    def _hub(self, name: str) -> Path:
        if not self.brain or not self.brain.is_dir():
            raise HikmaError("The brain is not plugged in here, so nothing can be synced to it now.")
        return self.brain / HUBS / f"{name}.git"

    def _folder(self, name: str) -> Path:
        folder = self.root / project.valid_name(name)
        if not (folder / ".git").is_dir():
            raise NotFound("no such project on this node")
        return folder

    def _head(self, folder: Path) -> str:
        return self._git("rev-parse", "HEAD", cwd=folder, check=False).strip()

    def _describe(self, folder: Path) -> dict:
        found = project.changes(self._git("status", "--porcelain=v1", "-uall", cwd=folder))
        synced_file = folder / ".git" / SYNCED
        synced = synced_file.read_text().strip() if synced_file.is_file() else ""
        head = self._head(folder)
        when = synced_file.stat().st_mtime if synced_file.is_file() else None
        return {"name": folder.name, "path": str(folder), "windows_path": windows_path(str(folder)),
                "changes": {"new": found.new, "changed": found.changed, "removed": found.removed, "words": found.words()},
                "synced": bool(synced) and synced == head and not found.any, "last_sync": when,
                "copy": str(self.brain / COPIES / folder.name) if self.brain else None, "here": True}

    def all(self) -> dict:
        here = []
        if self.root.is_dir():
            here = [self._describe(p) for p in sorted(self.root.iterdir()) if (p / ".git").is_dir()]
        names = {p["name"] for p in here}
        hubs = self.brain / HUBS if self.brain else None
        away = [{"name": h.name[:-4], "here": False, "copy": str(self.brain / COPIES / h.name[:-4])}
                for h in sorted(hubs.glob("*.git"))] if hubs and hubs.is_dir() else []
        return {"root": str(self.root), "windows_root": windows_path(str(self.root)), "node": self.node,
                "brain": str(self.brain) if self.brain and self.brain.is_dir() else None,
                "projects": here + [a for a in away if a["name"] not in names]}

    def create(self, name: str) -> dict:
        name = project.valid_name(name)
        folder = self.root / name
        if folder.exists():
            raise Conflict("A project or folder of this name is already here.")
        if self.brain and (self.brain / HUBS / f"{name}.git").exists():
            raise Conflict("A project of this name is on the brain: bring it here instead.")
        if self.brain and (self.brain / COPIES / name).exists():
            raise Conflict("The brain already has a vault of this name: choose another name.")
        (folder / ".obsidian").mkdir(parents=True)
        (folder / ".gitignore").write_text(project.IGNORED, encoding="utf-8")
        self._git("init", "-q", cwd=folder)
        self._git("add", "-A", cwd=folder)
        self._git("commit", "-q", "-m", f"Start {name} on {self.node}", cwd=folder)
        return {**self._describe(folder), "obsidian": self.obsidian.register(folder)}

    def bring(self, name: str) -> dict:
        """A project from the brain, cloned here, to go on writing it on this node."""
        name = project.valid_name(name)
        hub, folder = self._hub(name), self.root / name
        if not hub.is_dir():
            raise NotFound("no such project on the brain")
        if folder.exists():
            raise Conflict("A folder of this name is already here.")
        self.root.mkdir(parents=True, exist_ok=True)
        self._git("clone", "-q", str(hub), str(folder))
        (folder / ".obsidian").mkdir(exist_ok=True)
        (folder / ".git" / SYNCED).write_text(self._head(folder))
        return {**self._describe(folder), "obsidian": self.obsidian.register(folder)}

    def open(self, name: str) -> dict:
        folder = self._folder(name)
        return {"path": str(folder), "windows_path": windows_path(str(folder)), "obsidian": self.obsidian.register(folder)}

    def sync(self, name: str) -> dict:
        """Commit what changed here, meet what other nodes sent to the hub, send the rest, and refresh the copy.
        Nothing new on either side: nothing is written to the brain."""
        folder, hub = self._folder(name), self._hub(project.valid_name(name))
        found = project.changes(self._git("status", "--porcelain=v1", "-uall", cwd=folder))
        if found.any:
            self._git("add", "-A", cwd=folder)
            self._git("commit", "-q", "-m", project.message(found, self.node), cwd=folder)
        if not hub.is_dir():
            hub.parent.mkdir(parents=True, exist_ok=True)
            self._git("init", "-q", "--bare", str(hub))
        head = self._head(folder)
        hub_head = self._git("rev-parse", "--verify", "-q", "refs/heads/main", cwd=hub, check=False).strip()
        received = 0
        if hub_head and hub_head != head:
            self._git("fetch", "-q", str(hub), "main", cwd=folder)
            if not self._ok("merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD", cwd=folder):  # another node sent work
                received = int(self._git("rev-list", "--count", "HEAD..FETCH_HEAD", cwd=folder).strip() or 0)
                if not self._ok("merge", "-q", "--no-edit", "FETCH_HEAD", cwd=folder):
                    self._git("merge", "--abort", cwd=folder, check=False)
                    raise Conflict("The same notes changed here and on another node. Nothing was synced: "
                                   "open the project in a terminal and merge with git, then sync again.")
                head = self._head(folder)
        sent = head != hub_head
        if sent:
            self._git("push", "-q", str(hub), "HEAD:refs/heads/main", cwd=folder)
        copied = self._refresh_copy(project.valid_name(name), hub) if sent or received or not (self.brain / COPIES / name).is_dir() else 0
        (folder / ".git" / SYNCED).write_text(head)
        return {**self._describe(folder), "committed": found.words() if found.any else None, "sent": sent,
                "received": received, "copied": copied}

    def _refresh_copy(self, name: str, hub: Path) -> int:
        """The checked-out copy on the brain: cloned once, then moved forward. The number of files it changed."""
        copy = self.brain / COPIES / name
        if not copy.exists():
            self._git("clone", "-q", str(hub), str(copy))
            return len(self._git("ls-files", cwd=copy).splitlines())
        if not (copy / ".git").is_dir():
            raise Conflict(f"{copy} is a folder the brain had before, not this project's copy: rename one of them.")
        before = self._head(copy)
        self._git("pull", "-q", "--ff-only", str(hub), "main", cwd=copy)
        after = self._head(copy)
        return len(self._git("diff", "--name-only", before, after, cwd=copy).splitlines()) if before != after else 0

