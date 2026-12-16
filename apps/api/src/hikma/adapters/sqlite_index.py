"""Words and vectors in SQLite, in a file of their own. Delete it and the worker builds it again."""

import hashlib
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (id TEXT PRIMARY KEY, stamp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chunks (id INTEGER PRIMARY KEY, doc_id TEXT NOT NULL, vec BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS chunks_by_doc ON chunks (doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(title, text, tokenize = 'unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS images (
    id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, url TEXT NOT NULL, alt TEXT NOT NULL, vec BLOB, failed TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS images_by_doc ON images (doc_id);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class SqliteIndex:
    def __init__(self, path: Path, pictures: Path, model: str):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        pictures.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path, self.pictures = path, pictures
        self._cache: dict[str, tuple] = {}
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            known = db.execute("SELECT value FROM meta WHERE key = 'model'").fetchone()
            if known and known[0] != model:  # vectors of two models cannot be compared
                for table in ("docs", "chunks", "words", "images"):
                    db.execute(f"DELETE FROM {table}")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('model', ?)", (model,))
            db.execute("INSERT OR IGNORE INTO meta VALUES ('version', '0')")

    @contextmanager
    def _db(self, change: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
                if change:
                    db.execute("UPDATE meta SET value = value + 1 WHERE key = 'version'")
        finally:
            db.close()

    # --- writing

    def stamps(self) -> dict[str, str]:
        with self._db() as db:
            return {r["id"]: r["stamp"] for r in db.execute("SELECT * FROM docs")}

    def save(self, doc_id: str, stamp: str, title: str, chunks: list[str], vectors: np.ndarray, images: list[tuple[str, str]]) -> None:
        wanted = {hashlib.sha256(f"{doc_id}\n{url}".encode()).hexdigest()[:32]: (url, alt) for url, alt in images}
        with self._db(change=True) as db:
            self._drop_chunks(db, doc_id)
            for text, vector in zip(chunks, vectors, strict=True):
                row = db.execute("INSERT INTO chunks (doc_id, vec) VALUES (?, ?)", (doc_id, vector.astype(np.float32).tobytes())).lastrowid
                db.execute("INSERT INTO words (rowid, title, text) VALUES (?, ?, ?)", (row, title, text))
            for r in db.execute("SELECT id FROM images WHERE doc_id = ?", (doc_id,)).fetchall():
                if r["id"] not in wanted:
                    self._drop_image(db, r["id"])
            db.executemany(
                "INSERT INTO images (id, doc_id, url, alt) VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET alt = excluded.alt",
                [(i, doc_id, url, alt) for i, (url, alt) in wanted.items()],
            )
            db.execute("INSERT OR REPLACE INTO docs VALUES (?, ?)", (doc_id, stamp))

    def remove(self, doc_ids: list[str]) -> None:
        with self._db(change=True) as db:
            for doc_id in doc_ids:
                self._drop_chunks(db, doc_id)
                for r in db.execute("SELECT id FROM images WHERE doc_id = ?", (doc_id,)).fetchall():
                    self._drop_image(db, r["id"])
                db.execute("DELETE FROM docs WHERE id = ?", (doc_id,))

    @staticmethod
    def _drop_chunks(db, doc_id: str) -> None:
        db.execute("DELETE FROM words WHERE rowid IN (SELECT id FROM chunks WHERE doc_id = ?)", (doc_id,))
        db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))

    def _drop_image(self, db, image_id: str) -> None:
        db.execute("DELETE FROM images WHERE id = ?", (image_id,))
        self.picture(image_id).unlink(missing_ok=True)

    def picture(self, image_id: str) -> Path:
        return self.pictures / f"{image_id}.webp"

    def pending_images(self, limit: int) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM images WHERE vec IS NULL AND failed = '' LIMIT ?", (limit,))]

    def save_image(self, image_id: str, picture, vector: np.ndarray) -> None:
        picture.save(self.picture(image_id), "WEBP", quality=80)
        with self._db(change=True) as db:
            db.execute("UPDATE images SET vec = ? WHERE id = ?", (vector.astype(np.float32).tobytes(), image_id))

    def fail_image(self, image_id: str, why: str) -> None:
        with self._db() as db:
            db.execute("UPDATE images SET failed = ? WHERE id = ?", (why, image_id))

    # --- reading

    def _vectors(self, table: str) -> tuple[list, np.ndarray]:
        """All vectors of a table, kept in memory until something changes."""
        with self._db() as db:
            version = db.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()[0]
            if self._cache.get(table, (None,))[0] != version:
                rows = db.execute(f"SELECT id, doc_id, vec FROM {table} WHERE vec IS NOT NULL ORDER BY id").fetchall()
                matrix = np.frombuffer(b"".join(r["vec"] for r in rows), np.float32).reshape(len(rows), -1) if rows else np.zeros((0, 1), np.float32)
                self._cache[table] = version, [(r["id"], r["doc_id"]) for r in rows], matrix
        return self._cache[table][1:]

    def chunks(self):
        return self._vectors("chunks")

    def images(self):
        return self._vectors("images")

    def documents(self) -> tuple[list[str], np.ndarray]:
        """One vector for each document: the mean of its parts."""
        rows, matrix = self.chunks()
        if not rows:
            return [], matrix
        order = list(dict.fromkeys(d for _, d in rows))
        place = {d: n for n, d in enumerate(order)}
        total = np.zeros((len(order), matrix.shape[1]), np.float32)
        np.add.at(total, [place[d] for _, d in rows], matrix)
        return order, total / np.maximum(np.linalg.norm(total, axis=1, keepdims=True), 1e-9)

    def words(self, query: str, limit: int) -> tuple[bool, list[tuple[int, str]]]:
        """Best chunks for the words of a query. True if they hold all words, False if only some."""
        tokens = re.findall(r"\w+", query)[:20]
        if not tokens:
            return True, []
        with self._db() as db:
            for joint in (" AND ", " OR "):
                rows = db.execute(
                    """SELECT words.rowid AS id, doc_id FROM words JOIN chunks ON chunks.id = words.rowid
                       WHERE words MATCH ? ORDER BY bm25(words, 3.0, 1.0) LIMIT ?""",
                    (joint.join(f'"{t}"*' for t in tokens), limit),
                ).fetchall()
                if rows:
                    break
        return joint == " AND ", [(r["id"], r["doc_id"]) for r in rows]

    def chunk_text(self, chunk_id: int) -> str:
        with self._db() as db:
            row = db.execute("SELECT text FROM words WHERE rowid = ?", (chunk_id,)).fetchone()
        return row["text"] if row else ""

    def image(self, image_id: str) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT id, doc_id, url, alt FROM images WHERE id = ? AND vec IS NOT NULL", (image_id,)).fetchone()
        return dict(row) if row else None

    def images_by_alt(self, query: str, limit: int) -> list[str]:
        tokens = re.findall(r"\w+", query.lower())
        if not tokens:
            return []
        with self._db() as db:
            rows = db.execute("SELECT id, alt FROM images WHERE vec IS NOT NULL AND alt != ''").fetchall()
        return [r["id"] for r in rows if set(tokens) <= set(re.findall(r"\w+", r["alt"].lower()))][:limit]

    def counts(self) -> dict:
        with self._db() as db:
            one = lambda q: db.execute(q).fetchone()[0]
            return {
                "documents": one("SELECT COUNT(*) FROM docs"), "images": one("SELECT COUNT(*) FROM images WHERE vec IS NOT NULL"),
                "images_waiting": one("SELECT COUNT(*) FROM images WHERE vec IS NULL AND failed = ''"),
            }
