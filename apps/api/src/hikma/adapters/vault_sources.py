"""Sources as Qamus records in the vault: `_system/sources/*.md`."""

import logging
from pathlib import Path

import madina_qamus as qamus

from ..domain.models import NotFound, Source

log = logging.getLogger("hikma")
FIELDS = ("name", "kind", "uri", "config", "private", "enabled", "interval_minutes")


class VaultSources:
    def __init__(self, vault: Path):
        self.folder = vault / "_system" / "sources"

    def _records(self) -> list[qamus.Record]:
        found = []
        for path in sorted(self.folder.glob("*.md")):
            try:
                record = qamus.load(path)
                self._source(record)
                found.append(record)
            except FileNotFoundError:
                continue  # deleted by the other service just now
            except (ValueError, KeyError) as e:
                log.warning("skipped %s: %s", path, e)
        return found

    @staticmethod
    def _source(record: qamus.Record) -> Source:
        d = record.data
        if not d["id"].startswith("source:"):
            raise ValueError("not a source")
        interval = d.get("interval_minutes", 60)
        if type(interval) is not int or interval < 1 or not isinstance(d.get("config", {}), dict):
            raise ValueError("bad config or interval_minutes")
        return Source(
            d["id"], str(d.get("name", d["uri"])), d["kind"], d["uri"], d.get("config", {}),
            d["private"], d.get("enabled", True), interval,
        )

    def _record(self, source_id: str) -> qamus.Record:
        for record in self._records():
            if record.data["id"] == source_id:
                return record
        raise NotFound("source not found")

    def all(self) -> list[Source]:
        return [self._source(r) for r in sorted(self._records(), key=lambda r: r.data["created"])]

    def get(self, source_id: str) -> Source:
        return self._source(self._record(source_id))

    def add(self, source: Source) -> Source:
        record = qamus.create(self.folder, "source", "hikma.api", **{f: getattr(source, f) for f in FIELDS})
        return self._source(record)

    def update(self, source: Source) -> None:
        record = self._record(source.id)
        record.data |= {f: getattr(source, f) for f in FIELDS}
        record.save()

    def remove(self, source_id: str) -> None:
        self._record(source_id).path.unlink()
