"""The knowledge graph: how items, notes, sources, topics, names and pages hang together.

It is computed from what is stored, so it is never out of date. Each edge names the documents
that prove it.
"""

import re
from collections import defaultdict
from urllib.parse import unquote, urlsplit

import numpy as np

from ..domain.ports import Index

SIMILAR = 0.60
NEIGHBOURS = 3
_URL = re.compile(r"\]\(<?(https?://[^\s)>]+)")
_WIKI = re.compile(r"\[\[([^\]|#]+)")


def page(url: str) -> str:
    """One name for all addresses of the same thing. A GitHub repository counts as one thing."""
    p = urlsplit(url)
    host, path = (p.hostname or "").removeprefix("www."), [x for x in p.path.split("/") if x]
    if host == "github.com":
        path = path[:2]
    if host == "arxiv.org" and len(path) > 1:
        path = ["abs", re.sub(r"(v\d+)?(\.pdf)?$", "", path[1])]
    key = re.search(r"(?:^|&)((?:v|id)=[\w-]+)", p.query)  # YouTube, Hacker News and others name the page here
    return "/".join([host, *path]) + (f"?{key[1]}" if key else "")


def tag(url: str) -> str:
    """Many sites link to a page for each tag. That is a topic, chosen by the author."""
    m = re.search(r"/(?:tags?|topics?|category)/([\w%+-]+)/?$", urlsplit(url).path, re.IGNORECASE)
    return unquote(m[1]).replace("-", " ").replace("+", " ").lower() if m else ""


class GraphService:
    def __init__(self, library, index: Index):
        self.library, self.index = library, index

    def graph(self, limit: int = 400, noise: bool = False) -> dict:
        items = [i for i in self.library.overview(limit) if noise or i["verdict"] != "noise"]
        texts, notes = self.library.items.texts([i["id"] for i in items]), self.library.notes.documents()
        nodes: dict[str, dict] = {}
        edges: dict[tuple, dict] = {}

        def edge(a: str, b: str, kind: str, proof: str, label: str = "") -> None:
            e = edges.setdefault((a, b, kind, label), {"from": a, "to": b, "kind": kind, "label": label or kind, "evidence": []})
            if proof not in e["evidence"]:
                e["evidence"].append(proof)

        cards = self.library.cards([i["id"] for i in items] + [n.id for n in notes])
        for doc_id, card in cards.items():
            nodes[doc_id] = {"id": doc_id, "kind": card["kind"], "label": card["title"], **card}
        sources = {s.id: s for s in self.library.sources.all()}

        by_page = {page(i["url"]): i["id"] for i in items if i["url"]}
        mentions = defaultdict(set)
        addresses = {}
        names = {e["name"].lower() for i in items for e in i["entities"]}

        def about(doc_id: str, topic: str, url: str = "") -> None:
            """A topic that is also a name, such as "datasette", is one node."""
            key = f"name:{topic}" if topic in names else f"topic:{topic}"
            nodes.setdefault(key, {"id": key, "kind": "topic", "label": topic, "url": url})
            edge(doc_id, key, "mentions" if topic in names else "about", doc_id)

        for i in items:
            known = {}
            for e in i["entities"]:
                key = known[e["name"].lower()] = f"name:{e['name'].lower()}"
                nodes.setdefault(key, {"id": key, "kind": "name", "label": e["name"], "type": e["kind"], "url": ""})
                edge(i["id"], key, "mentions", i["id"])
            for r in i["relations"]:
                a, b = known.get(r["subject"].lower()), known.get(r["object"].lower())
                if a and b and a != b:
                    edge(a, b, "fact", i["id"], r["relation"])
        for i in items:
            if s := sources.get(i["source_id"]):
                nodes[s.id] = {"id": s.id, "kind": "source", "label": s.name, "url": s.uri if s.uri.startswith("http") else ""}
                edge(i["id"], s.id, "from", i["id"])
            for t in i["topics"]:
                about(i["id"], t)
        titles = {n.title.lower(): n.id for n in notes}
        for n in notes:
            for target in _WIKI.findall(n.text):
                if (other := titles.get(target.strip().lower())) and other != n.id:
                    edge(n.id, other, "links to", n.id)
        kept = {item: f"note:{path}" for item, path in self.library.notes.kept_items().items()}
        for item, note in kept.items():
            if item in nodes and note in nodes:
                edge(note, item, "kept from", note)

        # Several documents that point to the same page have something in common.
        for doc_id, text in [*texts.items(), *((n.id, n.text) for n in notes)]:
            for url in set(_URL.findall(text)):
                if topic := tag(url):
                    about(doc_id, topic, url)
                    continue
                name = page(url)
                if (other := by_page.get(name)) and other in nodes:
                    if other != doc_id and kept.get(other) != doc_id:
                        edge(doc_id, other, "links to", doc_id)
                elif name and not name.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
                    mentions[name].add(doc_id)
                    addresses.setdefault(name, url if "github.com/" not in name else f"https://{name}")
        for name, docs in mentions.items():
            if len({d for d in docs if d not in kept.values()}) > 1:
                nodes[f"page:{name}"] = {"id": f"page:{name}", "kind": "page", "label": name, "url": addresses[name]}
                for d in docs:
                    edge(d, f"page:{name}", "links to", d)

        ids, matrix = self.index.documents()
        here = [n for n, d in enumerate(ids) if d in nodes]
        if len(here) > 1:
            near = matrix[here] @ matrix[here].T
            np.fill_diagonal(near, 0)
            for a, row in enumerate(near):
                for b in np.argsort(-row)[:NEIGHBOURS]:
                    x, y = sorted((ids[here[a]], ids[here[b]]))
                    if row[b] >= SIMILAR and kept.get(x) != y:
                        edge(x, y, "similar", x)
                        edges[x, y, "similar", ""]["evidence"] = [x, y]

        # A topic or name seen once connects nothing.
        degree = defaultdict(int)
        for e in edges.values():
            degree[e["from"]] += 1
            degree[e["to"]] += 1
        facts = {x for e in edges.values() if e["kind"] == "fact" for x in (e["from"], e["to"])}
        dropped = {k for k, v in nodes.items() if v["kind"] in ("topic", "name") and degree[k] < 2 and k not in facts}
        return {
            "nodes": [v | {"degree": degree[k]} for k, v in nodes.items() if k not in dropped],
            "edges": [e for e in edges.values() if e["from"] not in dropped and e["to"] not in dropped],
        }
