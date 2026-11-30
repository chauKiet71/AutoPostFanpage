from datetime import datetime, timedelta, timezone

from storage import CANCELLED, FAILED, POSTED, POSTING, Storage

T0 = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)


def test_claim_due_only_returns_due_pending_posts_once(tmp_path):
    db = Storage(str(tmp_path / "p.db"))
    due = db.add(1, "đến giờ", "https://res.cloudinary.com/x.jpg", T0)
    later = db.add(1, "chưa tới", None, T0 + timedelta(hours=1))

    claimed = db.claim_due(T0)
    assert [p.id for p in claimed] == [due]
    assert claimed[0].message == "đến giờ"
    assert claimed[0].image_url == "https://res.cloudinary.com/x.jpg"
    assert db.get(due).status == POSTING

    # Goi lai khong lay trung bai dang dang.
    assert db.claim_due(T0) == []
    assert db.get(later).status == "pending"


def test_timezone_aware_comparison(tmp_path):
    from zoneinfo import ZoneInfo

    db = Storage(str(tmp_path / "p.db"))
    vn = ZoneInfo("Asia/Ho_Chi_Minh")
    pid = db.add(1, "9h sáng VN", None, datetime(2026, 12, 1, 9, 0, tzinfo=vn))  # = 02:00 UTC
    assert db.claim_due(T0 - timedelta(minutes=1)) == []
    assert [p.id for p in db.claim_due(T0)] == [pid]


def test_mark_posted_failed_and_cancel(tmp_path):
    db = Storage(str(tmp_path / "p.db"))
    a = db.add(1, "a", None, T0)
    b = db.add(1, "b", None, T0)
    c = db.add(1, "c", None, T0 + timedelta(days=1))

    db.claim_due(T0)
    db.mark_posted(a)
    db.mark_failed(b, "lỗi mạng")
    assert db.get(a).status == POSTED
    assert db.get(b).status == FAILED and db.get(b).error == "lỗi mạng"

    assert not db.cancel(c, chat_id=999)  # chat khac khong huy duoc
    assert [p.id for p in db.list_pending(1)] == [c]
    assert db.cancel(c, chat_id=1)
    assert db.get(c).status == CANCELLED
    assert not db.cancel(c, chat_id=1)  # huy lan 2 -> False
    assert db.list_pending(1) == []


def test_restart_requeues_interrupted_posts(tmp_path):
    path = str(tmp_path / "p.db")
    db = Storage(path)
    pid = db.add(1, "đang đăng thì tắt bot", None, T0)
    db.claim_due(T0)
    assert db.get(pid).status == POSTING

    db2 = Storage(path)  # khoi dong lai
    assert db2.get(pid).status == "pending"


def test_page_fields_roundtrip_and_old_db_upgrade(tmp_path):
    import sqlite3

    path = str(tmp_path / "old.db")
    # DB kieu cu, chua co cot page_id/page_name
    conn = sqlite3.connect(path)
    conn.executescript("""CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
        message TEXT NOT NULL DEFAULT '', image_url TEXT, scheduled_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', error TEXT, created_at TEXT NOT NULL, posted_at TEXT);""")
    conn.execute("INSERT INTO posts (chat_id, message, scheduled_at, created_at) VALUES (1,'cu',?,?)",
                 (T0.isoformat(), T0.isoformat()))
    conn.commit(); conn.close()

    db = Storage(path)
    old = db.get(1)
    assert old.page_id is None and old.message == "cu"
    new = db.add(1, "moi", None, T0, page_id="42", page_name="Trang B")
    assert (db.get(new).page_id, db.get(new).page_name) == ("42", "Trang B")


def test_multiple_images_keep_order(tmp_path):
    db = Storage(str(tmp_path / "p.db"))
    urls = ["https://c/1.jpg", "https://c/2.jpg", "https://c/3.jpg"]
    pid = db.add(1, "album", None, T0, images=urls)
    post = db.get(pid)
    assert post.images == tuple(urls)
    assert post.image_url == "https://c/1.jpg"  # anh dau, Router tren Make dung truong nay


def test_single_image_url_still_works(tmp_path):
    db = Storage(str(tmp_path / "p.db"))
    assert db.get(db.add(1, "x", "https://c/a.jpg", T0)).images == ("https://c/a.jpg",)
    assert db.get(db.add(1, "chi chu", None, T0)).images == ()
