"""Use cases. They know the ports, never a concrete adapter."""

import logging
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timedelta

from pydantic import BaseModel, SecretStr, ValidationError

from ..domain.models import HikmaError, Item, NotFound, Source
from ..domain.ports import Connector, ItemStore, SecretStore, SourceRepository
from . import pipeline

log = logging.getLogger("hikma")


def secret_fields(connector: Connector) -> list[str]:
    return [name for name, f in connector.Config.model_fields.items() if f.annotation is SecretStr]


class Fetcher:
    """Builds a connector's settings, applies the budget, and runs the pipeline."""

    def __init__(self, connectors: Mapping[str, Connector], items: ItemStore, monthly_budget_usd: float):
        self.connectors, self.items, self.budget = connectors, items, monthly_budget_usd

    def connector(self, kind: str) -> Connector:
        if kind not in self.connectors:
            raise HikmaError(f"no connector named {kind!r}")
        return self.connectors[kind]

    def config(self, kind: str, values: dict) -> BaseModel:
        try:
            return self.connector(kind).Config(**values)
        except ValidationError as e:
            # Build the message by hand: pydantic's own text repeats the input, which may be a secret.
            parts = [f"{'.'.join(map(str, err['loc'])) or 'settings'}: {err['msg']}" for err in e.errors()]
            raise HikmaError("; ".join(parts)) from None

    def fetch(self, kind: str, values: dict, limit: int | None = None) -> list[Item]:
        connector, config = self.connector(kind), self.config(kind, values)
        if cost := connector.cost_per_item_usd:
            affordable = int((self.budget - self.items.spent_this_month()) / cost + 1e-9)
            if affordable < 1:
                raise HikmaError(f"monthly budget of {self.budget:g} USD for paid sources is used up")
            limit = min(limit or affordable, affordable)
        found = connector.fetch(config, limit)
        if cost and found:
            self.items.add_spend(len(found) * cost)
        return pipeline.run(found)


class SourceService:
    def __init__(self, sources: SourceRepository, items: ItemStore, secrets: SecretStore, fetcher: Fetcher):
        self.sources, self.items, self.secrets, self.fetcher = sources, items, secrets, fetcher

    def connectors(self) -> list[dict]:
        return [
            {
                "kind": c.kind, "label": c.label, "help": c.help, "private": c.private_by_default,
                "interval_minutes": c.interval_minutes, "cost_per_item_usd": c.cost_per_item_usd,
                "schema": c.Config.model_json_schema(),
            }
            for c in self.fetcher.connectors.values()
        ]

    def overview(self) -> list[dict]:
        return [self._view(s) for s in self.sources.all()]

    def preview(self, kind: str, config: dict, source_id: str | None = None) -> list[Item]:
        """Try the settings without saving anything."""
        if source_id:
            config = self._with_stored_secrets(self.sources.get(source_id), kind, config)
        return self.fetcher.fetch(kind, config, limit=3)

    def create(self, name: str, kind: str, config: dict, private: bool, interval_minutes: int) -> dict:
        plain, secrets, uri = self._split(kind, config)
        source = self.sources.add(Source("", name, kind, uri, plain, private, True, interval_minutes))
        self.secrets.set(source.id, secrets)
        self.items.request_sync(source.id)
        return self._view(source)

    def update(self, source_id: str, changes: dict) -> dict:
        source = self.sources.get(source_id)
        if (config := changes.pop("config", None)) is not None:
            config = self._with_stored_secrets(source, source.kind, config)
            source.config, secrets, source.uri = self._split(source.kind, config)
            self.secrets.set(source.id, secrets)
        for key, value in changes.items():
            setattr(source, key, value)
        self.sources.update(source)
        return self._view(source)

    def delete(self, source_id: str) -> None:
        self.sources.remove(source_id)
        self.items.remove_source(source_id)
        self.secrets.remove(source_id)

    def request_sync(self, source_id: str) -> None:
        self.sources.get(source_id)
        self.items.request_sync(source_id)

    def _with_stored_secrets(self, source: Source, kind: str, config: dict) -> dict:
        """An empty secret in the form means: keep the stored one."""
        if kind != source.kind:
            raise HikmaError("a source cannot change its connector")
        given = {k: v for k, v in config.items() if v not in ("", None)}
        return self.secrets.get(source.id) | given

    def _split(self, kind: str, values: dict) -> tuple[dict, dict[str, str], str]:
        config = self.fetcher.config(kind, values)
        connector = self.fetcher.connector(kind)
        names = secret_fields(connector)
        secrets = {n: getattr(config, n).get_secret_value() for n in names}
        return config.model_dump(mode="json", exclude=set(names)), secrets, connector.uri(config)

    def _view(self, source: Source) -> dict:
        return asdict(source) | {"state": asdict(self.items.state(source.id))}


class IngestService:
    def __init__(self, sources: SourceRepository, items: ItemStore, secrets: SecretStore, fetcher: Fetcher):
        self.sources, self.items, self.secrets, self.fetcher = sources, items, secrets, fetcher

    def run(self, source: Source) -> int:
        """Ingest one source. A failure is recorded on the source and never raised."""
        self.items.begin_run(source.id)
        error, new = "", 0
        try:
            found = self.fetcher.fetch(source.kind, source.config | self.secrets.get(source.id))
            self.sources.get(source.id)  # it may have been deleted during a slow fetch
            for item in found:
                item.source_id = source.id
            new = self.items.save(found)
            log.info("%s: %d fetched, %d new", source.name, len(found), new)
        except NotFound:
            return 0
        except HikmaError as e:
            error = str(e)
            log.warning("%s: %s", source.name, error)
        except Exception as e:  # one broken source must not stop the others
            error = f"unexpected {type(e).__name__}, see the worker log"
            log.exception("%s failed", source.name)
        self.items.end_run(source.id, error)
        return new

    def run_due(self, now: datetime) -> int:
        return sum(self.run(s) for s in self.sources.all() if self._is_due(s, now))

    def _is_due(self, source: Source, now: datetime) -> bool:
        state = self.items.state(source.id)
        if state.sync_requested:
            return True
        if not source.enabled:
            return False
        return state.last_run is None or now - state.last_run >= timedelta(minutes=source.interval_minutes)
