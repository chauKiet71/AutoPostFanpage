"""Luu lich dang bai, fanpage va tai khoan Make.

Hai backend, cung 1 bo cau SQL:
- PostgreSQL (vd. Neon) khi `target` la URL `postgres://` / `postgresql://` (bien DATABASE_URL).
- SQLite khi `target` la duong dan file (DB_PATH) — dung cho test va chay local.

Thoi gian luu dang chuoi ISO 8601 UTC (so sanh theo thu tu chuoi, giong nhau o ca 2 backend).
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterator

PENDING, POSTING, POSTED, FAILED, CANCELLED = "pending", "posting", "posted", "failed", "cancelled"

_UNSET = object()

# ---------- Schema ----------

_SQLITE_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS posts (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id      INTEGER NOT NULL,
        message      TEXT    NOT NULL DEFAULT '',
        image_url    TEXT,
        scheduled_at TEXT    NOT NULL,
        status       TEXT    NOT NULL DEFAULT 'pending',
        error        TEXT,
        created_at   TEXT    NOT NULL,
        posted_at    TEXT,
        page_id      TEXT,
        page_name    TEXT,
        images       TEXT,
        video_url    TEXT,
        media_type   TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_posts_due ON posts(status, scheduled_at)",
    """CREATE TABLE IF NOT EXISTS make_accounts (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        webhook_url TEXT NOT NULL,
        api_key     TEXT,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS fanpages (
        page_id         TEXT PRIMARY KEY,
        fb_name         TEXT NOT NULL,
        alias           TEXT,
        enabled         INTEGER NOT NULL DEFAULT 1,
        source          TEXT NOT NULL,
        missing         INTEGER NOT NULL DEFAULT 0,
        synced_at       TEXT,
        created_at      TEXT NOT NULL,
        make_account_id INTEGER
    )""",
]

_PG_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS posts (
        id           BIGSERIAL PRIMARY KEY,
        chat_id      BIGINT  NOT NULL,
        message      TEXT    NOT NULL DEFAULT '',
        image_url    TEXT,
        scheduled_at TEXT    NOT NULL,
        status       TEXT    NOT NULL DEFAULT 'pending',
        error        TEXT,
        created_at   TEXT    NOT NULL,
        posted_at    TEXT,
        page_id      TEXT,
        page_name    TEXT,
        images       TEXT,
        video_url    TEXT,
        media_type   TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_posts_due ON posts(status, scheduled_at)",
    """CREATE TABLE IF NOT EXISTS make_accounts (
        id          SERIAL PRIMARY KEY,
        name        TEXT NOT NULL,
        webhook_url TEXT NOT NULL,
        api_key     TEXT,
        created_at  TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS fanpages (
        page_id         TEXT PRIMARY KEY,
        fb_name         TEXT NOT NULL,
        alias           TEXT,
        enabled         INTEGER NOT NULL DEFAULT 1,
        source          TEXT NOT NULL,
        missing         INTEGER NOT NULL DEFAULT 0,
        synced_at       TEXT,
        created_at      TEXT NOT NULL,
        make_account_id INTEGER REFERENCES make_accounts(id) ON DELETE SET NULL
    )""",
    "ALTER TABLE fanpages ADD COLUMN IF NOT EXISTS make_account_id INTEGER "
    "REFERENCES make_accounts(id) ON DELETE SET NULL",
]

# Cot them dan theo phien ban (DB SQLite cu).
_SQLITE_UPGRADES = {
    "posts": ("page_id", "page_name", "images", "video_url", "media_type"),
    "fanpages": ("make_account_id",),
}


# ---------- Model ----------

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
    make_account_id: int | None = None
    make_account_name: str | None = None


@dataclass(frozen=True)
class MakeAccount:
    id: int
    name: str
    webhook_url: str
    api_key: str | None
    created_at: datetime | None = None
    page_count: int = 0


_PAGE_SELECT = (
    "SELECT f.*, a.name AS account_name FROM fanpages f "
    "LEFT JOIN make_accounts a ON a.id = f.make_account_id"
)
_ACCOUNT_SELECT = (
    "SELECT a.*, (SELECT COUNT(*) FROM fanpages f WHERE f.make_account_id = a.id) AS page_count "
    "FROM make_accounts a"
)


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("datetime phai co mui gio")
    return value.astimezone(timezone.utc).isoformat()


def _now() -> str:
    return _utc_iso(datetime.now(timezone.utc))


def _parse_dt(raw: str | None) -> datetime | None:
    return datetime.fromisoformat(raw) if raw else None


def _media_type(images: list[str], video_url: str | None) -> str:
    return "video" if video_url else ("image" if images else "text")


def _load_images(raw: str | None, image_url: str | None) -> tuple[str, ...]:
    if raw:
        return tuple(json.loads(raw))
    return (image_url,) if image_url else ()  # bai cu chi co 1 anh


def _row_to_post(row) -> Post:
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


def _row_to_page(row) -> Page:
    return Page(
        page_id=row["page_id"],
        name=row["alias"] or row["fb_name"],
        fb_name=row["fb_name"],
        alias=row["alias"],
        enabled=bool(row["enabled"]),
        source=row["source"],
        missing=bool(row["missing"]),
        synced_at=_parse_dt(row["synced_at"]),
        make_account_id=row["make_account_id"],
        make_account_name=row["account_name"],
    )


def _row_to_account(row) -> MakeAccount:
    return MakeAccount(
        id=row["id"],
        name=row["name"],
        webhook_url=row["webhook_url"],
        api_key=row["api_key"],
        created_at=_parse_dt(row["created_at"]),
        page_count=int(row["page_count"]),
    )


def is_postgres_url(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


class _Conn:
    """Boc ket noi: SQL viet bang '?' cho ca 2 backend (Postgres doi sang '%s')."""

    def __init__(self, raw, pg: bool) -> None:
        self._raw, self._pg = raw, pg

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self._pg else sql

    def execute(self, sql: str, args: tuple | list = ()):
        return self._raw.execute(self._q(sql), tuple(args))

    def executemany(self, sql: str, seq) -> None:
        cur = self._raw.cursor()
        cur.executemany(self._q(sql), [tuple(a) for a in seq])


class Storage:
    def __init__(self, target: str) -> None:
        self._target = target
        self._pg = is_postgres_url(target)
        self._pool = None
        if self._pg:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            self._pool = ConnectionPool(
                target, min_size=1, max_size=5, open=True, kwargs={"row_factory": dict_row},
                check=ConnectionPool.check_connection,  # Neon dong ket noi nhan roi
            )
        self._init_schema()

    @property
    def backend(self) -> str:
        return "postgres" if self._pg else "sqlite"

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()

    @contextmanager
    def _tx(self) -> Iterator[_Conn]:
        """1 giao dich: commit khi xong, rollback khi loi."""
        if self._pg:
            with self._pool.connection() as raw:
                yield _Conn(raw, pg=True)
            return
        raw = sqlite3.connect(self._target)
        raw.row_factory = sqlite3.Row
        try:
            with raw:
                yield _Conn(raw, pg=False)
        finally:
            raw.close()

    def _init_schema(self) -> None:
        with self._tx() as c:
            for stmt in (_PG_SCHEMA if self._pg else _SQLITE_SCHEMA):
                c.execute(stmt)
            if not self._pg:
                for table, cols in _SQLITE_UPGRADES.items():
                    have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
                    for col in cols:
                        if col not in have:
                            kind = "INTEGER" if col == "make_account_id" else "TEXT"
                            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
            # Bai dang do khi app bi tat giua chung -> cho dang lai.
            c.execute("UPDATE posts SET status=? WHERE status=?", (PENDING, POSTING))

    # ---------- Bai dang ----------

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
        urls = list(images) if images else ([image_url] if image_url else [])
        if urls and video_url:
            raise ValueError("Khong gop anh va video trong cung 1 bai")
        with self._tx() as c:
            row = c.execute(
                "INSERT INTO posts (chat_id, message, image_url, scheduled_at, created_at, "
                "page_id, page_name, images, video_url, media_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                (chat_id, message, urls[0] if urls else None, _utc_iso(scheduled_at), _now(),
                 page_id, page_name, json.dumps(urls) if urls else None, video_url or None,
                 _media_type(urls, video_url)),
            ).fetchone()
            return int(row["id"])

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
        with self._tx() as c:
            cur = c.execute(
                "UPDATE posts SET message=?, image_url=?, images=?, video_url=?, media_type=?, "
                "scheduled_at=?, page_id=?, page_name=? WHERE id=? AND status=?",
                (message, urls[0] if urls else None, json.dumps(urls) if urls else None,
                 video_url or None, _media_type(urls, video_url), _utc_iso(scheduled_at),
                 page_id, page_name, post_id, PENDING),
            )
            return cur.rowcount > 0

    def retry(self, post_id: int, scheduled_at: datetime) -> bool:
        """Dua bai 'failed' ve hang cho."""
        with self._tx() as c:
            cur = c.execute(
                "UPDATE posts SET status=?, error=NULL, scheduled_at=? WHERE id=? AND status=?",
                (PENDING, _utc_iso(scheduled_at), post_id, FAILED),
            )
            return cur.rowcount > 0

    def cancel_any(self, post_id: int) -> bool:
        """Huy bai dang cho, khong phan biet ai tao (dung cho web)."""
        with self._tx() as c:
            cur = c.execute("UPDATE posts SET status=? WHERE id=? AND status=?",
                            (CANCELLED, post_id, PENDING))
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
        with self._tx() as c:
            rows = c.execute(sql, args).fetchall()
        return [_row_to_post(r) for r in rows]

    def list_between(self, start: datetime, end: datetime, page_id: str | None = None) -> list[Post]:
        """Bai co gio dang trong [start, end), tru bai da huy (cho che do xem lich)."""
        sql = "SELECT * FROM posts WHERE scheduled_at>=? AND scheduled_at<? AND status!=?"
        args: list = [_utc_iso(start), _utc_iso(end), CANCELLED]
        if page_id:
            sql += " AND page_id=?"
            args.append(page_id)
        with self._tx() as c:
            rows = c.execute(sql + " ORDER BY scheduled_at, id", args).fetchall()
        return [_row_to_post(r) for r in rows]

    def claim_due(self, now: datetime) -> list[Post]:
        """Lay cac bai den gio va danh dau 'posting' de khong dang trung.

        Chi tra ve bai THUC SU chuyen duoc tu pending -> posting, nen 2 tien trinh
        cung chay (vd. 2 container luc deploy) khong gui trung 1 bai.
        """
        claimed = []
        with self._tx() as c:
            rows = c.execute(
                "SELECT * FROM posts WHERE status=? AND scheduled_at<=? ORDER BY scheduled_at, id",
                (PENDING, _utc_iso(now)),
            ).fetchall()
            for r in rows:
                cur = c.execute("UPDATE posts SET status=? WHERE id=? AND status=?",
                                (POSTING, r["id"], PENDING))
                if cur.rowcount > 0:
                    claimed.append(r)
        return [_row_to_post(r) for r in claimed]

    def mark_posted(self, post_id: int) -> None:
        with self._tx() as c:
            c.execute("UPDATE posts SET status=?, posted_at=?, error=NULL WHERE id=?",
                      (POSTED, _now(), post_id))

    def mark_failed(self, post_id: int, error: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE posts SET status=?, error=? WHERE id=?", (FAILED, error[:500], post_id))

    def cancel(self, post_id: int, chat_id: int) -> bool:
        with self._tx() as c:
            cur = c.execute(
                "UPDATE posts SET status=? WHERE id=? AND chat_id=? AND status=?",
                (CANCELLED, post_id, chat_id, PENDING),
            )
            return cur.rowcount > 0

    def list_pending(self, chat_id: int) -> list[Post]:
        with self._tx() as c:
            rows = c.execute(
                "SELECT * FROM posts WHERE chat_id=? AND status=? ORDER BY scheduled_at, id",
                (chat_id, PENDING),
            ).fetchall()
        return [_row_to_post(r) for r in rows]

    def get(self, post_id: int) -> Post | None:
        with self._tx() as c:
            row = c.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
        return _row_to_post(row) if row else None

    # ---------- Fanpage ----------

    def seed_fanpages(self, pages) -> None:
        """Nap fanpage tu bien FANPAGES (chi them page chua co, khong ghi de thay doi tren web)."""
        now = _now()
        with self._tx() as c:
            c.executemany(
                "INSERT INTO fanpages (page_id, fb_name, enabled, source, created_at) "
                "VALUES (?, ?, 1, 'env', ?) ON CONFLICT (page_id) DO NOTHING",
                [(p.page_id, p.name, now) for p in pages],
            )

    def list_fanpages(self, enabled_only: bool = False) -> list[Page]:
        sql = _PAGE_SELECT + (" WHERE f.enabled=1" if enabled_only else "")
        with self._tx() as c:
            rows = c.execute(sql + " ORDER BY f.enabled DESC, f.created_at, f.page_id").fetchall()
        return [_row_to_page(r) for r in rows]

    def get_fanpage(self, page_id: str) -> Page | None:
        with self._tx() as c:
            row = c.execute(_PAGE_SELECT + " WHERE f.page_id=?", (page_id,)).fetchone()
        return _row_to_page(row) if row else None

    def add_fanpage(
        self, page_id: str, name: str, source: str = "manual", enabled: bool = True,
        make_account_id: int | None = None,
    ) -> bool:
        with self._tx() as c:
            cur = c.execute(
                "INSERT INTO fanpages (page_id, fb_name, enabled, source, created_at, make_account_id) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (page_id) DO NOTHING",
                (page_id, name, int(enabled), source, _now(), make_account_id),
            )
            return cur.rowcount > 0

    def update_fanpage(
        self, page_id: str, alias: str | None = None, enabled: bool | None = None,
        make_account_id=_UNSET,
    ) -> bool:
        """`make_account_id`: so = gan tai khoan, None = bo gan (dung webhook mac dinh)."""
        sets, args = [], []
        if alias is not None:
            sets.append("alias=?")
            args.append(alias.strip() or None)
        if enabled is not None:
            sets.append("enabled=?")
            args.append(int(enabled))
        if make_account_id is not _UNSET:
            sets.append("make_account_id=?")
            args.append(make_account_id)
        if not sets:
            return self.get_fanpage(page_id) is not None
        with self._tx() as c:
            cur = c.execute(f"UPDATE fanpages SET {', '.join(sets)} WHERE page_id=?", (*args, page_id))
            return cur.rowcount > 0

    def sync_fanpages(self, pages: list[tuple[str, str]]) -> dict:
        """Cap nhat theo danh sach page ma Make dang co quyen.

        - Page moi: them, mac dinh AN (enabled=0) de khong lan page khong dung.
        - Page da co: cap nhat ten Facebook, bo dau 'missing'.
        - Page khong con trong danh sach: danh dau 'missing' (khong xoa, khong tu tat).
        """
        now = _now()
        seen = dict(pages)
        added: list[str] = []
        with self._tx() as c:
            existing = {r["page_id"] for r in c.execute("SELECT page_id FROM fanpages").fetchall()}
            for pid, name in seen.items():
                if pid in existing:
                    c.execute("UPDATE fanpages SET fb_name=?, missing=0, synced_at=? WHERE page_id=?",
                              (name, now, pid))
                else:
                    c.execute(
                        "INSERT INTO fanpages (page_id, fb_name, enabled, source, synced_at, created_at) "
                        "VALUES (?, ?, 0, 'make', ?, ?)", (pid, name, now, now))
                    added.append(pid)
            gone = sorted(existing - seen.keys())
            c.executemany("UPDATE fanpages SET missing=1, synced_at=? WHERE page_id=?",
                          [(now, pid) for pid in gone])
        return {"total": len(seen), "added": added, "missing": gone}

    # ---------- Tai khoan Make (moi tai khoan 1 webhook, phu trach 1 nhom fanpage) ----------

    def list_accounts(self) -> list[MakeAccount]:
        with self._tx() as c:
            rows = c.execute(_ACCOUNT_SELECT + " ORDER BY a.id").fetchall()
        return [_row_to_account(r) for r in rows]

    def get_account(self, account_id: int) -> MakeAccount | None:
        with self._tx() as c:
            row = c.execute(_ACCOUNT_SELECT + " WHERE a.id=?", (account_id,)).fetchone()
        return _row_to_account(row) if row else None

    def add_account(self, name: str, webhook_url: str, api_key: str | None = None) -> int:
        with self._tx() as c:
            row = c.execute(
                "INSERT INTO make_accounts (name, webhook_url, api_key, created_at) "
                "VALUES (?, ?, ?, ?) RETURNING id",
                (name, webhook_url, api_key or None, _now()),
            ).fetchone()
            return int(row["id"])

    def update_account(
        self, account_id: int, name: str | None = None, webhook_url: str | None = None,
        api_key=_UNSET,
    ) -> bool:
        """`api_key`: chuoi = dat moi, None/"" = xoa, bo qua = giu nguyen."""
        sets, args = [], []
        if name is not None:
            sets.append("name=?")
            args.append(name)
        if webhook_url is not None:
            sets.append("webhook_url=?")
            args.append(webhook_url)
        if api_key is not _UNSET:
            sets.append("api_key=?")
            args.append(api_key or None)
        if not sets:
            return self.get_account(account_id) is not None
        with self._tx() as c:
            cur = c.execute(f"UPDATE make_accounts SET {', '.join(sets)} WHERE id=?", (*args, account_id))
            return cur.rowcount > 0

    def delete_account(self, account_id: int) -> bool:
        """Xoa tai khoan; cac fanpage cua no quay ve webhook mac dinh."""
        with self._tx() as c:
            c.execute("UPDATE fanpages SET make_account_id=NULL WHERE make_account_id=?", (account_id,))
            cur = c.execute("DELETE FROM make_accounts WHERE id=?", (account_id,))
            return cur.rowcount > 0

    def account_for_page(self, page_id: str) -> MakeAccount | None:
        """Tai khoan Make phu trach fanpage (None = dung webhook mac dinh MAKE_WEBHOOK_URL)."""
        with self._tx() as c:
            row = c.execute(
                _ACCOUNT_SELECT + " JOIN fanpages p ON p.make_account_id = a.id WHERE p.page_id=?",
                (page_id,),
            ).fetchone()
        return _row_to_account(row) if row else None
