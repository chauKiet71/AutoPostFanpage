"""Nhieu tai khoan Make: moi tai khoan 1 webhook, phu trach 1 nhom fanpage.

Test storage chay tren SQLite; dat TEST_DATABASE_URL (Postgres/Neon) de chay them tren Postgres
(moi lan chay tao 1 schema tam rieng roi xoa, khong dung toi du lieu that).
"""
import asyncio
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone

import httpx
import pytest

import app as webapp
import publisher
from storage import FAILED, POSTED, Storage
from test_web import login, make_cfg

T0 = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)
HOOK_A = "https://hook.us2.make.com/aaaaaaaaaaaaaaaaaaaa1111"
HOOK_B = "https://hook.eu1.make.com/bbbbbbbbbbbbbbbbbbbb2222"


class _P:
    def __init__(self, page_id, name):
        self.page_id, self.name = page_id, name


def _test_db_url() -> str:
    """TEST_DATABASE_URL tu bien moi truong hoac file .env (chi doc dung khoa nay)."""
    url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not url:
        from pathlib import Path

        from dotenv import dotenv_values

        env = Path(__file__).resolve().parent.parent / ".env"
        url = (dotenv_values(env).get("TEST_DATABASE_URL") or "").strip() if env.exists() else ""
    return url


def _pg_url_with_schema(base: str, schema: str) -> str:
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}options=-csearch_path%3D{schema}"


@pytest.fixture(params=["sqlite", "postgres"])
def db(request, tmp_path):
    if request.param == "sqlite":
        yield Storage(str(tmp_path / "p.db"))
        return
    base = _test_db_url()
    if not base:
        pytest.skip("Dat TEST_DATABASE_URL de chay test tren Postgres")
    import psycopg

    schema = f"test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
    store = Storage(_pg_url_with_schema(base, schema))
    try:
        yield store
    finally:
        store.close()
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")


# ---------- Storage ----------

def test_accounts_crud_and_page_assignment(db):
    db.seed_fanpages([_P("111", "Kiet LEs"), _P("222", "HimiChinese")])
    a = db.add_account("Make Kiet", HOOK_A, "key-a")
    b = db.add_account("Make Himi", HOOK_B)
    assert [x.name for x in db.list_accounts()] == ["Make Kiet", "Make Himi"]

    assert db.update_fanpage("111", make_account_id=a)
    assert db.update_fanpage("222", make_account_id=b)
    assert db.get_fanpage("111").make_account_name == "Make Kiet"
    assert db.account_for_page("222").webhook_url == HOOK_B
    assert {x.id: x.page_count for x in db.list_accounts()} == {a: 1, b: 1}

    # Doi alias khong lam mat tai khoan da gan
    assert db.update_fanpage("111", alias="Kiet")
    assert db.get_fanpage("111").make_account_id == a

    # Bo gan -> quay ve webhook mac dinh
    assert db.update_fanpage("111", make_account_id=None)
    assert db.account_for_page("111") is None

    assert db.update_account(b, name="Himi 2", api_key="k2")
    acc = db.get_account(b)
    assert (acc.name, acc.webhook_url, acc.api_key) == ("Himi 2", HOOK_B, "k2")
    assert db.update_account(b, api_key=None) and db.get_account(b).api_key is None

    assert db.delete_account(b)
    assert db.get_fanpage("222").make_account_id is None
    assert not db.delete_account(b)


def test_add_fanpage_with_account_and_conflict(db):
    a = db.add_account("A", HOOK_A)
    assert db.add_fanpage("333", "Trang 3", make_account_id=a)
    assert not db.add_fanpage("333", "Trùng")  # ON CONFLICT DO NOTHING
    assert db.get_fanpage("333").make_account_id == a


def test_posts_roundtrip_and_claim_once(db):
    pid = db.add(0, "Xin chào 🚀", None, T0, page_id="111", page_name="Kiet LEs", images=["u1", "u2"])
    assert isinstance(pid, int)
    assert db.get(pid).images == ("u1", "u2")
    assert [p.id for p in db.claim_due(T0)] == [pid]
    assert db.claim_due(T0) == []  # khong lay trung
    db.mark_posted(pid)
    assert db.get(pid).status == POSTED


def test_old_sqlite_fanpages_table_is_upgraded(tmp_path):
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.executescript("""CREATE TABLE fanpages (page_id TEXT PRIMARY KEY, fb_name TEXT NOT NULL,
        alias TEXT, enabled INTEGER NOT NULL DEFAULT 1, source TEXT NOT NULL,
        missing INTEGER NOT NULL DEFAULT 0, synced_at TEXT, created_at TEXT NOT NULL);
        INSERT INTO fanpages (page_id, fb_name, source, created_at) VALUES ('111','Kiet','env','x');""")
    conn.commit()
    conn.close()
    db = Storage(path)
    a = db.add_account("A", HOOK_A)
    assert db.update_fanpage("111", make_account_id=a)
    assert db.get_fanpage("111").make_account_name == "A"


# ---------- Gui bai theo webhook cua tung fanpage ----------

@pytest.fixture
def requests_seen(monkeypatch):
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers.get("x-make-apikey"),
                     json.loads(request.content.decode("utf-8"))["page_id"]))
        return httpx.Response(200, text="Accepted")

    real = httpx.AsyncClient
    monkeypatch.setattr(publisher.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return seen


def test_publish_due_routes_each_page_to_its_account(tmp_path, requests_seen):
    cfg = make_cfg(tmp_path)  # MAKE_WEBHOOK_URL mac dinh = https://hook.make.test/x
    db = Storage(cfg.db_path)
    db.seed_fanpages(cfg.fanpages)
    a = db.add_account("Make Kiet", HOOK_A, "key-a")
    db.update_fanpage("111", make_account_id=a)
    db.add(0, "cho Kiet", None, T0, page_id="111", page_name="Kiet LEs")
    db.add(0, "cho Himi", None, T0, page_id="222", page_name="HimiChinese")  # chua gan

    assert asyncio.run(webapp.publish_due(db, cfg, T0)) == 2
    assert requests_seen == [(HOOK_A, "key-a", "111"), ("https://hook.make.test/x", None, "222")]


def test_publish_due_without_any_webhook_fails_and_sends_nothing(tmp_path, requests_seen):
    cfg = make_cfg(tmp_path, make_webhook_url=None)
    db = Storage(cfg.db_path)
    db.seed_fanpages(cfg.fanpages)
    pid = db.add(0, "không có webhook", None, T0, page_id="222", page_name="HimiChinese")

    assert asyncio.run(webapp.publish_due(db, cfg, T0)) == 0
    assert requests_seen == []
    post = db.get(pid)
    assert post.status == FAILED and "chưa gán tài khoản Make" in post.error


# ---------- API + giao dien ----------

@pytest.fixture
def authed(tmp_path):
    from fastapi.testclient import TestClient

    cfg = make_cfg(tmp_path)
    with TestClient(webapp.create_app(cfg, run_scheduler=False)) as c:
        login(c)
        yield c


def test_api_accounts_and_assignment(authed):
    r = authed.post("/api/make-accounts", json={"name": "Make Kiet", "webhook_url": HOOK_A, "api_key": "k"})
    assert r.status_code == 201
    acc = r.json()
    assert acc["webhook"].endswith("…1111") and "aaaaaaaa" not in acc["webhook"]  # khong lo full URL
    assert acc["has_api_key"] is True

    assert authed.post("/api/make-accounts", json={"name": "x", "webhook_url": "http://hook"}).status_code == 422
    assert authed.post("/api/make-accounts", json={"name": " ", "webhook_url": HOOK_B}).status_code == 422

    r = authed.patch("/api/fanpages/111", json={"make_account_id": acc["id"]})
    assert r.status_code == 200 and r.json()["make_account_name"] == "Make Kiet"
    # PATCH khong gui make_account_id -> giu nguyen
    assert authed.patch("/api/fanpages/111", json={"alias": "Kiet"}).json()["make_account_id"] == acc["id"]
    # Tai khoan khong ton tai
    assert authed.patch("/api/fanpages/111", json={"make_account_id": 999}).status_code == 422
    # Bo gan
    assert authed.patch("/api/fanpages/111", json={"make_account_id": None}).json()["make_account_id"] is None

    r = authed.patch(f"/api/make-accounts/{acc['id']}", json={"webhook_url": HOOK_B, "api_key": ""})
    assert r.status_code == 200 and r.json()["has_api_key"] is False and r.json()["webhook"].endswith("…2222")
    assert authed.delete(f"/api/make-accounts/{acc['id']}").status_code == 200
    assert authed.delete(f"/api/make-accounts/{acc['id']}").status_code == 404


def test_fanpages_page_never_renders_full_webhook(authed):
    authed.post("/api/make-accounts", json={"name": "Make Kiet", "webhook_url": HOOK_A, "api_key": "bi-mat"})
    html = authed.get("/fanpages").text
    assert "Make Kiet" in html and "…1111" in html
    assert HOOK_A not in html and "bi-mat" not in html


def test_add_fanpage_with_account_via_api(authed):
    acc = authed.post("/api/make-accounts", json={"name": "A", "webhook_url": HOOK_A}).json()
    r = authed.post("/api/fanpages", json={"page_id": "333", "name": "Trang 3", "make_account_id": acc["id"]})
    assert r.status_code == 200 and r.json()["make_account_name"] == "A"
    r = authed.post("/api/fanpages", json={"page_id": "444", "name": "Trang 4", "make_account_id": 999})
    assert r.status_code == 422


def test_accounts_api_requires_login(tmp_path):
    from fastapi.testclient import TestClient

    with TestClient(webapp.create_app(make_cfg(tmp_path), run_scheduler=False)) as c:
        assert c.get("/api/make-accounts").status_code == 401


# ---------- Chuyen du lieu SQLite -> Postgres ----------

def test_migrate_sqlite_to_postgres(tmp_path):
    base = _test_db_url()
    if not base:
        pytest.skip("Dat TEST_DATABASE_URL de chay test tren Postgres")
    import psycopg

    import migrate_to_postgres

    src = Storage(str(tmp_path / "src.db"))
    src.seed_fanpages([_P("111", "Kiet LEs")])
    acc = src.add_account("Make Kiet", HOOK_A, "k")
    src.update_fanpage("111", make_account_id=acc)
    p1 = src.add(0, "bài 1 🚀", None, T0, page_id="111", page_name="Kiet LEs", images=["u1", "u2"])
    p2 = src.add(0, "bài 2", None, T0, page_id="111", page_name="Kiet LEs")

    schema = f"test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
    url = _pg_url_with_schema(base, schema)
    try:
        first = migrate_to_postgres.migrate(str(tmp_path / "src.db"), url)
        assert {k: v["inserted"] for k, v in first.items()} == {"make_accounts": 1, "fanpages": 1, "posts": 2}
        again = migrate_to_postgres.migrate(str(tmp_path / "src.db"), url)  # chay lai: khong nhan doi
        assert all(v["inserted"] == 0 for v in again.values())

        dst = Storage(url)
        try:
            assert dst.get(p1).images == ("u1", "u2") and dst.get(p1).message == "bài 1 🚀"
            assert dst.account_for_page("111").webhook_url == HOOK_A
            assert dst.add(0, "bài mới", None, T0, page_id="111") > p2  # bo dem id da dat lai
            assert dst.add_account("Moi", HOOK_B) > acc
        finally:
            dst.close()
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
