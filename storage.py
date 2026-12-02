"""Luu lich dang bai trong SQLite (file posts.db)."""
from __future__ import annotations

import json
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
    posted_at    TEXT,
    page_id      TEXT,
    page_name    TEXT,
    images       TEXT,            -- JSON: danh sach link anh theo thu tu
    video_url    TEXT,
    media_type   TEXT             -- text | image | video
);
CREATE INDEX IF NOT EXISTS idx_posts_due ON posts(status, scheduled_at);
CREATE TABLE IF NOT EXISTS fanpages (
    page_id    TEXT PRIMARY KEY,
    fb_name    TEXT NOT NULL,               -- ten tren Facebook (cap nhat khi dong bo)
    alias      TEXT,                        -- ten tu dat trong app (uu tien hien thi)
    enabled    INTEGER NOT NULL DEFAULT 1,  -- 1 = hien khi tao bai
    source     TEXT NOT NULL,               -- env | make | manual
    missing    INTEGER NOT NULL DEFAULT 0,  -- 1 = lan dong bo gan nhat Make khong con quyen
    synced_at  TEXT,
    created_at TEXT NOT NULL
);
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
    page_id: str | None = None
    page_name: str | None = None
    images: tuple[str, ...] = ()  # theo thu tu dang; anh dau = image_url
    video_url: str | None = None
    created_at: datetime | None = None
    posted_at: datetime | None = None

    @property
    def media_type(self) -> str:
        if self.video_url:
            return "video"
        return "image" if self.images else "text"


@dataclass(frozen=True)
class Page:
    page_id: str
    name: str        # ten hien thi = alias hoac ten Facebook
    fb_name: str
    alias: str | None
    enabled: bool
    source: str
    missing: bool
    synced_at: datetime | None


def _row_to_page(row: sqlite3.Row) -> Page:
    return Page(
        page_id=row["page_id"],
        name=row["alias"] or row["fb_name"],
        fb_name=row["fb_name"],
        alias=row["alias"],
        enabled=bool(row["enabled"]),
        source=row["source"],
        missing=bool(row["missing"]),
        synced_at=_parse_dt(row["synced_at"]),
    )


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
        page_id=row["page_id"],
        page_name=row["page_name"],
        images=_load_images(row["images"], row["image_url"]),
        video_url=row["video_url"],
        created_at=_parse_dt(row["created_at"]),
        posted_at=_parse_dt(row["posted_at"]),
    )


def _parse_dt(raw: str | None) -> datetime | None:
    return datetime.fromisoformat(raw) if raw else None


def _media_type(images: list[str], video_url: str | None) -> str:
    return "video" if video_url else ("image" if images else "text")


def _load_images(raw: str | None, image_url: str | None) -> tuple[str, ...]:
    if raw:
        return tuple(json.loads(raw))
    return (image_url,) if image_url else ()  # bai cu chi co 1 anh


class Storage:
    def __init__(self, path: str) -> None:
        self._path = path
        with closing(self._connect()) as conn, conn:
            conn.executescript(_SCHEMA)
            # Nang cap DB cu (truoc khi co nhieu fanpage).
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(posts)")}
            for col in ("page_id", "page_name", "images", "video_url", "media_type"):
                if col not in cols:
                    conn.execute(f"ALTER TABLE posts ADD COLUMN {col} TEXT")
            # Bai dang do khi bot bi tat giua chung -> cho dang lai.
            conn.execute("UPDATE posts SET status=? WHERE status=?", (PENDING, POSTING))

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def add(
        self,
        chat_id: int,
        message: str,
        image_url: str | None,
        scheduled_at: datetime,
        page_id: str | None = None,
        page_name: str | None = None,
        images: list[str] | tuple[str, ...] | None = None,
        video_url: str | None = None,
    ) -> int:
        """`images` (nhieu anh, theo thu tu) uu tien hon `image_url` (1 anh)."""
        now = _utc_iso(datetime.now(timezone.utc))
        urls = list(images) if images else ([image_url] if image_url else [])
        if urls and video_url:
            raise ValueError("Khong gop anh va video trong cung 1 bai")
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO posts (chat_id, message, image_url, scheduled_at, created_at, "
                "page_id, page_name, images, video_url, media_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (chat_id, message, urls[0] if urls else None, _utc_iso(scheduled_at), now,
                 page_id, page_name, json.dumps(urls) if urls else None, video_url or None,
                 _media_type(urls, video_url)),
            )
            return int(cur.lastrowid)

    def update_pending(
        self,
        post_id: int,
        message: str,
        images: list[str] | tuple[str, ...],
        video_url: str | None,
        scheduled_at: datetime,
        page_id: str,
        page_name: str,
    ) -> bool:
        """Sua bai dang cho. Tra False neu bai khong con 'pending' (vd. dang duoc dang)."""
        urls = list(images)
        if urls and video_url:
            raise ValueError("Khong gop anh va video trong cung 1 bai")
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE posts SET message=?, image_url=?, images=?, video_url=?, media_type=?, "
                "scheduled_at=?, page_id=?, page_name=? WHERE id=? AND status=?",
                (message, urls[0] if urls else None, json.dumps(urls) if urls else None,
                 video_url or None, _media_type(urls, video_url), _utc_iso(scheduled_at),
                 page_id, page_name, post_id, PENDING),
            )
            return cur.rowcount > 0

    def retry(self, post_id: int, scheduled_at: datetime) -> bool:
        """Dua bai 'failed' ve hang cho."""
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE posts SET status=?, error=NULL, scheduled_at=? WHERE id=? AND status=?",
                (PENDING, _utc_iso(scheduled_at), post_id, FAILED),
            )
            return cur.rowcount > 0

    def cancel_any(self, post_id: int) -> bool:
        """Huy bai dang cho, khong phan biet ai tao (dung cho web)."""
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE posts SET status=? WHERE id=? AND status=?", (CANCELLED, post_id, PENDING)
            )
            return cur.rowcount > 0

    def list_posts(
        self,
        statuses: list[str] | tuple[str, ...],
        page_id: str | None = None,
        newest_first: bool = False,
        limit: int = 200,
    ) -> list[Post]:
        sql = f"SELECT * FROM posts WHERE status IN ({','.join('?' * len(statuses))})"
        args: list = list(statuses)
        if page_id:
            sql += " AND page_id=?"
            args.append(page_id)
        sql += f" ORDER BY scheduled_at {'DESC' if newest_first else 'ASC'}, id LIMIT ?"
        args.append(limit)
        with closing(self._connect()) as conn:
            rows = conn.execute(sql, args).fetchall()
        return [_row_to_post(r) for r in rows]

    def list_between(self, start: datetime, end: datetime, page_id: str | None = None) -> list[Post]:
        """Bai co gio dang trong [start, end), tru bai da huy (cho che do xem lich)."""
        sql = "SELECT * FROM posts WHERE scheduled_at>=? AND scheduled_at<? AND status!=?"
        args: list = [_utc_iso(start), _utc_iso(end), CANCELLED]
        if page_id:
            sql += " AND page_id=?"
            args.append(page_id)
        with closing(self._connect()) as conn:
            rows = conn.execute(sql + " ORDER BY scheduled_at", args).fetchall()
        return [_row_to_post(r) for r in rows]

    def claim_due(self, now: datetime) -> list[Post]:
        """Lay cac bai den gio va danh dau 'posting' de khong dang trung."""
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM posts WHERE status=? AND scheduled_at<=? ORDER BY scheduled_at",
                (PENDING, _utc_iso(now)),
            ).fetchall()
            ids = [r["id"] for r in rows]
            if ids:
                conn.executemany("UPDATE posts SET status=? WHERE id=? AND status=?",
                                 [(POSTING, i, PENDING) for i in ids])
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

    # ---------- Fanpage ----------

    def seed_fanpages(self, pages) -> None:
        """Nap fanpage tu bien FANPAGES (chi them page chua co, khong ghi de thay doi tren web)."""
        now = _utc_iso(datetime.now(timezone.utc))
        with closing(self._connect()) as conn, conn:
            conn.executemany(
                "INSERT OR IGNORE INTO fanpages (page_id, fb_name, enabled, source, created_at) "
                "VALUES (?, ?, 1, 'env', ?)",
                [(p.page_id, p.name, now) for p in pages],
            )

    def list_fanpages(self, enabled_only: bool = False) -> list[Page]:
        sql = "SELECT * FROM fanpages"
        if enabled_only:
            sql += " WHERE enabled=1"
        with closing(self._connect()) as conn:
            rows = conn.execute(sql + " ORDER BY enabled DESC, created_at, rowid").fetchall()
        return [_row_to_page(r) for r in rows]

    def get_fanpage(self, page_id: str) -> Page | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM fanpages WHERE page_id=?", (page_id,)).fetchone()
        return _row_to_page(row) if row else None

    def add_fanpage(self, page_id: str, name: str, source: str = "manual", enabled: bool = True) -> bool:
        now = _utc_iso(datetime.now(timezone.utc))
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO fanpages (page_id, fb_name, enabled, source, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (page_id, name, int(enabled), source, now),
            )
            return cur.rowcount > 0

    def update_fanpage(self, page_id: str, alias: str | None = None, enabled: bool | None = None) -> bool:
        sets, args = [], []
        if alias is not None:
            sets.append("alias=?")
            args.append(alias.strip() or None)
        if enabled is not None:
            sets.append("enabled=?")
            args.append(int(enabled))
        if not sets:
            return self.get_fanpage(page_id) is not None
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(f"UPDATE fanpages SET {', '.join(sets)} WHERE page_id=?", (*args, page_id))
            return cur.rowcount > 0

    def sync_fanpages(self, pages: list[tuple[str, str]]) -> dict:
        """Cap nhat theo danh sach page ma Make dang co quyen.

        - Page moi: them, mac dinh AN (enabled=0) de khong lan page khong dung.
        - Page da co: cap nhat ten Facebook, bo dau 'missing'.
        - Page khong con trong danh sach: danh dau 'missing' (khong xoa, khong tu tat).
        """
        now = _utc_iso(datetime.now(timezone.utc))
        seen = dict(pages)
        added: list[str] = []
        with closing(self._connect()) as conn, conn:
            existing = {r["page_id"] for r in conn.execute("SELECT page_id FROM fanpages")}
            for pid, name in seen.items():
                if pid in existing:
                    conn.execute("UPDATE fanpages SET fb_name=?, missing=0, synced_at=? WHERE page_id=?",
                                 (name, now, pid))
                else:
                    conn.execute(
                        "INSERT INTO fanpages (page_id, fb_name, enabled, source, synced_at, created_at) "
                        "VALUES (?, ?, 0, 'make', ?, ?)", (pid, name, now, now))
                    added.append(pid)
            gone = sorted(existing - seen.keys())
            conn.executemany("UPDATE fanpages SET missing=1, synced_at=? WHERE page_id=?",
                             [(now, pid) for pid in gone])
        return {"total": len(seen), "added": added, "missing": gone}
