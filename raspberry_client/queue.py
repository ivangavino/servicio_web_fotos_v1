import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class TransmissionQueue:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS transmissions (
                    session_id TEXT PRIMARY KEY,
                    terrain_id INTEGER NOT NULL,
                    session_dir TEXT NOT NULL,
                    manifest_path TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'PENDING',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_attempt_at TEXT,
                    next_attempt_at TEXT,
                    last_error TEXT,
                    definitive_confirmation INTEGER NOT NULL DEFAULT 0,
                    completed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transmission_files (
                    file_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES transmissions(session_id) ON DELETE CASCADE,
                    relative_path TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'PENDING',
                    confirmed_at TEXT,
                    last_error TEXT
                );
                CREATE INDEX IF NOT EXISTS ix_transmissions_due
                    ON transmissions(state, next_attempt_at);
                """
            )

    def enqueue(self, session_dir: Path) -> str:
        session_dir = session_dir.resolve()
        manifest_path = session_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        session_id = str(uuid.UUID(manifest["sesion_id"]))
        if not isinstance(manifest.get("archivos"), list):
            raise ValueError("manifest.json no contiene archivos")
        now = utc_now()
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO transmissions (
                    session_id, terrain_id, session_dir, manifest_path, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    session_dir=excluded.session_dir,
                    manifest_path=excluded.manifest_path,
                    updated_at=excluded.updated_at
                """,
                (
                    session_id,
                    int(manifest["terreno_id"]),
                    str(session_dir),
                    str(manifest_path),
                    now,
                    now,
                ),
            )
            for item in manifest["archivos"]:
                relative = item.get("metadatos", {}).get("ruta_relativa", item["nombre"])
                candidate = (session_dir / relative).resolve()
                if session_dir != candidate and session_dir not in candidate.parents:
                    raise ValueError(f"Ruta local insegura: {relative}")
                if not candidate.is_file():
                    raise FileNotFoundError(candidate)
                db.execute(
                    """
                    INSERT INTO transmission_files(file_id, session_id, relative_path)
                    VALUES (?, ?, ?)
                    ON CONFLICT(file_id) DO UPDATE SET relative_path=excluded.relative_path
                    """,
                    (item["archivo_id"], session_id, relative),
                )
        return session_id

    def due(self, limit: int = 10) -> list[sqlite3.Row]:
        now = utc_now()
        with self.connect() as db:
            return list(
                db.execute(
                    """
                    SELECT * FROM transmissions
                    WHERE definitive_confirmation = 0
                      AND state NOT IN ('PERMANENT_FAILURE')
                      AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                    ORDER BY created_at LIMIT ?
                    """,
                    (now, limit),
                )
            )

    def files(self, session_id: str) -> list[sqlite3.Row]:
        with self.connect() as db:
            return list(
                db.execute("SELECT * FROM transmission_files WHERE session_id=?", (session_id,))
            )

    def mark_attempt(self, session_id: str) -> None:
        with self.connect() as db:
            db.execute(
                """UPDATE transmissions SET attempts=attempts+1, last_attempt_at=?,
                   state='SENDING', updated_at=? WHERE session_id=?""",
                (utc_now(), utc_now(), session_id),
            )

    def mark_file_confirmed(self, file_id: str) -> None:
        with self.connect() as db:
            db.execute(
                "UPDATE transmission_files SET state='CONFIRMED', confirmed_at=?, last_error=NULL WHERE file_id=?",
                (utc_now(), file_id),
            )

    def mark_completed(self, session_id: str) -> None:
        with self.connect() as db:
            now = utc_now()
            db.execute(
                """UPDATE transmissions SET state='COMPLETED', definitive_confirmation=1,
                   completed_at=?, updated_at=?, last_error=NULL WHERE session_id=?""",
                (now, now, session_id),
            )

    def mark_error(
        self, session_id: str, error: str, next_attempt: str | None, permanent: bool
    ) -> None:
        with self.connect() as db:
            db.execute(
                """UPDATE transmissions SET state=?, last_error=?, next_attempt_at=?, updated_at=?
                   WHERE session_id=?""",
                (
                    "PERMANENT_FAILURE" if permanent else "RETRY",
                    error[:2000],
                    next_attempt,
                    utc_now(),
                    session_id,
                ),
            )

    def status(self) -> list[dict]:
        with self.connect() as db:
            return [
                dict(row) for row in db.execute("SELECT * FROM transmissions ORDER BY created_at")
            ]
