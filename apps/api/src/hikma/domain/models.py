"""Entities of Bayt al-Hikma. Pure data: no I/O, no framework."""

from dataclasses import dataclass, field
from datetime import datetime


class HikmaError(Exception):
    """A problem to show to the user as it is."""


class NotFound(HikmaError):
    pass


class Conflict(HikmaError):
    pass


class AnalystRefused(HikmaError):
    """The model answered, but not with usable ratings. Trying again would cost money for nothing."""


@dataclass
class Source:
    id: str
    name: str
    kind: str  # name of the connector that reads it
    uri: str
    config: dict = field(default_factory=dict)  # never contains secrets
    private: bool = True
    enabled: bool = True
    interval_minutes: int = 60


@dataclass
class Item:
    """One message, post, article or note, whatever it came from."""

    external_id: str
    title: str = ""
    text: str = ""  # may be HTML until the pipeline has normalized it
    url: str = ""
    author: str = ""
    published: datetime | None = None
    source_id: str = ""


VERDICTS = ("signal", "maybe", "noise")
CATEGORIES = (
    "AI & agents", "Engineering", "Research", "Tools", "Security", "Startups & business", "Society", "Personal", "Other",
)


def verdict_for(score: int) -> str:
    return "signal" if score >= 7 else "maybe" if score >= 4 else "noise"


@dataclass
class Analysis:
    """A model's opinion of one item."""

    item_id: str
    score: int | None  # 0 to 10; None if the model could not rate it
    category: str = "Other"
    topics: list[str] = field(default_factory=list)
    summary: str = ""
    why: str = ""
    model: str = ""
    entities: list[dict] = field(default_factory=list)  # name, kind
    relations: list[dict] = field(default_factory=list)  # subject, relation, object


@dataclass
class Correction:
    """You disagreed with, or confirmed, a verdict. Later ratings learn from it."""

    title: str
    verdict: str
    source_id: str = ""


@dataclass
class Document:
    """What the search index reads. `id` is an item id, or "note:" and a path."""

    id: str
    title: str
    text: str
    images: list[tuple[str, str]] = field(default_factory=list)  # address, description


@dataclass
class Pending:
    id: str
    title: str
    text: str
    source_name: str


@dataclass
class SourceState:
    last_run: datetime | None = None
    last_error: str = ""
    item_count: int = 0
    sync_requested: bool = False
