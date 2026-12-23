"""The only place where ports meet adapters."""

import os
import socket
from dataclasses import dataclass
from pathlib import Path

from madina_usul import vault_path

from .adapters.city_analyst import CityAnalyst, Preferred
from .adapters.claude_analyst import ClaudeAnalyst
from .adapters.connectors import CONNECTORS
from .adapters.file_secrets import FileSecrets
from .adapters.image_fetcher import ImageFetcher
from .adapters.local_embedder import LocalEmbedder
from .adapters.ollama_analyst import OllamaAnalyst
from .adapters.projects import GitProjects, Obsidian, default_root
from .adapters.shelves import DhakiraSources, Mounted, SourceFolder
from .adapters.sqlite_index import SqliteIndex
from .adapters.sqlite_items import SqliteItems
from .adapters.vault_notes import VaultNotes
from .adapters.vault_profile import VaultProfile
from .adapters.vault_sources import VaultSources
from .application.analysis import AnalysisService
from .application.graph import GraphService
from .application.indexing import IndexService
from .application.library import Library
from .application.projects import ProjectService
from .application.search import SearchService
from .application.services import Fetcher, IngestService, SourceService
from .application.shelves import ShelfService


@dataclass
class App:
    sources: SourceService
    ingest: IngestService
    items: SqliteItems
    analysis: AnalysisService
    library: Library
    index: IndexService
    search: SearchService
    graph: GraphService
    shelves: ShelfService
    projects: ProjectService

    def status(self) -> dict:
        load_env()
        return self.analysis.status()


_repo = Path(__file__).resolve().parents[4]
ENV_FILES = [_repo / ".env", _repo.parent / ".env"]  # this repo, or the city around it
OURS = ("ANTHROPIC_", "HIKMA_", "MADINA_", "SINAA_MACHINE")  # the last: the node's name, for commits of projects
_at_start = frozenset(os.environ)


def load_env() -> None:
    """Read the .env files; the first one wins. Called again by the worker, so a new key works without a restart.

    Variables set outside the file win.
    """
    if "HIKMA_NO_ENV_FILE" in os.environ:
        return
    lines = [line for f in reversed(ENV_FILES) if f.is_file() for line in f.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        name, found, value = line.strip().removeprefix("export ").partition("=")
        name, value = name.strip(), value.strip().strip("\"'")
        if found and value and name.startswith(OURS) and name not in _at_start:
            os.environ[name] = value


def build(connectors=CONNECTORS, analysts=None, embedder=None, pictures=None, dhakira=None, projects=None) -> App:
    load_env()
    env = os.environ.get
    data = Path(env("HIKMA_DATA") or "~/.local/share/hikma").expanduser()
    items = SqliteItems(data / "hikma.db")
    fetcher = Fetcher(connectors, items, float(env("HIKMA_PAID_SOURCES_USD") or 10))
    sources, profile, notes = VaultSources(vault_path()), VaultProfile(vault_path()), VaultNotes(vault_path())
    parts = sources, items, FileSecrets(data / "secrets.json"), fetcher
    # Through the city's gateway when it answers; the models set directly stay for when it does not.
    analysts = [Preferred(CityAnalyst("default"), ClaudeAnalyst()), Preferred(CityAnalyst("private"), OllamaAnalyst())] if analysts is None else analysts
    analysis = AnalysisService(sources, items, profile, analysts, float(env("HIKMA_AI_USD") or 10))
    library = Library(sources, items, profile, notes)
    embedder = embedder or LocalEmbedder(data / "models")
    index = SqliteIndex(data / "index.db", data / "images", embedder.name)
    return App(
        SourceService(*parts), IngestService(*parts), items, analysis, library,
        IndexService(sources, items, notes, index, embedder, pictures or ImageFetcher(vault_path())),
        SearchService(library, index, embedder, profile), GraphService(library, index),
        ShelfService(dhakira or DhakiraSources(env("HIKMA_DHAKIRA") or "http://127.0.0.1:8080"), Mounted(data / "shelves.json"), SourceFolder),
        ProjectService(projects or GitProjects(
            default_root(), Path(env("MADINA_BRAIN_LINK") or "~/.local/share/madina/brain").expanduser(),  # where node.sh links the brain
            env("HIKMA_NODE") or env("SINAA_MACHINE") or socket.gethostname(),
            # Obsidian's list of vaults: found by itself, or the file HIKMA_OBSIDIAN names ("none": leave Obsidian alone)
            Obsidian(None if not env("HIKMA_OBSIDIAN") else [] if env("HIKMA_OBSIDIAN") == "none" else [Path(env("HIKMA_OBSIDIAN")).expanduser()]))),
    )
