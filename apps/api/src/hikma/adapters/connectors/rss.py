from calendar import timegm
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin

import feedparser
import httpx
from pydantic import BaseModel, Field, HttpUrl

from ...application.pipeline import html_to_markdown, html_to_text
from ...domain.models import HikmaError, Item


class _FeedLink(HTMLParser):
    href = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        kind = (a.get("type") or "").lower()
        if tag == "link" and not self.href and kind in ("application/rss+xml", "application/atom+xml"):
            self.href = a.get("href") or ""


class RssConnector:
    kind = "rss"
    label = "Newsletter or blog (URL)"
    help = "Paste the feed address or just the website. Most Substack, Beehiiv and Ghost newsletters have a feed."
    private_by_default = False
    interval_minutes = 60
    cost_per_item_usd = 0.0

    class Config(BaseModel):
        url: HttpUrl = Field(title="URL", examples=["https://example.substack.com"])

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport

    def uri(self, config) -> str:
        return str(config.url)

    def fetch(self, config, limit):
        try:
            with httpx.Client(
                transport=self.transport, timeout=20, follow_redirects=True, headers={"User-Agent": "hikma/0.1"}
            ) as http:
                page = http.get(str(config.url)).raise_for_status()
                feed = feedparser.parse(page.content)
                if not feed.version:
                    finder = _FeedLink()
                    finder.feed(page.text)
                    if not finder.href:
                        raise HikmaError("no feed found at this address; try the email connector instead")
                    feed = feedparser.parse(http.get(urljoin(str(page.url), finder.href)).raise_for_status().content)
        except httpx.HTTPStatusError as e:
            raise HikmaError(f"the site answered {e.response.status_code}") from e
        except httpx.HTTPError as e:
            raise HikmaError(f"could not reach the site: {type(e).__name__}") from e
        if not feed.version:
            raise HikmaError("the address does not contain a readable feed")
        return [self._item(e) for e in feed.entries[:limit]]

    @staticmethod
    def _item(entry) -> Item:
        html = entry.content[0].value if entry.get("content") else entry.get("summary", "")
        when = entry.get("published_parsed") or entry.get("updated_parsed")
        link = entry.get("link", "")
        return Item(
            external_id=entry.get("id") or link or entry.get("title", ""),
            title=html_to_text(entry.get("title", "")), text=html_to_markdown(html, images=True), url=link,
            author=entry.get("author", ""), published=datetime.fromtimestamp(timegm(when), UTC) if when else None,
        )
