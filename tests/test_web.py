import asyncio
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import bcrypt
import httpx
import pytest
from fastapi.testclient import TestClient

import app as webapp
import publisher
from config import Fanpage, WebConfig
from storage import CANCELLED, FAILED, PENDING, POSTED, POSTING, Storage

VN = ZoneInfo("Asia/Ho_Chi_Minh")
IMG = "https://res.cloudinary.com/demo/image/upload/v1/fanpage/a.jpg"
IMG2 = "https://res.cloudinary.com/demo/image/upload/v1/fanpage/b.jpg"
VID = "https://res.cloudinary.com/demo/video/upload/v1/fanpage/v.mp4"
PW = "mat-khau-test-123"
_HASH = bcrypt.hashpw(PW.encode(), bcrypt.gensalt(rounds=4)).decode()


def make_cfg(tmp_path, **over) -> WebConfig:
    base = dict(
        admin_username="admin",
        admin_password_hash=_HASH,
        session_secret="s" * 40,
        cookie_secure=False,
        make_webhook_url="https://hook.make.test/x",
        make_api_key=None,
        cloudinary_url="cloudinary://key:secret@demo",
        timezone=VN,
        db_path=str(tmp_path / "web.db"),
        check_interval_seconds=30,
        fanpages=(Fanpage("Kiet LEs", "111"), Fanpage("HimiChinese", "222")),
        max_video_mb=100,
        video_enabled=True,
        run_scheduler=False,
        upload_folder="fanpage",
    )
    base.update(over)
    return WebConfig(**base)


def future(hours=2) -> str:
    return (datetime.now(VN) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M")


@pytest.fixture
def cfg(tmp_path):
    return make_cfg(tmp_path)


@pytest.fixture
def client(cfg):
    with TestClient(webapp.create_app(cfg, run_scheduler=False)) as c:
        yield c


def login(c) -> str:
    r = c.post("/login", data={"username": "admin", "password": PW}, follow_redirects=False)
    assert r.status_code == 303
    page = c.get("/").text
    token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    c.headers["X-CSRF-Token"] = token
    return token


@pytest.fixture
def authed(client):
    login(client)
    return client


def create(c, **body) -> int:
    body.setdefault("page_ids", ["111"])
    if not body.get("post_now"):
        body.setdefault("scheduled_at", future())
    r = c.post("/api/posts", json=body)
    assert r.status_code == 201, r.text
    return r.json()["ids"][0]


# ---------- Dang nhap ----------

def test_requires_login(client):
    assert client.get("/healthz").json() == {"ok": True}
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/api/posts").status_code == 401
    assert client.post("/api/posts", json={}).status_code == 401
    assert client.get("/partials/posts").status_code == 401
    assert client.get("/calendar", follow_redirects=False).status_code == 303


def test_wrong_password_and_lockout(client):
    for _ in range(5):
        assert client.post("/login", data={"username": "admin", "password": "sai"}).status_code == 401
    r = client.post("/login", data={"username": "admin", "password": PW})
    assert r.status_code == 429  # bi khoa du nhap dung mat khau


def test_wrong_username_rejected(client):
    assert client.post("/login", data={"username": "root", "password": PW}).status_code == 401


def test_csrf_required_for_writes(client):
    login(client)
    del client.headers["X-CSRF-Token"]
    r = client.post("/api/posts", json={"message": "a", "page_ids": ["111"], "post_now": True})
    assert r.status_code == 403


def test_logout(authed):
    assert authed.post("/logout").status_code == 204
    assert authed.get("/api/posts").status_code == 401


def test_login_limiter_window():
    lim = webapp.LoginLimiter(max_fails=2, window=10)
    lim.fail("ip", now=0)
    lim.fail("ip", now=1)
    assert lim.blocked("ip", now=5)
    assert not lim.blocked("ip", now=12)


# ---------- Tao / sua / huy ----------

def test_create_one_post_per_fanpage_keeps_image_order(authed, cfg):
    r = authed.post("/api/posts", json={"message": "Xin chào 🚀\r\ndòng 2", "images": [IMG2, IMG],
                                        "page_ids": ["111", "222"], "scheduled_at": future()})
    assert r.status_code == 201, r.text
    ids = r.json()["ids"]
    assert len(ids) == 2
    db = Storage(cfg.db_path)
    posts = [db.get(i) for i in ids]
    assert [p.page_name for p in posts] == ["Kiet LEs", "HimiChinese"]
    assert all(p.images == (IMG2, IMG) and p.status == PENDING for p in posts)
    assert posts[0].message == "Xin chào 🚀\ndòng 2"
    assert posts[0].media_type == "image"


@pytest.mark.parametrize("body,msg", [
    ({"message": "  ", "page_ids": ["111"]}, "nội dung hoặc ảnh"),
    ({"message": "a", "page_ids": []}, "fanpage"),
    ({"message": "a", "page_ids": ["999"]}, "Fanpage không có"),
    ({"message": "a", "images": [IMG], "video_url": VID, "page_ids": ["111"]}, "gộp"),
    ({"message": "a", "images": [IMG] * 11, "page_ids": ["111"]}, "10 ảnh"),
    ({"message": "a", "images": ["https://evil.test/x.jpg"], "page_ids": ["111"]}, "Link ảnh"),
    ({"video_url": "https://res.cloudinary.com/other/video/upload/v.mp4", "page_ids": ["111"]}, "Link video"),
    ({"message": "x" * 5001, "page_ids": ["111"]}, "5000"),
])
def test_create_validation(authed, body, msg):
    r = authed.post("/api/posts", json={"scheduled_at": future(), **body})
    assert r.status_code == 422
    assert msg in r.json()["detail"]


def test_cannot_schedule_in_past_or_without_time(authed):
    past = (datetime.now(VN) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
    r = authed.post("/api/posts", json={"message": "a", "page_ids": ["111"], "scheduled_at": past})
    assert r.status_code == 422 and "đã qua" in r.json()["detail"]
    r = authed.post("/api/posts", json={"message": "a", "page_ids": ["111"]})
    assert r.status_code == 422


def test_scheduled_time_is_vietnam_time(authed, cfg):
    local = future(5)
    pid = create(authed, message="a", scheduled_at=local)
    stored = Storage(cfg.db_path).get(pid).scheduled_at
    assert stored.utcoffset() == timedelta(0)  # luu UTC
    assert stored.astimezone(VN).strftime("%Y-%m-%dT%H:%M") == local
    assert authed.get(f"/api/posts/{pid}").json()["scheduled_at"].startswith(local)


def test_video_disabled_blocks_video(tmp_path):
    cfg = make_cfg(tmp_path, video_enabled=False)
    with TestClient(webapp.create_app(cfg, run_scheduler=False)) as c:
        login(c)
        r = c.post("/api/posts", json={"video_url": VID, "page_ids": ["111"], "post_now": True})
        assert r.status_code == 422 and "VIDEO_ENABLED" in r.json()["detail"]
        assert c.post("/api/cloudinary/sign", json={"resource_type": "video"}).status_code == 422
        assert c.post("/api/cloudinary/sign", json={"resource_type": "image"}).status_code == 200


def test_edit_cancel_retry_duplicate(authed, cfg):
    pid = create(authed, message="cũ", images=[IMG])
    r = authed.patch(f"/api/posts/{pid}", json={"message": "mới", "images": [IMG2, IMG],
                                                "page_ids": ["222"], "scheduled_at": future(3)})
    assert r.status_code == 200, r.text
    db = Storage(cfg.db_path)
    p = db.get(pid)
    assert (p.message, p.images, p.page_name) == ("mới", (IMG2, IMG), "HimiChinese")

    # Sua: chi 1 fanpage
    r = authed.patch(f"/api/posts/{pid}", json={"message": "x", "page_ids": ["111", "222"],
                                                "scheduled_at": future()})
    assert r.status_code == 422

    assert authed.delete(f"/api/posts/{pid}").status_code == 200
    assert db.get(pid).status == CANCELLED
    assert authed.delete(f"/api/posts/{pid}").status_code == 409
    assert authed.patch(f"/api/posts/{pid}", json={"message": "x", "page_ids": ["111"],
                                                   "scheduled_at": future()}).status_code == 409
    assert authed.delete("/api/posts/99999").status_code == 404

    # Dang lai: chi bai loi
    assert authed.post(f"/api/posts/{pid}/retry", json={"post_now": True}).status_code == 409
    db.mark_failed(pid, "boom")
    assert authed.post(f"/api/posts/{pid}/retry", json={"post_now": True}).status_code == 200
    p = db.get(pid)
    assert p.status == PENDING and p.error is None

    r = authed.post(f"/api/posts/{pid}/duplicate", json={"scheduled_at": future(4)})
    assert r.status_code == 201
    dup = db.get(r.json()["id"])
    assert (dup.message, dup.images, dup.page_id, dup.status) == ("mới", (IMG2, IMG), "222", PENDING)
    assert authed.post(f"/api/posts/{pid}/duplicate", json={}).status_code == 422  # can gio moi


def test_edit_switches_images_to_video(authed, cfg):
    pid = create(authed, message="a", images=[IMG])
    r = authed.patch(f"/api/posts/{pid}", json={"message": "a", "video_url": VID, "page_ids": ["111"],
                                                "scheduled_at": future()})
    assert r.status_code == 200
    p = Storage(cfg.db_path).get(pid)
    assert p.images == () and p.image_url is None and p.video_url == VID and p.media_type == "video"


def test_list_tabs_and_filter(authed, cfg):
    a = create(authed, message="a", scheduled_at=future(1))
    create(authed, message="b", page_ids=["222"], scheduled_at=future(2))
    Storage(cfg.db_path).mark_failed(a, "lỗi FB <b>")
    assert [p["message"] for p in authed.get("/api/posts?status=pending").json()] == ["b"]
    assert authed.get("/api/posts?status=failed").json()[0]["error"] == "lỗi FB <b>"
    assert authed.get("/api/posts?status=pending&page_id=111").json() == []
    html = authed.get("/partials/posts?tab=failed").text
    assert "lỗi FB &lt;b&gt;" in html and "Đăng lại" in html  # da escape HTML


def test_pages_render(authed):
    pid = create(authed, message="lịch video", video_url=VID)
    for url in ("/", "/?tab=failed", "/posts/new", f"/posts/new?from_id={pid}", f"/posts/{pid}/edit",
                "/calendar", "/calendar?month=2026-02", "/calendar?month=bad"):
        assert authed.get(url).status_code == 200, url
    assert "lịch video" in authed.get("/calendar").text or "lịch video" in authed.get(
        f"/calendar?month={future()[:7]}").text
    assert [(p["page_id"], p["name"]) for p in authed.get("/api/fanpages").json()] == [
        ("111", "Kiet LEs"), ("222", "HimiChinese")]


def test_sign_returns_valid_signature(authed):
    data = authed.post("/api/cloudinary/sign", json={"resource_type": "image"}).json()
    assert data["params"]["format"] == "jpg" and data["params"]["folder"] == "fanpage"
    assert abs(data["params"]["timestamp"] - time.time()) < 60
    assert data["api_key"] == "key" and "secret" not in json.dumps(data)
    assert data["signature"] == publisher.sign_upload(data["params"], "secret")
    assert data["upload_url"] == "https://api.cloudinary.com/v1_1/demo/image/upload"
    assert authed.post("/api/cloudinary/sign", json={"resource_type": "raw"}).status_code == 422


def test_thumb_url():
    assert webapp.thumb_url(IMG) == "https://res.cloudinary.com/demo/image/upload/c_fill,w_200,h_200,q_auto/v1/fanpage/a.jpg"
    assert webapp.thumb_url(VID, video=True).endswith("/v1/fanpage/v.jpg")


# ---------- Bo lap lich ----------

@pytest.fixture
def make_calls(monkeypatch):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, text="Accepted")

    real = httpx.AsyncClient
    monkeypatch.setattr(publisher.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return calls


T0 = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)


def test_publish_due_payloads_per_type(cfg, make_calls):
    db = Storage(cfg.db_path)
    t = db.add(0, "chỉ chữ", None, T0, page_id="111", page_name="Kiet LEs")
    i = db.add(0, "ảnh", None, T0, page_id="111", page_name="Kiet LEs", images=[IMG2, IMG])
    v = db.add(0, "", None, T0, page_id="222", page_name="HimiChinese", video_url=VID)
    later = db.add(0, "sau", None, T0 + timedelta(hours=1), page_id="111")

    assert asyncio.run(webapp.publish_due(db, cfg, T0)) == 3
    assert make_calls == [
        {"message": "chỉ chữ", "page_id": "111"},
        {"message": "ảnh", "image_url": IMG2, "page_id": "111",
         "photos": [{"type": "url", "url": IMG2}, {"type": "url", "url": IMG}]},
        {"message": "", "video_url": VID, "page_id": "222"},
    ]
    assert [db.get(x).status for x in (t, i, v, later)] == [POSTED, POSTED, POSTED, PENDING]
    # Chay lai: khong dang trung
    assert asyncio.run(webapp.publish_due(db, cfg, T0)) == 0
    assert len(make_calls) == 3


def test_publish_due_never_sends_invalid_post(cfg, make_calls):
    db = Storage(cfg.db_path)
    empty = db.add(0, "   ", None, T0, page_id="111")
    no_page = db.add(0, "không fanpage", None, T0)
    asyncio.run(webapp.publish_due(db, cfg, T0))
    assert make_calls == []  # request rong/thieu page_id lam Make tu tat scenario
    assert db.get(empty).status == FAILED and "trống" in db.get(empty).error
    assert db.get(no_page).status == FAILED


def test_publish_due_marks_failed_on_http_error(cfg, monkeypatch):
    real = httpx.AsyncClient
    monkeypatch.setattr(publisher.httpx, "AsyncClient", lambda **kw: real(
        transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom")), **kw))
    db = Storage(cfg.db_path)
    pid = db.add(0, "a", None, T0, page_id="111")
    assert asyncio.run(webapp.publish_due(db, cfg, T0)) == 0
    assert db.get(pid).status == FAILED and "500" in db.get(pid).error


def test_restart_recovers_interrupted_and_late_posts(cfg, make_calls):
    db = Storage(cfg.db_path)
    late = db.add(0, "trễ", None, T0 - timedelta(hours=3), page_id="111")
    db.add(0, "đúng giờ", None, T0, page_id="111")
    db.claim_due(T0 - timedelta(hours=1))  # 'late' -> posting, roi app bi tat
    assert db.get(late).status == POSTING
    db2 = Storage(cfg.db_path)  # khoi dong lai
    assert db2.get(late).status == PENDING
    assert asyncio.run(webapp.publish_due(db2, cfg, T0)) == 2


def test_scheduler_loop_post_now_wakes_immediately(tmp_path, make_calls):
    cfg = make_cfg(tmp_path, check_interval_seconds=3600)
    with TestClient(webapp.create_app(cfg, run_scheduler=True)) as c:
        login(c)
        pid = create(c, message="ngay", post_now=True)
        db = Storage(cfg.db_path)
        deadline = time.time() + 5
        while db.get(pid).status != POSTED and time.time() < deadline:
            time.sleep(0.02)
        assert db.get(pid).status == POSTED
    assert make_calls == [{"message": "ngay", "page_id": "111"}]


# ---------- Migration DB cu ----------

def test_migrates_old_db_without_video_columns(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
            message TEXT NOT NULL DEFAULT '', image_url TEXT, scheduled_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', error TEXT, created_at TEXT NOT NULL, posted_at TEXT)""")
        conn.execute("INSERT INTO posts (chat_id, message, image_url, scheduled_at, created_at) "
                     "VALUES (5, 'cũ', 'https://x/a.jpg', ?, ?)", (T0.isoformat(), T0.isoformat()))
    db = Storage(path)
    old = db.get(1)
    assert old.images == ("https://x/a.jpg",) and old.video_url is None and old.media_type == "image"
    new = db.add(0, "v", None, T0, page_id="1", video_url=VID)
    assert db.get(new).media_type == "video"
    with pytest.raises(ValueError):
        db.add(0, "x", None, T0, images=[IMG], video_url=VID)


# ---------- Fanpage: dong bo tu Make / quan ly ----------

GRAPH = {"data": [{"id": "111", "name": "Kiet LEs (FB)", "access_token": "bi-mat"},
                  {"id": "333", "name": "Page moi"}], "paging": {}}


@pytest.mark.parametrize("text", [
    "111|Kiet LEs (FB)\n333|Page moi\n",
    "111|Kiet LEs (FB)\r\nrac\n333|Page moi\n111|trung",
    json.dumps(GRAPH),
    json.dumps(GRAPH["data"]),
    json.dumps({"body": GRAPH}),
    json.dumps({"body": json.dumps(GRAPH)}),
    json.dumps({"pages": GRAPH["data"] + [{"id": "abc", "name": "x"}, {"id": "111", "name": "trung"}]}),
])
def test_parse_pages_accepts_common_shapes(text):
    assert publisher.parse_pages(text) == [("111", "Kiet LEs (FB)"), ("333", "Page moi")]


@pytest.mark.parametrize("text,msg", [("Accepted", "Webhook Response"), ("<html>", "định dạng"), ('{"x": 1}', "mảng")])
def test_parse_pages_errors(text, msg):
    with pytest.raises(publisher.PublishError, match=msg):
        publisher.parse_pages(text)


def sync_client(tmp_path, monkeypatch, responder):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content.decode("utf-8")))
        return responder(request)

    real = httpx.AsyncClient
    monkeypatch.setattr(publisher.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    cfg = make_cfg(tmp_path, make_pages_webhook_url="https://hook.make.test/pages")
    return cfg, seen


def test_sync_adds_new_hidden_and_flags_lost_pages(tmp_path, monkeypatch):
    cfg, seen = sync_client(tmp_path, monkeypatch, lambda r: httpx.Response(200, json=GRAPH))
    with TestClient(webapp.create_app(cfg, run_scheduler=False)) as c:
        login(c)
        r = c.post("/api/fanpages/sync")
        assert r.status_code == 200, r.text
        data = r.json()
        assert seen == [{"action": "list_pages"}]
        assert (data["total"], data["added"], data["missing"]) == (2, ["333"], ["222"])
        assert "bi-mat" not in r.text  # token cua page khong bi luu/tra ra

        pages = {p["page_id"]: p for p in c.get("/api/fanpages?all=true").json()}
        assert pages["333"]["enabled"] is False and pages["333"]["source"] == "make"
        assert pages["111"]["fb_name"] == "Kiet LEs (FB)" and pages["111"]["name"] == "Kiet LEs (FB)"
        assert pages["222"]["missing"] is True

        # Page an khong dung de tao bai; bat len thi dung duoc
        body = {"message": "a", "page_ids": ["333"], "scheduled_at": future()}
        assert c.post("/api/posts", json=body).status_code == 422
        assert c.patch("/api/fanpages/333", json={"enabled": True, "alias": "Page Moi"}).json()["name"] == "Page Moi"
        assert c.post("/api/posts", json=body).status_code == 201
        assert [p["page_id"] for p in c.get("/api/fanpages").json()] == ["111", "222", "333"]

        # Page mat quyen: chan tao bai
        r = c.post("/api/posts", json={**body, "page_ids": ["222"]})
        assert r.status_code == 422 and "không còn quyền" in r.json()["detail"]
        assert "không còn quyền" in c.get("/fanpages").text


def test_sync_errors_do_not_change_pages(tmp_path, monkeypatch):
    cfg, _ = sync_client(tmp_path, monkeypatch, lambda r: httpx.Response(200, text="Accepted"))
    with TestClient(webapp.create_app(cfg, run_scheduler=False)) as c:
        login(c)
        r = c.post("/api/fanpages/sync")
        assert r.status_code == 422 and "Accepted" in r.json()["detail"]
        assert not any(p["missing"] for p in c.get("/api/fanpages?all=true").json())


def test_sync_empty_result_is_rejected(tmp_path, monkeypatch):
    cfg, _ = sync_client(tmp_path, monkeypatch, lambda r: httpx.Response(200, json={"data": []}))
    with TestClient(webapp.create_app(cfg, run_scheduler=False)) as c:
        login(c)
        assert c.post("/api/fanpages/sync").status_code == 422
        assert not any(p["missing"] for p in c.get("/api/fanpages?all=true").json())


def test_sync_disabled_without_webhook(authed):
    r = authed.post("/api/fanpages/sync")
    assert r.status_code == 422 and "MAKE_PAGES_WEBHOOK_URL" in r.json()["detail"]
    assert authed.get("/fanpages").status_code == 200


def test_manual_add_and_validation(authed):
    assert authed.post("/api/fanpages", json={"page_id": "444", "name": "Thu cong"}).status_code == 200
    assert authed.post("/api/fanpages", json={"page_id": "444", "name": "lai"}).status_code == 409
    assert authed.post("/api/fanpages", json={"page_id": "abc", "name": "x"}).status_code == 422
    assert authed.patch("/api/fanpages/999", json={"enabled": False}).status_code == 404
    assert "444" in [p["page_id"] for p in authed.get("/api/fanpages").json()]


def test_seed_does_not_override_web_changes(tmp_path):
    cfg = make_cfg(tmp_path)
    db = Storage(cfg.db_path)
    db.seed_fanpages(cfg.fanpages)
    db.update_fanpage("111", alias="Ten moi", enabled=False)
    db.seed_fanpages(cfg.fanpages)  # khoi dong lai
    p = db.get_fanpage("111")
    assert (p.name, p.enabled) == ("Ten moi", False)


def test_publish_due_skips_pages_make_lost(cfg, make_calls):
    db = Storage(cfg.db_path)
    db.seed_fanpages(cfg.fanpages)
    db.sync_fanpages([("111", "Kiet LEs")])  # 222 mat quyen
    ok = db.add(0, "a", None, T0, page_id="111")
    lost = db.add(0, "b", None, T0, page_id="222")
    asyncio.run(webapp.publish_due(db, cfg, T0))
    assert make_calls == [{"message": "a", "page_id": "111"}]
    assert db.get(ok).status == POSTED
    assert db.get(lost).status == FAILED and "Reauthorize" in db.get(lost).error


# ---------- Ghep anh ----------

def test_collage_page(client):
    assert client.get("/collage", follow_redirects=False).status_code == 303  # can dang nhap
    login(client)
    html = client.get("/collage").text
    assert 'id="people-input"' in html and 'id="knowledge-input"' in html
    # 2 tab: 4 anh va 1 anh, moi tab co o chu + nut tao rieng; tab 1 anh an luc dau
    assert 'id="single-input"' in html
    for tab in ("four", "one"):
        for part in ("panel", "text", "count", "generate", "status", "error", "results"):
            assert html.count(f'id="{tab}-{part}"') == 1
        assert f'data-tab="{tab}"' in html
    assert 'id="one-panel" hidden' in html and 'id="four-panel" hidden' not in html
    assert 'href="/collage"' in client.get("/").text


# ---------- Bao cao fanpage ----------

def test_reports_page_without_tokens(authed):
    r = authed.get("/reports")
    assert r.status_code == 200 and "FB_PAGE_TOKENS" in r.text


def test_reports_page_shows_stats_and_caches(tmp_path, monkeypatch):
    import insights
    calls = []

    async def fake_fetch(tokens, **kw):
        calls.append(tokens)
        return [insights.PageReport("111", "Kiet <LEs>", 2500, (
            insights.ReelStat("r1", "Reel đầu", datetime(2026, 12, 3, 2, tzinfo=timezone.utc), 1234,
                              "https://www.facebook.com/reel/1"),)),
                insights.PageReport("222", "222", None, error="Token hết hạn")]

    monkeypatch.setattr(webapp, "fetch_reports", fake_fetch)
    cfg = make_cfg(tmp_path, fb_page_tokens={"111": "a", "222": "b"})
    with TestClient(webapp.create_app(cfg, run_scheduler=False)) as c:
        login(c)
        html = c.get("/reports").text
        assert "Kiet &lt;LEs&gt;" in html and "2.500" in html and "1.234" in html
        assert "03/12/2026 09:00" in html and "Token hết hạn" in html
        c.get("/reports")
        assert len(calls) == 1  # cache 5 phut
        c.get("/reports?refresh=1")
        assert len(calls) == 2
