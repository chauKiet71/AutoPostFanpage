"""Luu lich dang bai trong SQLite (file posts.db)."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone

PENDING, POSTING, POSTED, FAILED, CANCELLED = "pending", "posting", "posted", "failed", "cancelled"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id      INTEGER NOT NULL,
    message      TEXT    NOT NULL DEFAULT '',
    image_url    TEXT,
    scheduled_at TEXT    NOT NULL,          -- ISO 8601, UTC
    status       TEXT    NOT NULL DEFAULT 'pending',
    error        TEXT,
    created_at   TEXT    NOT NULL,
    posted_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_posts_due ON posts(status, scheduled_at);
"""


@dataclass(frozen=True)
class Post:
    id: int
    chat_id: int
    message: str
    image_url: str | None
    scheduled_at: datetime  # UTC
    status: str
    error: str | None


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("datetime phai co mui gio")
    return value.astimezone(timezone.utc).isoformat()


def _row_to_post(row: sqlite3.Row) -> Post:
    return Post(
        id=row["id"],
        chat_id=row["chat_id"],
        message=row["message"],
        image_url=row["image_url"],
        scheduled_at=datetime.fromisoformat(row["scheduled_at"]),
        status=row["status"],
        error=row["error"],
    )


class Storage:
    def __init__(self, path: str) -> None:
        self._path = path
        with closing(self._connect()) as conn, conn:
            conn.executescript(_SCHEMA)
            # Bai dang do khi bot bi tat giua chung -> cho dang lai.
            conn.execute("UPDATE posts SET status=? WHERE status=?", (PENDING, POSTING))

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, chat_id: int, message: str, image_url: str | None, scheduled_at: datetime) -> int:
        now = _utc_iso(datetime.now(timezone.utc))
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO posts (chat_id, message, image_url, scheduled_at, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (chat_id, message, image_url, _utc_iso(scheduled_at), now),
            )
            return int(cur.lastrowid)

    def claim_due(self, now: datetime) -> list[Post]:
        """Lay cac bai den gio va danh dau 'posting' de khong dang trung."""
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM posts WHERE status=? AND scheduled_at<=? ORDER BY scheduled_at",
                (PENDING, _utc_iso(now)),
            ).fetchall()
            ids = [r["id"] for r in rows]
            if ids:
                conn.executemany("UPDATE posts SET status=? WHERE id=?", [(POSTING, i) for i in ids])
        return [_row_to_post(r) for r in rows]

    def mark_posted(self, post_id: int) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE posts SET status=?, posted_at=?, error=NULL WHERE id=?",
                (POSTED, _utc_iso(datetime.now(timezone.utc)), post_id),
            )

    def mark_failed(self, post_id: int, error: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE posts SET status=?, error=? WHERE id=?", (FAILED, error[:500], post_id))

    def cancel(self, post_id: int, chat_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE posts SET status=? WHERE id=? AND chat_id=? AND status=?",
                (CANCELLED, post_id, chat_id, PENDING),
            )
            return cur.rowcount > 0

    def list_pending(self, chat_id: int) -> list[Post]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM posts WHERE chat_id=? AND status=? ORDER BY scheduled_at",
                (chat_id, PENDING),
            ).fetchall()
        return [_row_to_post(r) for r in rows]

    def get(self, post_id: int) -> Post | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
        return _row_to_post(row) if row else None
