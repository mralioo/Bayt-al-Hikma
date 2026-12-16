"""Reading, judging and keeping: what the page does with items and notes."""

from urllib.parse import quote

from ..domain.models import VERDICTS, Correction, HikmaError, NotFound
from ..domain.ports import Profile, SourceRepository


class Library:
    def __init__(self, sources: SourceRepository, items, profile: Profile, notes):
        self.sources, self.items, self.profile, self.notes = sources, items, profile, notes

    def overview(self, limit: int) -> list[dict]:
        mine, kept = self.profile.verdicts(), self.notes.kept_items()
        sources = {s.id: s for s in self.sources.all()}
        return [self._complete(i, sources, mine, kept) for i in self.items.library(limit)]

    def item(self, item_id: str) -> dict:
        sources = {s.id: s for s in self.sources.all()}
        return self._complete(self.items.item(item_id), sources, self.profile.verdicts(), self.notes.kept_items())

    def cards(self, ids: list[str]) -> dict[str, dict]:
        """Short descriptions of items and notes. `link` always opens here; `url` is the original, if there is one."""
        sources = {s.id: s for s in self.sources.all()}
        mine, kept = self.profile.verdicts(), self.notes.kept_items()
        found = {}
        for doc_id in dict.fromkeys(ids):
            card = {"id": doc_id, "link": f"/#{quote(doc_id)}"}
            try:
                if doc_id.startswith("note:"):
                    path = doc_id.removeprefix("note:")
                    title, folder = path.rsplit("/", 1)[-1].removesuffix(".md"), path.split("/")[0]
                    found[doc_id] = card | {
                        "kind": "note", "title": title, "source_name": f"Your notes, {folder}", "url": self.notes.origin(path),
                        "date": None, "private": True, "verdict": None, "score": None,
                    }
                else:
                    i = self._complete(self.items.item(doc_id), sources, mine, kept)
                    found[doc_id] = card | {"kind": "item"} | {
                        k: i[k] for k in ("title", "source_name", "url", "date", "private", "verdict", "score")
                    }
                    found[doc_id]["title"] = i["title"] or i["text"][:80]
            except NotFound:
                continue
        return found

    @staticmethod
    def _complete(i: dict, sources: dict, mine: dict, kept: dict) -> dict:
        source = sources.get(i["source_id"])
        return i | {
            "source_name": source.name if source else "Removed source", "private": source.private if source else True,
            "verdict": mine.get(i["id"], i["verdict"]), "corrected": i["id"] in mine, "note": kept.get(i["id"]),
        }

    def judge(self, item_id: str, verdict: str) -> dict:
        if verdict not in VERDICTS:
            raise HikmaError(f"use one of: {', '.join(VERDICTS)}")
        item = self.items.item(item_id)
        self.profile.correct(item_id, Correction(item["title"], verdict, item["source_id"]))
        return self.item(item_id)

    def keep(self, item_id: str) -> dict:
        """Make a note of an item. From then on it belongs to you, not to the cache."""
        i = self.item(item_id)
        if i["note"]:
            return self.notes.read(i["note"])
        parts = [f"# {i['title']}"]
        if i["summary"]:
            parts.append(f"<!-- ai:start -->\n> {' '.join(i['summary'].split())}\n>\n> **Why:** {' '.join(i['why'].split())}\n\n<!-- ai:end -->")
        parts.append("## My notes\n\n")
        if i["url"]:
            parts.append(f"[Original]({i['url']})")
        parts.append(i["text"])
        topics = [i["category"], *i["topics"]] if i["category"] else []
        return self.notes.create(
            "Sources", i["title"], "\n" + "\n\n".join(parts) + "\n", type="source", item=item_id,
            sources=[i["url"] or i["source_name"]], topics=topics, ai_generated=False, reviewed=False,
        )
