"""Notes in the vault, for the editor. Works on any Markdown file, also ones written in Obsidian."""

import hashlib
import os
import re
from pathlib import Path

import madina_qamus as qamus

from ..domain.models import Conflict, HikmaError, NotFound

FOLDERS = ("Inbox", "Daily", "Topics", "Sources", "Projects")
_FRONT = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_ITEM = re.compile(r"^item: (item:[0-9A-Z]{26})\s*$", re.MULTILINE)


class VaultNotes:
    def __init__(self, vault: Path):
        self.vault = vault

    def _files(self) -> list[Path]:
        return [p for f in FOLDERS for p in sorted((self.vault / f).rglob("*.md")) if not any(x.startswith(".") for x in p.relative_to(self.vault).parts)]

    def _path(self, name: str) -> Path:
        """Only files this class lists can be opened, so no path can lead outside the note folders."""
        for p in self._files():
            if p.relative_to(self.vault).as_posix() == name and p.resolve().is_relative_to(self.vault.resolve()):
                return p
        raise NotFound("note not found")

    @staticmethod
    def _split(text: str) -> tuple[str, str]:
        m = _FRONT.match(text)
        return (m[0], text[m.end():]) if m else ("", text)

    def list(self) -> list[dict]:
        return [{"path": p.relative_to(self.vault).as_posix(), "title": p.stem, "folder": p.relative_to(self.vault).parts[0]} for p in self._files()]

    def kept_items(self) -> dict[str, str]:
        """Which item became which note."""
        found = {}
        for p in (self.vault / "Sources").glob("*.md"):
            if m := _ITEM.search(self._split(p.read_text(encoding="utf-8", errors="replace"))[0]):
                found[m[1]] = p.relative_to(self.vault).as_posix()
        return found

    def read(self, name: str) -> dict:
        raw = self._path(name).read_bytes()
        body = self._split(raw.decode("utf-8", "replace"))[1]
        return {"path": name, "title": Path(name).stem, "body": body, "version": hashlib.sha256(raw).hexdigest()}

    def write(self, name: str, body: str, version: str) -> dict:
        """Change the text under the frontmatter, unless the file changed since it was read."""
        path = self._path(name)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != version:
            raise Conflict("This note was changed somewhere else, perhaps in Obsidian. Reload it first.")
        try:
            front = self._split(raw.decode("utf-8"))[0]
        except UnicodeDecodeError:
            raise HikmaError("this file is not UTF-8 text, so it is not changed here") from None
        front = re.sub(r"^updated: .*$", lambda _: f"updated: {qamus.now()}", front, count=1, flags=re.MULTILINE)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_bytes((front + body).encode("utf-8"))
        os.replace(tmp, path)
        return self.read(name)

    def create(self, folder: str, title: str, body: str, **fields) -> dict:
        """The file is named after its title, so [[wikilinks]] work in Obsidian too."""
        name = re.sub(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+', " ", title)
        name = " ".join(name.split()).strip(". ")[:90].strip(". ") or "Untitled"
        target, n = self.vault / folder / f"{name}.md", 2
        while target.exists():
            target, n = self.vault / folder / f"{name} {n}.md", n + 1
        stamp = qamus.now()
        data = {"id": qamus.new_id("note"), "created": stamp, "updated": stamp, "source": "hikma.api"} | fields
        qamus.Record(target, data, body).save()
        return self.read(target.relative_to(self.vault).as_posix())
