"""Semantic search over vault Markdown notes backed by sqlite-vec."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

import sqlite_vec
from pydantic import BaseModel, ConfigDict, Field

from src.vault.reader import VaultReader

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

DEFAULT_INDEX_FILENAME = ".sre-agent-vault-index.sqlite3"


class SearchResult(BaseModel):
    """A semantic vault search hit."""

    model_config = ConfigDict(extra="forbid")

    path: str
    title: str
    snippet: str
    score: float = Field(ge=0.0, le=1.0)
    distance: float = Field(ge=0.0)


class VaultSearchIndex:
    """Build and query a local sqlite-vec index for Markdown vault notes."""

    def __init__(
        self,
        root: str | Path,
        *,
        embedding_model: str = "all-MiniLM-L6-v2",
        database_path: str | Path | None = None,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.embedding_model = embedding_model
        self.database_path = (
            Path(database_path).expanduser().resolve()
            if database_path is not None
            else self.root / DEFAULT_INDEX_FILENAME
        )
        self.reader = VaultReader(self.root)
        self._model: SentenceTransformer | None = None

    def rebuild(self) -> int:
        """Rebuild the full semantic index from the current vault contents."""

        notes = [self.reader.read_note(path) for path in self.reader.list_notes()]
        self.root.mkdir(parents=True, exist_ok=True)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)

        if not notes:
            with self._connect() as connection:
                self._create_metadata_schema(connection)
                self._drop_vector_table(connection)
                self._store_dimension(connection, None)
            return 0

        embeddings = self._encode([note.content for note in notes])
        dimension = len(embeddings[0])

        with self._connect() as connection:
            self._create_metadata_schema(connection)
            self._reset_vector_schema(connection, dimension)
            connection.execute("DELETE FROM notes")
            connection.execute("DELETE FROM note_embeddings")

            for rowid, (note, embedding) in enumerate(zip(notes, embeddings, strict=True), start=1):
                connection.execute(
                    """
                    INSERT INTO notes(rowid, path, title, content, content_hash)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        rowid,
                        note.path,
                        note.title,
                        note.content,
                        self._content_hash(note.content),
                    ),
                )
                connection.execute(
                    "INSERT INTO note_embeddings(rowid, embedding) VALUES (?, ?)",
                    (rowid, sqlite_vec.serialize_float32(embedding)),
                )
            self._store_dimension(connection, dimension)

        return len(notes)

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        rebuild_if_empty: bool = True,
    ) -> list[SearchResult]:
        """Return the nearest Markdown notes for a natural-language query."""

        if limit <= 0:
            return []
        if rebuild_if_empty and not self._has_index():
            self.rebuild()

        query_embedding = self._encode([query])[0]
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    """
                    SELECT notes.path, notes.title, notes.content, matches.distance
                    FROM note_embeddings AS matches
                    JOIN notes ON notes.rowid = matches.rowid
                    WHERE matches.embedding MATCH ? AND k = ?
                    ORDER BY matches.distance
                    """,
                    (sqlite_vec.serialize_float32(query_embedding), limit),
                ).fetchall()
            except sqlite3.OperationalError:
                if not rebuild_if_empty:
                    raise
                self.rebuild()
                return self.search(query, limit=limit, rebuild_if_empty=False)

        return [
            SearchResult(
                path=row["path"],
                title=row["title"],
                snippet=self._snippet(row["content"]),
                distance=float(row["distance"]),
                score=self._score(float(row["distance"])),
            )
            for row in rows
        ]

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.enable_load_extension(True)
        sqlite_vec.load(connection)
        connection.enable_load_extension(False)
        return connection

    def _create_metadata_schema(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                rowid INTEGER PRIMARY KEY,
                path TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS index_metadata (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """,
        )

    def _reset_vector_schema(self, connection: sqlite3.Connection, dimension: int) -> None:
        existing_dimension = self._stored_dimension(connection)
        if existing_dimension != dimension or not self._table_exists(connection, "note_embeddings"):
            self._drop_vector_table(connection)
            connection.execute(
                f"CREATE VIRTUAL TABLE note_embeddings USING vec0(embedding float[{dimension}])",
            )

    def _drop_vector_table(self, connection: sqlite3.Connection) -> None:
        connection.execute("DROP TABLE IF EXISTS note_embeddings")

    def _stored_dimension(self, connection: sqlite3.Connection) -> int | None:
        self._create_metadata_schema(connection)
        row = connection.execute(
            "SELECT value FROM index_metadata WHERE key = 'dimension'",
        ).fetchone()
        if row is None or row["value"] is None:
            return None
        return int(row["value"])

    def _store_dimension(self, connection: sqlite3.Connection, dimension: int | None) -> None:
        connection.execute(
            """
            INSERT INTO index_metadata(key, value)
            VALUES ('dimension', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (str(dimension) if dimension is not None else None,),
        )

    def _table_exists(self, connection: sqlite3.Connection, table: str) -> bool:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        return row is not None

    def _has_index(self) -> bool:
        if not self.database_path.exists():
            return False
        with self._connect() as connection:
            self._create_metadata_schema(connection)
            if not self._table_exists(connection, "note_embeddings"):
                return False
            row = connection.execute("SELECT 1 FROM notes LIMIT 1").fetchone()
            return row is not None

    def _encode(self, texts: list[str]) -> list[list[float]]:
        model = self._load_model()
        vectors: Any = model.encode(texts, normalize_embeddings=True)
        return [
            vector.tolist() if hasattr(vector, "tolist") else list(vector) for vector in vectors
        ]

    def _load_model(self) -> SentenceTransformer:
        from sentence_transformers import SentenceTransformer

        if self._model is None:
            self._model = SentenceTransformer(self.embedding_model)
        return self._model

    @staticmethod
    def _content_hash(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @staticmethod
    def _score(distance: float) -> float:
        return 1.0 / (1.0 + distance)

    @staticmethod
    def _snippet(content: str, *, max_length: int = 240) -> str:
        compact = " ".join(content.split())
        if len(compact) <= max_length:
            return compact
        return compact[: max_length - 1].rstrip() + "..."
