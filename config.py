"""Doc cau hinh tu bien moi truong / file .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import time
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


@dataclass(frozen=True)
class Fanpage:
    name: str
    page_id: str


@dataclass(frozen=True)
class Config:
    telegram_token: str
    allowed_user_ids: frozenset[int]
    make_webhook_url: str | None
    make_api_key: str | None
    cloudinary_url: str
    timezone: ZoneInfo
    db_path: str
    check_interval_seconds: int
    fanpages: tuple[Fanpage, ...]
    run_scheduler: bool = True
    database_url: str | None = None  # Postgres (Neon); None = SQLite tai db_path
    fb_page_tokens: dict[str, str] = field(default_factory=dict)  # page_id -> Page Access Token
    report_time: time | None = None  # gio gui bao cao fanpage hang ngay; None = tat

    @property
    def db_target(self) -> str:
        return self.database_url or self.db_path


@dataclass(frozen=True)
class WebConfig:
    admin_username: str
    admin_password_hash: str
    session_secret: str
    cookie_secure: bool
    make_webhook_url: str | None  # webhook mac dinh cho fanpage chua gan tai khoan Make
    make_api_key: str | None
    cloudinary_url: str
    timezone: ZoneInfo
    db_path: str
    check_interval_seconds: int
    fanpages: tuple[Fanpage, ...]
    max_video_mb: int
    video_enabled: bool
    run_scheduler: bool
    upload_folder: str
    make_pages_webhook_url: str | None = None
    database_url: str | None = None  # Postgres (Neon); None = SQLite tai db_path
    fb_page_tokens: dict[str, str] = field(default_factory=dict)  # page_id -> Page Access Token

    @property
    def db_target(self) -> str:
        return self.database_url or self.db_path


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise SystemExit(f"{name} phai la true/false.")


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Thieu bien moi truong {name}. Hay dien vao file .env (xem .env.example).")
    return value


def _cloudinary_url() -> str:
    """Chap nhan 3 bien rieng (CLOUD_NAME/API_KEY/API_SECRET) hoac 1 bien CLOUDINARY_URL."""
    name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    if name or key or secret:
        missing = [n for n, v in (("CLOUDINARY_CLOUD_NAME", name), ("CLOUDINARY_API_KEY", key),
                                  ("CLOUDINARY_API_SECRET", secret)) if not v]
        if missing:
            raise SystemExit(f"Thieu {', '.join(missing)} trong file .env.")
        return f"cloudinary://{key}:{secret}@{name}"
    url = os.getenv("CLOUDINARY_URL", "").strip()
    if not url:
        raise SystemExit(
            "Thieu cau hinh Cloudinary: dien CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, "
            "CLOUDINARY_API_SECRET vao file .env."
        )
    return url


def parse_fanpages(raw: str) -> tuple[Fanpage, ...]:
    """FANPAGES="Ten 1=ID1;Ten 2=ID2" -> danh sach fanpage (giu thu tu)."""
    pages: list[Fanpage] = []
    for item in raw.split(";"):
        item = item.strip()
        if not item:
            continue
        name, sep, page_id = item.rpartition("=")
        name, page_id = name.strip(), page_id.strip()
        if not sep or not name or not page_id.isdigit():
            raise SystemExit(
                f"FANPAGES sai dinh dang o '{item}'. Dung dang: Ten fanpage=ID;Ten khac=ID"
            )
        if any(p.page_id == page_id for p in pages):
            raise SystemExit(f"FANPAGES bi trung ID {page_id}.")
        pages.append(Fanpage(name=name, page_id=page_id))
    if not pages:
        raise SystemExit("Thieu FANPAGES trong file .env. Vi du: FANPAGES=Kiet LEs=1564872973381111")
    return tuple(pages)


def parse_fb_tokens(raw: str) -> dict[str, str]:
    """FB_PAGE_TOKENS="PageID=token;PageID=token" -> {page_id: token} (giu thu tu)."""
    tokens: dict[str, str] = {}
    for item in raw.split(";"):
        item = item.strip()
        if not item:
            continue
        page_id, sep, token = item.partition("=")
        page_id, token = page_id.strip(), token.strip()
        if not sep or not page_id.isdigit() or not token:
            raise SystemExit("FB_PAGE_TOKENS sai dinh dang. Dung dang: PageID=token;PageID=token "
                             "(chay python get_page_tokens.py de tao).")
        tokens[page_id] = token
    return tokens


def parse_report_time(raw: str) -> time | None:
    """REPORT_TIME="08:00" -> time(8, 0); de trong = tat bao cao tu dong."""
    raw = raw.strip()
    if not raw:
        return None
    hh, sep, mm = raw.replace("h", ":").partition(":")
    try:
        return time(int(hh), int(mm or 0))
    except ValueError:
        raise SystemExit("REPORT_TIME phai co dang HH:MM, vd. 08:00") from None


def _database_url() -> str | None:
    url = os.getenv("DATABASE_URL", "").strip()
    if url and not url.startswith(("postgres://", "postgresql://")):
        raise SystemExit("DATABASE_URL phai bat dau bang postgresql:// (vd. chuoi ket noi Neon).")
    return url or None


def load_config() -> Config:
    load_dotenv()

    # De trong lan dau: bot chi tra loi ID Telegram cua ban de ban dien vao.
    raw_ids = os.getenv("ALLOWED_USER_IDS", "")
    try:
        allowed = frozenset(int(x) for x in raw_ids.replace(" ", "").split(",") if x)
    except ValueError as exc:
        raise SystemExit("ALLOWED_USER_IDS phai la cac so, cach nhau bang dau phay.") from exc

    return Config(
        telegram_token=_require("TELEGRAM_BOT_TOKEN"),
        allowed_user_ids=allowed,
        make_webhook_url=os.getenv("MAKE_WEBHOOK_URL", "").strip() or None,
        make_api_key=os.getenv("MAKE_API_KEY", "").strip() or None,
        cloudinary_url=_cloudinary_url(),
        timezone=ZoneInfo(os.getenv("TIMEZONE", "Asia/Ho_Chi_Minh")),
        db_path=os.getenv("DB_PATH", "posts.db"),
        check_interval_seconds=int(os.getenv("CHECK_INTERVAL_SECONDS", "30")),
        fanpages=parse_fanpages(os.getenv("FANPAGES", "")),
        run_scheduler=_bool("BOT_RUN_SCHEDULER", True),
        database_url=_database_url(),
        fb_page_tokens=parse_fb_tokens(os.getenv("FB_PAGE_TOKENS", "")),
        report_time=parse_report_time(os.getenv("REPORT_TIME", "")),
    )


def load_web_config() -> WebConfig:
    load_dotenv()
    secret = _require("SESSION_SECRET")
    if len(secret) < 32:
        raise SystemExit("SESSION_SECRET phai dai it nhat 32 ky tu ngau nhien.")
    pw_hash = _require("ADMIN_PASSWORD_HASH")
    if not pw_hash.startswith("$2"):
        raise SystemExit("ADMIN_PASSWORD_HASH phai la bcrypt hash (chay: python hash_password.py).")
    return WebConfig(
        admin_username=_require("ADMIN_USERNAME"),
        admin_password_hash=pw_hash,
        session_secret=secret,
        cookie_secure=_bool("SESSION_COOKIE_SECURE", True),
        make_webhook_url=os.getenv("MAKE_WEBHOOK_URL", "").strip() or None,
        make_api_key=os.getenv("MAKE_API_KEY", "").strip() or None,
        cloudinary_url=_cloudinary_url(),
        timezone=ZoneInfo(os.getenv("TIMEZONE", "Asia/Ho_Chi_Minh")),
        db_path=os.getenv("DB_PATH", "posts.db"),
        check_interval_seconds=int(os.getenv("CHECK_INTERVAL_SECONDS", "30")),
        # Web: FANPAGES chi de nap lan dau; co the de trong roi dong bo tu Make.
        fanpages=parse_fanpages(os.getenv("FANPAGES", "")) if os.getenv("FANPAGES", "").strip() else (),
        max_video_mb=int(os.getenv("MAX_VIDEO_MB", "100")),
        video_enabled=_bool("VIDEO_ENABLED", False),
        run_scheduler=_bool("WEB_RUN_SCHEDULER", True),
        upload_folder=os.getenv("CLOUDINARY_FOLDER", "fanpage").strip() or "fanpage",
        make_pages_webhook_url=os.getenv("MAKE_PAGES_WEBHOOK_URL", "").strip() or None,
        database_url=_database_url(),
        fb_page_tokens=parse_fb_tokens(os.getenv("FB_PAGE_TOKENS", "")),
    )
