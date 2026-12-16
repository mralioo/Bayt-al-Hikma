"""Find by words and by meaning, and find what is alike. Every answer carries its source and links."""

import numpy as np

from ..domain.models import NotFound
from ..domain.ports import Embedder, Index, Profile

# Measured on real posts with English, German and Arabic questions.
FLOOR = 0.30       # unrelated texts stay below this
RELATED = 0.50
SAME_STORY = 0.85  # the same news told twice, also in two languages
IMAGE_FLOOR = 0.07
LOOSE = 0.1        # weight of a match on some of the words
VALUE = {"signal": 1.0, "maybe": 0.5, "noise": 0.0}


class SearchService:
    def __init__(self, library, index: Index, embedder: Embedder, profile: Profile):
        self.library, self.index, self.embedder, self.profile = library, index, embedder, profile

    def search(self, query: str, limit: int = 30) -> dict:
        """Two rankings, by words and by meaning, joined by reciprocal rank."""
        all_words, hits = self.index.words(query, 100)
        rankings = {"words": hits}
        meaning = self.embedder.ready("text")
        if meaning:
            rows, matrix = self.index.chunks()
            if rows:
                near = matrix @ self.embedder.texts([query])[0]
                rankings["meaning"] = [rows[i] for i in np.argsort(-near)[:100] if near[i] >= FLOOR]
                if not all_words:
                    # Some shared words, such as "how do I", prove little. They only help what also fits in meaning.
                    fits = {d for _, d in rankings["meaning"]}
                    rankings["words"] = [h for h in hits if h[1] in fits]
        else:
            self.embedder.warm("text")
        score, best, how = {}, {}, {}
        for name, ranking in rankings.items():
            first = {}  # the best passage of each document
            for chunk, doc in ranking:
                first.setdefault(doc, chunk)
            for rank, (doc, chunk) in enumerate(first.items()):
                score[doc] = score.get(doc, 0) + (LOOSE if name == "words" and not all_words else 1) / (60 + rank)
                best.setdefault(doc, chunk)
                how.setdefault(doc, []).append(name)
        order = sorted(score, key=score.get, reverse=True)[:limit]
        cards = self.library.cards(order)
        return {
            "results": [cards[d] | {"snippet": self.index.chunk_text(best[d]).removeprefix(cards[d]["title"]).strip()[:400], "found_by": how[d]} for d in order if d in cards],
            "images": self._images(query), "meaning": meaning,
        }

    def _images(self, query: str, limit: int = 24) -> list[dict]:
        found = self.index.images_by_alt(query, limit)
        if self.embedder.ready("image_query"):
            rows, matrix = self.index.images()
            if rows:
                near = matrix @ self.embedder.image_query(query)
                found += [rows[i][0] for i in np.argsort(-near)[:limit] if near[i] >= IMAGE_FLOOR]
        else:
            self.embedder.warm("image_query")
        return self._pictures(list(dict.fromkeys(found))[:limit])

    def _pictures(self, ids: list[str]) -> list[dict]:
        images = [i for i in map(self.index.image, ids) if i]
        cards = self.library.cards([i["doc_id"] for i in images])
        return [
            {"id": i["id"], "alt": i["alt"], "thumbnail": f"/api/images/{i['id']}", "url": i["url"] if i["url"].startswith("http") else "",
             "from": cards[i["doc_id"]]}
            for i in images if i["doc_id"] in cards
        ]

    def similar_images(self, image_id: str, limit: int = 12) -> list[dict]:
        rows, matrix = self.index.images()
        place = next((n for n, (i, _) in enumerate(rows) if i == image_id), None)
        if place is None:
            raise NotFound("picture not found")
        near = matrix @ matrix[place]
        return self._pictures([rows[i][0] for i in np.argsort(-near) if i != place][:limit])

    def related(self, doc_id: str, limit: int = 6) -> dict:
        ids, matrix = self.index.documents()
        if doc_id not in ids:
            return {"results": [], "guess": None}
        near = matrix @ matrix[ids.index(doc_id)]
        order = [(ids[i], float(near[i])) for i in np.argsort(-near) if near[i] >= RELATED and ids[i] != doc_id]
        own = self._own(doc_id)  # an item and the note made from it are the same text
        order = [(d, n) for d, n in order if d != own]
        cards = self.library.cards([d for d, _ in order[:limit]])
        return {
            "results": [cards[d] | {"similarity": round(n, 2), "same_story": n >= SAME_STORY} for d, n in order[:limit] if d in cards],
            "guess": self._guess(doc_id, order),
        }

    def _own(self, doc_id: str) -> str | None:
        kept = self.library.notes.kept_items()
        if doc_id in kept:
            return f"note:{kept[doc_id]}"
        return next((item for item, path in kept.items() if f"note:{path}" == doc_id), None)

    def _guess(self, doc_id: str, order: list[tuple[str, float]]) -> dict | None:
        """What you would say, going by the most similar items you judged. Costs nothing and stays here."""
        mine = self.profile.verdicts()
        like = [(d, n) for d, n in order if d in mine][:5]
        if doc_id in mine or len(like) < 3:
            return None
        value = sum(VALUE[mine[d]] * n for d, n in like) / sum(n for _, n in like)
        return {"verdict": "signal" if value >= 0.67 else "noise" if value <= 0.33 else "maybe", "based_on": len(like)}
