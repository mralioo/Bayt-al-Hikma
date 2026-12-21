"""The shelves: Dhakira's sources mounted in Bayt al-Hikma, to read, write raw notes into, and see as a graph."""

from collections.abc import Callable
from pathlib import Path

import madina_qamus as qamus

from ..domain import shelf
from ..domain.models import HikmaError, NotFound
from ..domain.ports import MountStore, ShelfCatalog, ShelfFolder

INDEX_FIELDS = ("brain", "chunks", "documents", "indexed", "notes", "vectors", "problems", "model", "job")


class ShelfService:
    def __init__(self, dhakira: ShelfCatalog, mounted: MountStore, folder: Callable[[str, Path], ShelfFolder], clock=qamus.now):
        self.dhakira, self.mounted, self.open_folder, self.clock = dhakira, mounted, folder, clock
        self._folders: dict[tuple[str, str], ShelfFolder] = {}

    def _known(self) -> dict[str, dict]:
        return {s["name"]: s for s in self.dhakira.all() if s.get("name")}

    def _folder(self, name: str, known: dict[str, dict] | None = None) -> ShelfFolder:
        if name not in self.mounted.names():
            raise NotFound(f"{name} is not mounted here")
        s = (known if known is not None else self._known()).get(name)
        if not s or not s.get("path"):
            raise NotFound(f"Dhakira does not know {name} any more")
        if not s.get("there", True) or not Path(s["path"]).is_dir():
            raise HikmaError(f"{name} is not there now: is the disk with the brain plugged in?")
        key = (name, s["path"])
        if key not in self._folders:
            self._folders[key] = self.open_folder(name, Path(s["path"]))
        return self._folders[key]

    def all(self) -> list[dict]:
        """Every source Dhakira knows, mounted or not, with its indexing state."""
        mounted = set(self.mounted.names())
        out = []
        for name, s in sorted(self._known().items()):
            there = bool(s.get("there", True)) and bool(s.get("path")) and Path(s["path"]).is_dir()
            out.append({"name": name, "mounted": name in mounted, "there": there, "path": s.get("path", ""),
                        "index": {k: s.get(k) for k in INDEX_FIELDS}})
        return out

    def mount(self, name: str, on: bool) -> list[dict]:
        known = self._known()
        if name not in known:
            raise NotFound(f"Dhakira does not know a source named {name}")
        names = set(self.mounted.names())
        self.mounted.set(sorted(names | {name}) if on else sorted(names - {name}))
        return self.all()

    def notes(self, name: str) -> list[dict]:
        return [{"path": p.path, "title": p.title, "tags": list(p.tags), "status": p.status, "version": p.version}
                for p in self._folder(name).pages()]

    def read(self, name: str, path: str) -> dict:
        return self._folder(name).read(path)

    def files(self, name: str) -> list[dict]:
        return self._folder(name).files()

    def open(self, name: str, path: str) -> tuple:
        return self._folder(name).open(path)

    def put(self, name: str, folder: str, file_name: str, data: bytes) -> dict:
        return self._folder(name).put(folder, file_name, data)

    def old(self, name: str, path: str, version: int) -> dict:
        return {"version": version, "body": self._folder(name).old(path, version)}

    def create(self, name: str, title: str, body: str, tags: list[str], folder: str) -> dict:
        return self._folder(name).create(title, body, tags, self.clock(), folder)

    def save(self, name: str, path: str, body: str, tags: list[str] | None, stamp: str) -> dict:
        return self._folder(name).save(path, body, tags, stamp, self.clock())

    def _pages(self, names: list[str] | None) -> tuple[list[shelf.Page], dict[str, dict]]:
        known = self._known()
        chosen = [n for n in (names or self.mounted.names()) if n in self.mounted.names()]
        pages = []
        for n in chosen:
            try:
                pages += self._folder(n, known).pages()
            except HikmaError:
                continue  # a source that is not there now has nothing to show
        return pages, known

    def graph(self, names: list[str] | None, mode: str, tags: bool) -> dict:
        if mode not in ("union", "intersection"):
            raise HikmaError("mode is union or intersection")
        pages, _ = self._pages(names)
        return shelf.graph(pages, mode, tags)

    def stats(self, names: list[str] | None) -> dict:
        pages, known = self._pages(names)
        out = shelf.stats(pages)
        for name, s in out["sources"].items():
            s["index"] = {k: known.get(name, {}).get(k) for k in INDEX_FIELDS}
        return out
