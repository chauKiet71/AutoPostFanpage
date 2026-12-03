"""Chuyen du lieu tu SQLite (posts.db) sang Postgres (Neon).

Chay (trong container Coolify hoac tren may co file posts.db):
    DATABASE_URL=postgresql://... python migrate_to_postgres.py /data/posts.db

- Tao bang tren Postgres neu chua co.
- Copy posts (giu nguyen id), fanpages, make_accounts. Ban ghi da co (trung khoa) duoc bo qua,
  nen chay lai nhieu lan khong bi nhan doi.
- Khong xoa hay sua file SQLite.
"""
from __future__ import annotations

import os
import sqlite3
import sys

from storage import Storage, is_postgres_url

POST_COLS = ("id", "chat_id", "message", "image_url", "scheduled_at", "status", "error", "created_at",
             "posted_at", "page_id", "page_name", "images", "video_url", "media_type")
PAGE_COLS = ("page_id", "fb_name", "alias", "enabled", "source", "missing", "synced_at", "created_at",
             "make_account_id")
ACCOUNT_COLS = ("id", "name", "webhook_url", "api_key", "created_at")


def _rows(src: sqlite3.Connection, table: str, cols: tuple[str, ...]) -> list[tuple]:
    have = {r[1] for r in src.execute(f"PRAGMA table_info({table})")}
    if not have:
        return []
    select = ", ".join(c if c in have else "NULL" for c in cols)
    return [tuple(r) for r in src.execute(f"SELECT {select} FROM {table}")]


def migrate(sqlite_path: str, database_url: str) -> dict:
    if not os.path.exists(sqlite_path):
        raise SystemExit(f"Khong thay file SQLite: {sqlite_path}")
    if not is_postgres_url(database_url):
        raise SystemExit("DATABASE_URL phai la chuoi ket noi postgresql://")

    src = sqlite3.connect(sqlite_path)
    data = {
        "make_accounts": _rows(src, "make_accounts", ACCOUNT_COLS),
        "fanpages": _rows(src, "fanpages", PAGE_COLS),
        "posts": _rows(src, "posts", POST_COLS),
    }
    src.close()

    dst = Storage(database_url)  # tao bang neu chua co
    counts = {}
    try:
        with dst._tx() as c:  # 1 giao dich: loi giua chung thi khong ghi gi
            for table, cols, key in (("make_accounts", ACCOUNT_COLS, "id"),
                                     ("fanpages", PAGE_COLS, "page_id"),
                                     ("posts", POST_COLS, "id")):
                before = c.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                placeholders = ", ".join("?" * len(cols))
                c.executemany(
                    f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) "
                    f"ON CONFLICT ({key}) DO NOTHING",
                    data[table],
                )
                after = c.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                counts[table] = {"sqlite": len(data[table]), "inserted": after - before}
            # Dat lai bo dem id de ban ghi moi khong trung id da copy.
            for table in ("posts", "make_accounts"):
                c.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                          f"COALESCE((SELECT MAX(id) FROM {table}), 0) + 1, false)")
    finally:
        dst.close()
    return counts


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else os.getenv("DB_PATH", "posts.db")
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("Thieu DATABASE_URL.")
    for table, n in migrate(path, url).items():
        print(f"{table}: {n['sqlite']} ban ghi trong SQLite, them moi {n['inserted']} vao Postgres")
