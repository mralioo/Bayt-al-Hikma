"""Entities of Bayt al-Hikma. Pure data: no I/O, no framework."""

from dataclasses import dataclass, field
from datetime import datetime


class HikmaError(Exception):
    """A problem to show to the user as it is."""


class NotFound(HikmaError):
    pass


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


@dataclass
class SourceState:
    last_run: datetime | None = None
    last_error: str = ""
    item_count: int = 0
    sync_requested: bool = False
