"""Items and run state in SQLite. A cache: it can be deleted and fetched again."""

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import madina_qamus as qamus

from ..domain.models import Analysis, Item, NotFound, Pending, SourceState, verdict_for

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, source_id TEXT NOT NULL, external_id TEXT NOT NULL,
    title TEXT NOT NULL, text TEXT NOT NULL, url TEXT NOT NULL, author TEXT NOT NULL,
    published TEXT, created TEXT NOT NULL, updated TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    UNIQUE (source_id, external_id)
);
CREATE INDEX IF NOT EXISTS items_by_date ON items (COALESCE(published, created) DESC);
CREATE TABLE IF NOT EXISTS source_state (
    source_id TEXT PRIMARY KEY, last_run TEXT, last_error TEXT NOT NULL DEFAULT '',
    sync_requested INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS analyses (
    item_id TEXT PRIMARY KEY, score INTEGER, category TEXT NOT NULL, topics TEXT NOT NULL,
    summary TEXT NOT NULL, why TEXT NOT NULL, model TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    started TEXT NOT NULL, model TEXT NOT NULL, items INTEGER NOT NULL, cost_usd REAL NOT NULL, error TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spend (month TEXT PRIMARY KEY, usd REAL NOT NULL);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _utc(moment: datetime | None) -> str | None:
    return moment.astimezone(UTC).isoformat(timespec="seconds") if moment else None


class SqliteItems:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = path
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")  # API reads while the worker writes
            db.executescript(SCHEMA)
            have = {r["name"] for r in db.execute("PRAGMA table_info(analyses)")}
            for column in ("entities", "relations"):
                if column not in have:
                    db.execute(f"ALTER TABLE analyses ADD COLUMN {column} TEXT NOT NULL DEFAULT '[]'")

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, items: Iterable[Item]) -> int:
        with self._db() as db:
            count = lambda: db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            before, now = count(), _now()
            db.executemany(
                """INSERT INTO items (id, source_id, external_id, title, text, url, author, published, created, updated)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT (source_id, external_id) DO UPDATE SET
                     title = excluded.title, text = excluded.text, url = excluded.url,
                     author = excluded.author, published = excluded.published, updated = excluded.updated
                   WHERE title != excluded.title OR text != excluded.text""",
                [
                    (qamus.new_id("item"), i.source_id, i.external_id, i.title, i.text, i.url, i.author,
                     _utc(i.published), now, now)
                    for i in items
                ],
            )
            return count() - before

    def latest(self, source_id: str | None, limit: int) -> list[dict]:
        """Return items as Qamus `item` records."""
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM items WHERE ? IS NULL OR source_id = ? ORDER BY COALESCE(published, created) DESC LIMIT ?",
                (source_id, source_id, limit),
            ).fetchall()
        records = []
        for row in rows:
            d = dict(row)
            d["from"] = d.pop("source_id")
            d["source"] = "hikma.worker"
            records.append({k: v for k, v in d.items() if v is not None})
        return records

    def remove_source(self, source_id: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM analyses WHERE item_id IN (SELECT id FROM items WHERE source_id = ?)", (source_id,))
            db.execute("DELETE FROM items WHERE source_id = ?", (source_id,))
            db.execute("DELETE FROM source_state WHERE source_id = ?", (source_id,))

    def state(self, source_id: str) -> SourceState:
        with self._db() as db:
            row = db.execute("SELECT * FROM source_state WHERE source_id = ?", (source_id,)).fetchone()
            count = db.execute("SELECT COUNT(*) FROM items WHERE source_id = ?", (source_id,)).fetchone()[0]
        if not row:
            return SourceState(item_count=count)
        last = datetime.fromisoformat(row["last_run"]) if row["last_run"] else None
        return SourceState(last, row["last_error"], count, bool(row["sync_requested"]))

    def _set(self, source_id: str, **values) -> None:
        columns = ", ".join(values)
        marks = ", ".join("?" * len(values))
        updates = ", ".join(f"{c} = excluded.{c}" for c in values)
        with self._db() as db:
            db.execute(
                f"INSERT INTO source_state (source_id, {columns}) VALUES (?, {marks}) "
                f"ON CONFLICT (source_id) DO UPDATE SET {updates}",
                (source_id, *values.values()),
            )

    def request_sync(self, source_id: str) -> None:
        self._set(source_id, sync_requested=1)

    def begin_run(self, source_id: str) -> None:
        # Cleared first, so a request made during the run leads to another run.
        self._set(source_id, sync_requested=0, last_run=_now())

    def end_run(self, source_id: str, error: str) -> None:
        self._set(source_id, last_error=error)

    # --- analyses

    def pending(self, source_ids: list[str], since_days: int, limit: int) -> list[tuple[str, Pending]]:
        """Newest items without a rating, or changed since they were rated, with their source id."""
        since = _utc(datetime.now(UTC) - timedelta(days=since_days))
        marks = ", ".join("?" * len(source_ids))
        with self._db() as db:
            rows = db.execute(
                f"""SELECT i.* FROM items i LEFT JOIN analyses a ON a.item_id = i.id
                    WHERE i.source_id IN ({marks}) AND COALESCE(i.published, i.created) >= ?
                      AND (a.item_id IS NULL OR i.updated > a.created)
                    ORDER BY COALESCE(i.published, i.created) DESC LIMIT ?""",
                (*source_ids, since, limit),
            ).fetchall()
        return [(r["source_id"], Pending(r["id"], r["title"], r["text"], "")) for r in rows]

    def save_analyses(self, analyses: list[Analysis]) -> None:
        with self._db() as db:
            db.executemany(
                """INSERT OR REPLACE INTO analyses (item_id, score, category, topics, summary, why, model, created, entities, relations)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                [(a.item_id, a.score, a.category, json.dumps(a.topics), a.summary, a.why, a.model, _now(),
                  json.dumps(a.entities), json.dumps(a.relations)) for a in analyses],
            )

    def log_run(self, model: str, items: int, cost_usd: float, error: str) -> None:
        with self._db() as db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?)", (_now(), model, items, cost_usd, error))

    def ai_spent_this_month(self) -> float:
        with self._db() as db:
            return db.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM runs WHERE started LIKE ?", (_now()[:7] + "%",)).fetchone()[0]

    def last_run(self) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def library(self, limit: int) -> list[dict]:
        """Items with their ratings, without the text."""
        with self._db() as db:
            rows = db.execute(
                """SELECT i.id, i.source_id, i.title, i.author, i.url, COALESCE(i.published, i.created) AS date,
                          a.score, a.category, a.topics, a.summary, a.why, a.model, a.entities, a.relations
                   FROM items i LEFT JOIN analyses a ON a.item_id = i.id ORDER BY date DESC LIMIT ?""", (limit,),
            ).fetchall()
        return [self._rated(dict(r)) for r in rows]

    def stamps(self) -> dict[str, str]:
        """When each item last changed, newest item first."""
        with self._db() as db:
            # The length catches a second change within the same second.
            return {r["id"]: r["stamp"] for r in db.execute("SELECT id, updated || '/' || LENGTH(text) AS stamp FROM items ORDER BY COALESCE(published, created) DESC")}

    def texts(self, ids: list[str]) -> dict[str, str]:
        with self._db() as db:
            return {i: r["text"] for i in ids if (r := db.execute("SELECT text FROM items WHERE id = ?", (i,)).fetchone())}

    def item(self, item_id: str) -> dict:
        with self._db() as db:
            row = db.execute(
                """SELECT i.*, COALESCE(i.published, i.created) AS date, a.score, a.category, a.topics, a.summary, a.why, a.model,
                          a.entities, a.relations
                   FROM items i LEFT JOIN analyses a ON a.item_id = i.id WHERE i.id = ?""", (item_id,),
            ).fetchone()
        if not row:
            raise NotFound("item not found")
        return self._rated(dict(row))

    @staticmethod
    def _rated(row: dict) -> dict:
        for column in ("topics", "entities", "relations"):
            row[column] = json.loads(row[column] or "[]")
        row["verdict"] = verdict_for(row["score"]) if row["score"] is not None else None
        return row

    def spent_this_month(self) -> float:
        with self._db() as db:
            row = db.execute("SELECT usd FROM spend WHERE month = ?", (_now()[:7],)).fetchone()
        return row["usd"] if row else 0.0

    def add_spend(self, usd: float) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO spend VALUES (?, ?) ON CONFLICT (month) DO UPDATE SET usd = usd + excluded.usd",
                (_now()[:7], usd),
            )
