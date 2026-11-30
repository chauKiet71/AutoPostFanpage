"""Doc cau hinh tu bien moi truong / file .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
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
    make_webhook_url: str
    make_api_key: str | None
    cloudinary_url: str
    timezone: ZoneInfo
    db_path: str
    check_interval_seconds: int
    fanpages: tuple[Fanpage, ...]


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
        make_webhook_url=_require("MAKE_WEBHOOK_URL"),
        make_api_key=os.getenv("MAKE_API_KEY", "").strip() or None,
        cloudinary_url=_cloudinary_url(),
        timezone=ZoneInfo(os.getenv("TIMEZONE", "Asia/Ho_Chi_Minh")),
        db_path=os.getenv("DB_PATH", "posts.db"),
        check_interval_seconds=int(os.getenv("CHECK_INTERVAL_SECONDS", "30")),
        fanpages=parse_fanpages(os.getenv("FANPAGES", "")),
    )
