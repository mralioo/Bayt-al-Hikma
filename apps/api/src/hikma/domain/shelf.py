"""Shelves: Dhakira's sources (Obsidian vaults) opened in Bayt al-Hikma. Rules only: no files, no network.

A note is Markdown with optional YAML frontmatter. Bayt al-Hikma keeps in it:
  tags     a list, also counted with the #tags written in the text
  version  1 for a new note, one more on each save; the text before is kept beside the vault (see the adapter)
  status   raw for a note written here, until the GPU worker has indexed it
  created, updated
Links are [[wiki links]], resolved by file name as Obsidian does.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import yaml

FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
WIKI = re.compile(r"(?<!!)\[\[([^\]|#^]+)(?:[#^][^\]|]*)?(?:\|[^\]]*)?\]\]")
HASHTAG = re.compile(r"(?:^|[\s(])#([A-Za-z][\w/-]*)")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
TAG = re.compile(r"^[\w][\w/-]{0,59}$")
TITLE_BAD = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+')


@dataclass(frozen=True)
class Page:
    """One note of a source, as the graph and the statistics see it."""

    source: str
    path: str  # relative to the source, with /
    title: str
    links: tuple[str, ...] = ()  # link targets as written, lower case
    tags: tuple[str, ...] = ()
    words: int = 0
    status: str = ""
    version: int = 0

    @property
    def id(self) -> str:
        return f"{self.source}:{self.path}"


@dataclass
class Parsed:
    front: dict = field(default_factory=dict)
    body: str = ""
    front_text: str = ""  # exactly as it was, kept when the frontmatter cannot be read


def split(text: str) -> Parsed:
    m = FRONT.match(text)
    if not m:
        return Parsed({}, text, "")
    try:
        data = yaml.safe_load(m[1]) or {}
    except yaml.YAMLError:
        data = None
    return Parsed(data if isinstance(data, dict) else {}, text[m.end():], m[0])


def clean_tags(raw) -> list[str]:
    """Tags as Obsidian takes them: a list or one string, with or without #. Anything odd is dropped."""
    items = raw if isinstance(raw, list) else re.split(r"[,\s]+", raw) if isinstance(raw, str) else []
    out = []
    for t in items:
        t = str(t).strip().lstrip("#").lower()
        if TAG.fullmatch(t) and t not in out:
            out.append(t)
    return out


def tags_of(parsed: Parsed) -> list[str]:
    inline = [t.lower() for t in HASHTAG.findall(FENCE.sub("", parsed.body))]
    return clean_tags(clean_tags(parsed.front.get("tags")) + inline)


def links_of(body: str) -> list[str]:
    found = []
    for target in WIKI.findall(FENCE.sub("", body)):
        name = target.strip().rsplit("/", 1)[-1].removesuffix(".md").lower()
        if name and name not in found:
            found.append(name)
    return found


def version_of(front: dict) -> int:
    v = front.get("version")
    return v if isinstance(v, int) and v > 0 else 0


def page(source: str, path: str, text: str) -> Page:
    p = split(text)
    title = path.rsplit("/", 1)[-1].removesuffix(".md")
    return Page(source, path, title, tuple(links_of(p.body)), tuple(tags_of(p)), len(p.body.split()),
                str(p.front.get("status") or ""), version_of(p.front))


def file_name(title: str) -> str:
    """The file is named after the title, so [[links]] to it work in Obsidian too."""
    name = " ".join(TITLE_BAD.sub(" ", title).split()).strip(". ")[:90].strip(". ")
    return name or "Untitled"


def compose(front: dict, body: str) -> str:
    dumped = yaml.safe_dump(front, allow_unicode=True, sort_keys=False, default_flow_style=None).strip()
    return f"---\n{dumped}\n---\n\n{body.lstrip()}" if front else body


def new_note(body: str, tags: list[str], stamp: str) -> str:
    return compose({"tags": clean_tags(tags), "version": 1, "status": "raw", "created": stamp, "updated": stamp, "source": "hikma"}, body)


def revise(text: str, body: str, tags: list[str] | None, stamp: str) -> tuple[str, int]:
    """The next version of a note: the new text, tags if given, one more version, a new time. Other fields stay."""
    old = split(text)
    if old.front_text and not old.front:
        raise ValueError("the frontmatter of this note cannot be read, so it is not changed here; fix it in Obsidian")
    front = dict(old.front)
    version = max(version_of(front), 1 if old.front_text or old.body.strip() else 0) + 1
    front["version"] = version
    if tags is not None:
        front["tags"] = clean_tags(tags)
    front["updated"] = stamp
    front.setdefault("created", stamp)
    return compose(front, body), version


# --- the graph ---------------------------------------------------------------------------------------------------------

def graph(pages: list[Page], mode: str = "union", with_tags: bool = True) -> dict:
    """Notes and their links, and tags, over one source or several.

    union         everything of the chosen sources; a link may cross from one source into another
    intersection  only what more than one source has: notes of the same name, tags used in several, link targets
                  that several sources point to
    """
    by_name: dict[str, list[Page]] = defaultdict(list)
    for p in pages:
        by_name[p.title.lower()].append(p)
    sources = sorted({p.source for p in pages})
    nodes: dict[str, dict] = {}
    edges: dict[tuple, dict] = {}

    def node(key: str, **data) -> None:
        nodes.setdefault(key, {"id": key, **data, "sources": []})
        for s in data.get("sources_of", []):
            if s not in nodes[key]["sources"]:
                nodes[key]["sources"].append(s)
        nodes[key].pop("sources_of", None)

    def edge(a: str, b: str, kind: str) -> None:
        if a != b:
            edges.setdefault((a, b, kind), {"from": a, "to": b, "kind": kind})

    if mode == "intersection":
        tag_sources: dict[str, set] = defaultdict(set)
        target_sources: dict[str, set] = defaultdict(set)
        for p in pages:
            for t in p.tags:
                tag_sources[t].add(p.source)
            for target in p.links:
                target_sources[target].add(p.source)
        for name, same in by_name.items():
            if len({p.source for p in same}) > 1:
                node(f"title:{name}", kind="shared_note", label=same[0].title, sources_of=sorted({p.source for p in same}))
        for t, ss in tag_sources.items():
            if len(ss) > 1:
                node(f"tag:{t}", kind="tag", label=f"#{t}", sources_of=sorted(ss))
        for target, ss in target_sources.items():
            if len(ss) > 1 and f"title:{target}" not in nodes:
                node(f"title:{target}", kind="shared_link", label=target, sources_of=sorted(ss))
        for s in sources:
            node(f"source:{s}", kind="source", label=s, sources_of=[s])
        for key, n in list(nodes.items()):
            if n["kind"] != "source":
                for s in n["sources"]:
                    edge(f"source:{s}", key, "shares")
    else:
        for p in pages:
            node(p.id, kind="note", label=p.title, path=p.path, source=p.source, status=p.status, version=p.version, sources_of=[p.source])
        for p in pages:
            for target in p.links:
                found = by_name.get(target, [])
                here = [q for q in found if q.source == p.source] or found  # the same source first, as in a vault
                if here:
                    edge(p.id, here[0].id, "link" if here[0].source == p.source else "across")
                else:
                    node(f"missing:{target}", kind="missing", label=target, sources_of=[p.source])
                    edge(p.id, f"missing:{target}", "link")
            if with_tags:
                for t in p.tags:
                    node(f"tag:{t}", kind="tag", label=f"#{t}", sources_of=[p.source])
                    edge(p.id, f"tag:{t}", "tag")
    degree = Counter()
    for a, b, _ in edges:
        degree[a] += 1
        degree[b] += 1
    for k, n in nodes.items():
        n["degree"] = degree[k]
    return {"mode": mode, "sources": sources, "nodes": list(nodes.values()), "edges": list(edges.values())}


def stats(pages: list[Page], top: int = 8) -> dict:
    """Per source: notes, words, tags, links, notes nothing links to and that link nowhere, notes still raw."""
    by_source: dict[str, list[Page]] = defaultdict(list)
    for p in pages:
        by_source[p.source].append(p)
    out = {}
    for source, ps in sorted(by_source.items()):
        names = {p.title.lower() for p in ps}
        linked = {t for p in ps for t in p.links if t in names}
        tags = Counter(t for p in ps for t in p.tags)
        links = sum(len(p.links) for p in ps)
        out[source] = {
            "notes": len(ps), "words": sum(p.words for p in ps), "links": links,
            "broken_links": sum(1 for p in ps for t in p.links if t not in names),
            "orphans": sum(1 for p in ps if not p.links and p.title.lower() not in linked),
            "tags": len(tags), "top_tags": [{"tag": t, "notes": n} for t, n in tags.most_common(top)],
            "raw": sum(1 for p in ps if p.status == "raw"),
        }
    shared_titles = sum(1 for t in {p.title.lower() for p in pages} if len({p.source for p in pages if p.title.lower() == t}) > 1)
    tag_sets = {s: {t for p in ps for t in p.tags} for s, ps in by_source.items()}
    shared_tags = set.intersection(*tag_sets.values()) if len(tag_sets) > 1 else set()
    return {"sources": out, "shared": {"notes": shared_titles, "tags": sorted(shared_tags)}}


# --- the other files of a source: what kind each is, so the page knows how to show it ------------------------------

KINDS = {
    "note": (".md",),
    "image": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".bmp", ".ico"),
    "pdf": (".pdf",),
    "audio": (".mp3", ".m4a", ".ogg", ".oga", ".wav", ".flac", ".opus"),
    "video": (".mp4", ".webm", ".mov", ".m4v", ".ogv"),
    "word": (".docx",),
    "sheet": (".xlsx",),
    "table": (".csv", ".tsv"),
    "slides": (".pptx",),
    "html": (".html", ".htm"),
    "text": (".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".log", ".xml", ".ipynb", ".base", ".canvas",
             ".py", ".js", ".ts", ".tsx", ".jsx", ".sh", ".bash", ".ps1", ".sql", ".css", ".java", ".c", ".h", ".cpp", ".go",
             ".rs", ".rb", ".r", ".tex", ".bib", ".env.example"),
}
_KIND_OF = {suffix: kind for kind, suffixes in KINDS.items() for suffix in suffixes}


def kind_of(path: str) -> str:
    """note, image, pdf, audio, video, word, sheet, table, slides, html, text, or other."""
    name = path.rsplit("/", 1)[-1].lower()
    return _KIND_OF.get("." + name.rsplit(".", 1)[-1], "other") if "." in name else "other"

