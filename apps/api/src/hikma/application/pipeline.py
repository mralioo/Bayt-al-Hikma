"""The ingestion pipeline: fetch → stages → store.

A stage takes items and yields items. Add one by writing a function and putting
it in STAGES.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from html.parser import HTMLParser

from ..domain.models import Item

Stage = Callable[[Iterable[Item]], Iterable[Item]]

_HIDDEN = {"script", "style", "head", "title", "template"}
_BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in _HIDDEN:
            self.hidden += 1
        if tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _HIDDEN and self.hidden:
            self.hidden -= 1
        if tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = (re.sub(r"[ \t\r\f\v\xa0\u200b\u200c\xad\u034f]+", " ", line).strip() for line in "".join(parser.parts).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def html_to_markdown(html: str, images: bool = False) -> str:
    """Keep headings, lists, links and code, so that an article reads well in the editor."""
    from bs4 import BeautifulSoup
    from markdownify import MarkdownConverter

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "title", "template", *([] if images else ["img"])]):
        tag.decompose()
    for link in soup("a"):
        if not str(link.get("href", "")).startswith(("http://", "https://")):
            link.unwrap()
    # Newsletters use tables for layout. A real table has header cells.
    for table in soup("table"):
        if not table.find("th"):
            for tag in [*table(["tbody", "thead", "tr", "td"]), table]:
                tag.name = "div"
    text = MarkdownConverter(heading_style="ATX", bullets="-", wrap=False).convert_soup(soup)
    text = re.sub(r"[\u200b\u200c\xad\u034f]+", "", text).replace("\xa0", " ")
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()


def normalize(items: Iterable[Item]) -> Iterator[Item]:
    for item in items:
        item.text = item.text.strip()
        item.title = " ".join(item.title.split()) or item.text.partition("\n")[0][:100]
        if not item.url.startswith(("http://", "https://")):
            item.url = ""
        yield item


def drop_empty(items: Iterable[Item]) -> Iterator[Item]:
    return (i for i in items if i.external_id and (i.title or i.text))


def drop_repeats(items: Iterable[Item]) -> Iterator[Item]:
    seen = set()
    for item in items:
        if item.external_id not in seen:
            seen.add(item.external_id)
            yield item


STAGES: list[Stage] = [normalize, drop_empty, drop_repeats]


def run(items: Iterable[Item], stages: Iterable[Stage] = STAGES) -> list[Item]:
    for stage in stages:
        items = stage(items)
    return list(items)
