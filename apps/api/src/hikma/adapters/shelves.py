"""Dhakira's sources on disk, for the shelves: which there are (asked of Dhakira), what is in each folder, and which are
mounted here. Dhakira only reads its sources; Bayt al-Hikma writes new notes into them and keeps earlier versions in a
hidden .history folder inside the source, which Dhakira and Obsidian both skip, so it travels with the brain."""

import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from ..domain import shelf
from ..domain.models import Conflict, HikmaError, NotFound

SKIP = {".obsidian", ".git", ".trash", ".stfolder", "node_modules", ".dhakira", ".history", "_templates", "_reports"}
HISTORY = ".history"
LISTED = 30  # seconds a folder's list of files is kept: a Windows drive under WSL is slow to walk
INBOX = "Inbox"


class DhakiraSources:
    """The sources Dhakira knows on this machine, with where they are and how far they are indexed."""

    def __init__(self, base: str, transport: httpx.BaseTransport | None = None):
        self.base = base.rstrip("/")
        self.http = httpx.Client(timeout=10, transport=transport, trust_env=False)

    def all(self) -> list[dict]:
        try:
            r = self.http.get(f"{self.base}/api/sources")
            r.raise_for_status()
            return list(r.json().get("sources", []))
        except (httpx.HTTPError, ValueError) as e:
            raise HikmaError(f"Dhakira does not answer, so its sources cannot be listed: {e.__class__.__name__}") from None


def windows_path(path: str) -> str:
    """/mnt/d/Aql/x as Windows names it, D:\\Aql\\x, for Obsidian on Windows. Other paths stay."""
    m = re.match(r"^/mnt/([a-z])(/.*)?$", path)
    return f"{m[1].upper()}:{(m[2] or '/').replace('/', chr(92))}" if m else path


class SourceFolder:
    """One vault. Only files this class lists can be opened, so no name can lead outside it."""

    def __init__(self, name: str, root: Path):
        self.name, self.root = name, root
        self._cache: dict[str, tuple[int, shelf.Page]] = {}
        self._lock = threading.Lock()
        self._listed: tuple[float, dict[str, Path]] = (0.0, {})

    def _files(self, fresh: bool = False) -> dict[str, Path]:
        when, files = self._listed
        if not fresh and time.monotonic() - when < LISTED:
            return files
        files = self._walk()
        self._listed = (time.monotonic(), files)
        return files

    def _walk(self) -> dict[str, Path]:
        """Every file of the vault but the hidden ones and the folders above; links are left out, they may lead outside."""
        found = {}
        for top, dirs, files in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
            for f in sorted(files):
                if not f.startswith(".") and not f.endswith(".tmp"):
                    p = Path(top) / f
                    if not p.is_symlink():
                        found[p.relative_to(self.root).as_posix()] = p
        return found

    def _notes(self) -> dict[str, Path]:
        return {rel: p for rel, p in self._files().items() if rel.endswith(".md")}

    def _any(self, name: str) -> Path:
        p = self._files().get(name) or self._files(fresh=True).get(name)  # a file put there a moment ago
        if not p or not p.resolve().is_relative_to(self.root.resolve()):
            raise NotFound("file not found")
        return p

    def _path(self, name: str) -> Path:
        if not name.endswith(".md"):
            raise NotFound("note not found")
        try:
            return self._any(name)
        except NotFound:
            raise NotFound("note not found") from None

    def files(self) -> list[dict]:
        """The files that are not notes, with their kind, and the note Dhakira read a document into when there is one."""
        every = self._files()
        out = []
        for rel, p in every.items():
            if rel.endswith(".md"):
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            text = rel.rsplit(".", 1)[0] + ".md"
            out.append({"path": rel, "title": p.name, "kind": shelf.kind_of(rel), "size": size,
                        "text_note": text if text in every else None})
        return out

    def open(self, name: str) -> tuple[Path, str]:
        """A file of the vault to send as it is, with its kind."""
        return self._any(name), shelf.kind_of(name)

    def pages(self) -> list[shelf.Page]:
        """Every note, read again only when its file changed. Files are read side by side: a slow drive waits less."""

        def look(item: tuple[str, Path]) -> tuple[str, int, Path] | None:
            try:
                return item[0], item[1].stat().st_mtime_ns, item[1]
            except OSError:
                return None  # removed a moment ago

        def load(entry: tuple[str, int, Path]) -> tuple[str, tuple[int, shelf.Page]]:
            rel, stamp, p = entry
            return rel, (stamp, shelf.page(self.name, rel, p.read_text(encoding="utf-8", errors="replace")))

        with self._lock, ThreadPoolExecutor(max_workers=16) as pool:
            entries = [e for e in pool.map(look, self._notes().items()) if e]
            changed = [e for e in entries if self._cache.get(e[0], (None,))[0] != e[1]]
            self._cache.update(pool.map(load, changed))
            alive = {e[0] for e in entries}
            for gone in set(self._cache) - alive:
                del self._cache[gone]
            return [self._cache[e[0]][1] for e in entries]

    def read(self, name: str) -> dict:
        p = self._path(name)
        raw = p.read_bytes()
        parsed = shelf.split(raw.decode("utf-8", "replace"))
        return {"source": self.name, "path": name, "title": p.stem, "body": parsed.body, "tags": shelf.tags_of(parsed),
                "own_tags": shelf.clean_tags(parsed.front.get("tags")), "version": shelf.version_of(parsed.front),
                "status": str(parsed.front.get("status") or ""), "updated": str(parsed.front.get("updated") or ""),
                "stamp": hashlib.sha256(raw).hexdigest(), "file": str(p), "windows_file": windows_path(str(p)),
                "history": self.history(name)}

    def history(self, name: str) -> list[dict]:
        folder = self.root / HISTORY / name
        if not folder.is_dir():
            return []
        out = []
        for p in folder.glob("v*.md"):
            if m := re.fullmatch(r"v(\d+)\.md", p.name):
                out.append({"version": int(m[1]), "saved": p.stat().st_mtime})
        return sorted(out, key=lambda v: -v["version"])

    def old(self, name: str, version: int) -> str:
        self._path(name)  # only for a note that is here
        p = self.root / HISTORY / name / f"v{version}.md"
        if not p.is_file():
            raise NotFound("this version is not kept")
        return shelf.split(p.read_text(encoding="utf-8", errors="replace")).body

    def _write(self, path: Path, text: str) -> None:
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def save(self, name: str, body: str, tags: list[str] | None, stamp: str, now: str) -> dict:
        """The next version, unless the file changed since it was read; the version before is kept in .history."""
        p = self._path(name)
        raw = p.read_bytes()
        if hashlib.sha256(raw).hexdigest() != stamp:
            raise Conflict("This note was changed somewhere else, perhaps in Obsidian. Reload it first.")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise HikmaError("this file is not UTF-8 text, so it is not changed here") from None
        try:
            new, version = shelf.revise(text, body, tags, now)
        except ValueError as e:
            raise HikmaError(str(e)) from None
        keep = self.root / HISTORY / name / f"v{version - 1}.md"
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_text(text, encoding="utf-8")
        self._write(p, new)
        self._listed = (0.0, {})
        return self.read(name)

    def _folder(self, folder: str) -> Path:
        """A folder of the vault by plain names, such as Inbox or Garden/Beds; made when it is not there yet."""
        parts = [p for p in folder.strip().rstrip("/").split("/") if p]
        if not parts or folder.strip().startswith("/") or len(parts) > 6 or any(p.startswith(".") or p in SKIP or not re.fullmatch(r"[\w .()-]{1,60}", p) for p in parts):
            raise HikmaError("choose a plain folder name, such as Inbox or Garden/Beds")
        target = self.root.joinpath(*parts)
        if not target.resolve().is_relative_to(self.root.resolve()):
            raise HikmaError("this folder is outside the source")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def put(self, folder: str, name: str, data: bytes) -> dict:
        """A new file, written as it comes: a text file made here or a picture or document brought in. Never over another."""
        if name.startswith(".") or name.lower().endswith((".md", ".tmp")) or not re.fullmatch(r"[\w .()+,-]{1,120}\.[A-Za-z0-9]{1,10}", name):
            raise HikmaError("choose a plain file name with its ending, such as plan.pdf; notes are made as notes")
        target_dir = self._folder(folder)
        stem, dot, ending = name.rpartition(".")
        target, n = target_dir / name, 2
        while target.exists():
            target, n = target_dir / f"{stem} {n}{dot}{ending}", n + 1
        with open(target, "xb") as out:
            out.write(data)
        self._listed = (0.0, {})
        rel = target.relative_to(self.root).as_posix()
        return {"path": rel, "title": target.name, "kind": shelf.kind_of(rel), "size": len(data), "text_note": None}

    def create(self, title: str, body: str, tags: list[str], now: str, folder: str = INBOX) -> dict:
        target_dir = self._folder(folder)
        base = shelf.file_name(title)
        target, n = target_dir / f"{base}.md", 2
        while target.exists():
            target, n = target_dir / f"{base} {n}.md", n + 1
        text = shelf.new_note(body if body.strip() else f"# {title}\n", tags, now)
        with open(target, "x", encoding="utf-8") as out:
            out.write(text)
        self._listed = (0.0, {})
        return self.read(target.relative_to(self.root).as_posix())


class Mounted:
    """The names of the sources mounted in Bayt al-Hikma, in one small file of its own."""

    def __init__(self, file: Path):
        self.file = file

    def names(self) -> list[str]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return [n for n in data.get("mounted", []) if isinstance(n, str)]
        except (FileNotFoundError, ValueError, AttributeError):
            return []

    def set(self, names: list[str]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"mounted": sorted(set(names))}), encoding="utf-8")
        os.replace(tmp, self.file)
