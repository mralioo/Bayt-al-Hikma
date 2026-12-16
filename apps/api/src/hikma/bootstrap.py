"""The only place where ports meet adapters."""

import os
from dataclasses import dataclass
from pathlib import Path

from madina_usul import vault_path

from .adapters.connectors import CONNECTORS
from .adapters.file_secrets import FileSecrets
from .adapters.sqlite_items import SqliteItems
from .adapters.vault_sources import VaultSources
from .application.services import Fetcher, IngestService, SourceService


@dataclass
class App:
    sources: SourceService
    ingest: IngestService
    items: SqliteItems


def build(connectors=CONNECTORS) -> App:
    env = os.environ.get
    data = Path(env("HIKMA_DATA") or "~/.local/share/hikma").expanduser()
    items = SqliteItems(data / "hikma.db")
    fetcher = Fetcher(connectors, items, float(env("HIKMA_PAID_SOURCES_USD") or 10))
    parts = VaultSources(vault_path()), items, FileSecrets(data / "secrets.json"), fetcher
    return App(SourceService(*parts), IngestService(*parts), items)
