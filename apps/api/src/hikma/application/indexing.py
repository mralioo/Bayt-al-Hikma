"""Keep the search index in step with items and notes."""

import logging
import re
import time
from datetime import datetime, timedelta

from ..domain.models import Document, HikmaError
from ..domain.ports import Embedder, Index, SourceRepository

log = logging.getLogger("hikma")
PART = 1200  # characters; about what the model can read at once
MAX_PARTS = 60
MAX_IMAGES = 20
PAUSE = timedelta(minutes=10)
_IMAGE = re.compile(r"!\[([^\]]*)\]\(<?([^\s)>]+)>?[^)]*\)")
_LINK = re.compile(r"(?<!!)\[([^\]]*)\]\([^)]*\)")


def plain(markdown: str) -> str:
    """What a reader sees: no addresses, no comments."""
    text = re.sub(r"<!--.*?-->", "", markdown, flags=re.DOTALL)
    text = _LINK.sub(r"\1", _IMAGE.sub(r"\1", text))
    text = re.sub(r"\*\*|__|`{1,3}|^[ \t]*(?:#{1,6}|>|[-*]) ", "", text, flags=re.MULTILINE)
    return re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)


def parts(text: str) -> list[str]:
    """Split at paragraphs, so that a hit points to a passage."""
    found, current = [], ""
    for paragraph in re.split(r"\n\s*\n", text):
        while len(paragraph) > PART:
            found += [current] if current else []
            current, cut = "", paragraph.rfind(" ", PART // 2, PART)
            cut = cut if cut > 0 else PART
            found.append(paragraph[:cut])
            paragraph = paragraph[cut:].strip()
        if current and len(current) + len(paragraph) > PART:
            found.append(current)
            current = ""
        current = f"{current}\n\n{paragraph}".strip()
    return [p for p in [*found, current] if p.strip()][:MAX_PARTS]


class IndexService:
    def __init__(self, sources: SourceRepository, items, notes, index: Index, embedder: Embedder, pictures):
        self.sources, self.items, self.notes = sources, items, notes
        self.index, self.embedder, self.pictures = index, embedder, pictures
        self._resume: datetime | None = None

    def _wanted(self) -> dict[str, str]:
        """Notes first: there are few, and you wrote them."""
        return self.notes.stamps() | self.items.stamps()

    def run_batch(self, now: datetime, seconds: float = 10) -> int:
        """Index what is new, for a limited time, so that fetching is not held up."""
        if self._resume and now < self._resume:
            return 0
        wanted, have = self._wanted(), self.index.stamps()
        if gone := [d for d in have if d not in wanted]:
            self.index.remove(gone)
        end, done = time.monotonic() + seconds, 0
        try:
            public = {s.id for s in self.sources.all() if not s.private}
            for doc_id, stamp in wanted.items():
                if have.get(doc_id) == stamp:
                    continue
                if time.monotonic() > end:
                    return done
                if document := self._read(doc_id, public):
                    self._save(document, stamp)
                    done += 1
            while time.monotonic() < end and (waiting := self.index.pending_images(4)):
                self._save_images(waiting)
        except HikmaError as e:
            self._resume = now + PAUSE
            log.warning("index: %s; next try in %s", e, PAUSE)
        return done

    def _read(self, doc_id: str, public: set[str]) -> Document | None:
        try:
            if doc_id.startswith("note:"):
                return self.notes.document(doc_id.removeprefix("note:"))
            item = self.items.item(doc_id)
        except HikmaError:
            return None  # removed a moment ago
        # Loading a picture tells its server that somebody reads this. Never do that for private items.
        images = [(u, a) for a, u in _IMAGE.findall(item["text"]) if u.startswith(("http://", "https://"))] if item["source_id"] in public else []
        return Document(doc_id, item["title"], item["text"], images)

    def _save(self, d: Document, stamp: str) -> None:
        chunks = parts(plain(d.text)) or [""]
        vectors = self.embedder.texts([f"{d.title}\n{c}" for c in chunks])
        self.index.save(d.id, stamp, d.title, chunks, vectors, list(dict(d.images).items())[:MAX_IMAGES])

    def _save_images(self, waiting: list[dict]) -> None:
        for w in waiting:
            try:
                picture = self.pictures.get(w["url"])
            except HikmaError as e:
                self.index.fail_image(w["id"], str(e))
                continue
            self.index.save_image(w["id"], picture, self.embedder.images([picture])[0])

    def status(self) -> dict:
        return self.index.counts() | {"total": len(self._wanted()), "message": self.embedder.error}
