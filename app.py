"""Web app len lich dang bai Fanpage (anh + video) qua webhook Make.

Chay local:  .venv\\Scripts\\uvicorn app:app --reload --port 3000
"""
from __future__ import annotations

import asyncio
import calendar as _calendar
import hmac
import logging
import secrets
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import bcrypt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from config import WebConfig, load_web_config
from insights import fetch_reports, fmt_num, short_text
from publisher import (MAX_PHOTOS, PublishError, cloudinary_credentials, fetch_pages, resolve_webhook,
                       send_to_make, sign_upload)
from storage import CANCELLED, FAILED, PENDING, POSTED, POSTING, MakeAccount, Page, Post, Storage

log = logging.getLogger("fanpage-web")
logging.getLogger("httpx").setLevel(logging.WARNING)

BASE_DIR = Path(__file__).resolve().parent
MAX_MESSAGE = 5000
WEB_CHAT_ID = 0  # bai tao tu web (bot Telegram dung chat_id that)
TABS = {
    "pending": ("Chờ đăng", (PENDING, POSTING), False),
    "posted": ("Đã đăng", (POSTED,), True),
    "failed": ("Lỗi", (FAILED,), True),
    "cancelled": ("Đã hủy", (CANCELLED,), True),
}
MISSING_PAGE_ERROR = ("Make không còn quyền đăng lên fanpage này. Reauthorize kết nối Facebook "
                      "trên Make, bấm “Đồng bộ từ Make” rồi đăng lại.")
STATUS_LABEL = {PENDING: "Chờ đăng", POSTING: "Đang đăng", POSTED: "Đã gửi Make",
                FAILED: "Lỗi", CANCELLED: "Đã hủy"}


# ---------- Dang bai (bo lap lich) ----------

async def publish_due(db: Storage, cfg: WebConfig, now: datetime | None = None) -> int:
    """Gui moi bai den gio sang Make. Tra ve so bai da gui thanh cong."""
    sent = 0
    for post in db.claim_due(now or datetime.now(timezone.utc)):
        if not post.page_id:  # Make map {{1.page_id}}: thieu se lam scenario bi tat
            db.mark_failed(post.id, "Bài không có fanpage (page_id).")
            continue
        page = db.get_fanpage(post.page_id)
        if page and page.missing:  # gui di se loi tren Make -> scenario bi tat
            db.mark_failed(post.id, MISSING_PAGE_ERROR)
            continue
        try:
            url, key = resolve_webhook(db, post.page_id, cfg.make_webhook_url, cfg.make_api_key)
            await send_to_make(url, post.message, post.images, key,
                               page_id=post.page_id, video_url=post.video_url)
        except PublishError as exc:
            log.error("Dang bai #%s that bai: %s", post.id, exc)
            db.mark_failed(post.id, str(exc))
            continue
        except Exception as exc:  # khong de 1 bai loi lam dung vong lap
            log.exception("Loi khi dang bai #%s", post.id)
            db.mark_failed(post.id, f"Lỗi không xác định: {exc}")
            continue
        db.mark_posted(post.id)
        sent += 1
        log.info("Da gui bai #%s sang Make (%s)", post.id, post.page_name)
    return sent


async def _scheduler_loop(app: FastAPI) -> None:
    cfg: WebConfig = app.state.cfg
    while True:
        try:
            await publish_due(app.state.db, cfg)
        except Exception:
            log.exception("Vong lap lich bi loi")
        try:  # "Dang ngay" danh thuc vong lap som
            await asyncio.wait_for(app.state.wake.wait(), timeout=cfg.check_interval_seconds)
        except asyncio.TimeoutError:
            pass
        app.state.wake.clear()


# ---------- Dang nhap ----------

@dataclass
class LoginLimiter:
    """Chan brute-force: qua `max_fails` lan sai trong `window` giay -> khoa toi het `window`."""
    max_fails: int = 5
    window: float = 15 * 60

    def __post_init__(self) -> None:
        self._fails: dict[str, list[float]] = {}

    def _recent(self, key: str, now: float) -> list[float]:
        items = [t for t in self._fails.get(key, []) if now - t < self.window]
        self._fails[key] = items
        return items

    def blocked(self, key: str, now: float | None = None) -> bool:
        return len(self._recent(key, now if now is not None else time.monotonic())) >= self.max_fails

    def fail(self, key: str, now: float | None = None) -> None:
        now = now if now is not None else time.monotonic()
        self._recent(key, now).append(now)

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)


def _client_ip(request: Request) -> str:
    # Sau reverse proxy (Coolify/Traefik): proxy noi IP that vao CUOI X-Forwarded-For.
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "?"


def _check_login(cfg: WebConfig, username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(username.encode(), cfg.admin_username.encode())
    try:
        pw_ok = bcrypt.checkpw(password.encode(), cfg.admin_password_hash.encode())
    except ValueError:
        pw_ok = False
    return user_ok and pw_ok


# ---------- Kiem tra du lieu ----------

class PostIn(BaseModel):
    message: str = ""
    images: list[str] = Field(default_factory=list)
    video_url: str | None = None
    page_ids: list[str] = Field(default_factory=list)
    scheduled_at: str | None = None  # "YYYY-MM-DDTHH:MM" gio dia phuong (TIMEZONE)
    post_now: bool = False


class TimeIn(BaseModel):
    scheduled_at: str | None = None
    post_now: bool = False


class FanpageIn(BaseModel):
    page_id: str
    name: str
    make_account_id: int | None = None


class FanpagePatch(BaseModel):
    alias: str | None = None
    enabled: bool | None = None
    make_account_id: int | None = None  # chi ap dung khi gui kem truong nay (null = bo gan)


class MakeAccountIn(BaseModel):
    name: str
    webhook_url: str
    api_key: str | None = None


class MakeAccountPatch(BaseModel):
    name: str | None = None
    webhook_url: str | None = None
    api_key: str | None = None  # chi ap dung khi gui kem ("" = xoa)


def validate_webhook_url(url: str) -> str:
    url = url.strip()
    if not url.startswith("https://") or len(url) > 500 or any(ch.isspace() for ch in url):
        raise ValidationError("Webhook URL phải bắt đầu bằng https:// (copy từ module Webhooks trên Make).")
    return url


def mask_url(url: str) -> str:
    """Chi hien phan dau + 4 ky tu cuoi: webhook URL la bi mat (ai co URL deu dang bai duoc)."""
    head, _, tail = url.rpartition("/")
    return f"{head}/…{tail[-4:]}" if len(tail) > 4 else url


class SignIn(BaseModel):
    resource_type: str = "image"


class ValidationError(ValueError):
    pass


def parse_local_time(raw: str | None, post_now: bool, tz, now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    if post_now:
        return now
    if not raw:
        raise ValidationError("Chọn thời gian đăng hoặc bấm “Đăng ngay”.")
    try:
        local = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError("Thời gian không hợp lệ.") from exc
    when = local.replace(tzinfo=tz) if local.tzinfo is None else local
    if when <= now:
        raise ValidationError("Thời gian đăng đã qua, hãy chọn thời điểm trong tương lai.")
    return when


def _media_prefix(cfg: WebConfig, kind: str) -> str:
    cloud_name = cloudinary_credentials(cfg.cloudinary_url)[0]
    return f"https://res.cloudinary.com/{cloud_name}/{kind}/upload/"


def validate_post(
    cfg: WebConfig, data: PostIn, pages: list[Page], single_page: bool = False
) -> tuple[str, list[str], str | None, list[Page]]:
    """`pages`: cac fanpage dang bat (tu DB)."""
    message = data.message.replace("\r\n", "\n")
    images = [u.strip() for u in data.images if u and u.strip()]
    video = (data.video_url or "").strip() or None
    if len(message) > MAX_MESSAGE:
        raise ValidationError(f"Nội dung tối đa {MAX_MESSAGE} ký tự.")
    if images and video:
        raise ValidationError("Không được gộp ảnh và video trong cùng 1 bài.")
    if len(images) > MAX_PHOTOS:
        raise ValidationError(f"Tối đa {MAX_PHOTOS} ảnh mỗi bài.")
    if not message.strip() and not images and not video:
        raise ValidationError("Bài cần có nội dung hoặc ảnh/video.")
    if video and not cfg.video_enabled:
        raise ValidationError("Đăng video chưa được bật (VIDEO_ENABLED). "
                              "Cần thêm nhánh “Co video” trên Make trước.")
    img_prefix, vid_prefix = _media_prefix(cfg, "image"), _media_prefix(cfg, "video")
    if any(not u.startswith(img_prefix) for u in images):
        raise ValidationError("Link ảnh không hợp lệ (phải upload qua Cloudinary của app).")
    if video and not video.startswith(vid_prefix):
        raise ValidationError("Link video không hợp lệ (phải upload qua Cloudinary của app).")

    by_id = {p.page_id: p for p in pages}
    ids = list(dict.fromkeys(data.page_ids))
    if not ids:
        raise ValidationError("Chọn ít nhất 1 fanpage.")
    if single_page and len(ids) != 1:
        raise ValidationError("Khi sửa bài chỉ chọn 1 fanpage.")
    if any(i not in by_id for i in ids):
        raise ValidationError("Fanpage không có hoặc đang ẩn (xem trang Fanpage).")
    lost = [by_id[i].name for i in ids if by_id[i].missing]
    if lost:
        raise ValidationError(f"Make không còn quyền đăng lên: {', '.join(lost)}. "
                              "Reauthorize kết nối Facebook trên Make rồi đồng bộ lại.")
    return message, images, video, [by_id[i] for i in ids]


# ---------- Hien thi ----------

def thumb_url(url: str | None, video: bool = False) -> str | None:
    """Anh thu nho qua Cloudinary transformation (video -> khung hinh JPG)."""
    if not url or "/upload/" not in url:
        return url
    head, tail = url.split("/upload/", 1)
    t = f"{head}/upload/c_fill,w_200,h_200,q_auto/{tail}"
    if video:
        t = t.rsplit(".", 1)[0] + ".jpg"
    return t


def post_to_dict(post: Post, tz) -> dict:
    return {
        "id": post.id,
        "message": post.message,
        "images": list(post.images),
        "video_url": post.video_url,
        "media_type": post.media_type,
        "page_id": post.page_id,
        "page_name": post.page_name,
        "scheduled_at": post.scheduled_at.astimezone(tz).isoformat(),
        "status": post.status,
        "error": post.error,
        "source": "web" if post.chat_id == WEB_CHAT_ID else "telegram",
    }


def create_app(cfg: WebConfig | None = None, run_scheduler: bool | None = None) -> FastAPI:
    cfg = cfg or load_web_config()
    cloud_name, cloud_key, cloud_secret = cloudinary_credentials(cfg.cloudinary_url)
    db = Storage(cfg.db_target)
    db.seed_fanpages(cfg.fanpages)
    scheduler_on = cfg.run_scheduler if run_scheduler is None else run_scheduler
    tz = cfg.timezone

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if scheduler_on:
            task = asyncio.create_task(_scheduler_loop(app))
            log.info("Bo lap lich dang chay (moi %ss).", cfg.check_interval_seconds)
        else:
            log.warning("WEB_RUN_SCHEDULER=false: web khong tu dang bai.")
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.cfg, app.state.db, app.state.wake = cfg, db, asyncio.Event()
    app.state.limiter = LoginLimiter()
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

    def local(dt: datetime | None, fmt: str = "%d/%m/%Y %H:%M") -> str:
        return dt.astimezone(tz).strftime(fmt) if dt else ""

    templates.env.filters["local"] = local
    templates.env.globals.update(thumb_url=thumb_url, STATUS_LABEL=STATUS_LABEL)

    def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
        all_pages = db.list_fanpages()
        ctx.setdefault("fanpages", [p for p in all_pages if p.enabled])
        ctx.setdefault("all_fanpages", all_pages)
        ctx["csrf_token"] = request.session.get("csrf", "")
        ctx["logged_in"] = bool(request.session.get("user"))
        return templates.TemplateResponse(request, name, ctx, status_code=status_code)

    # Middleware dang ky SAU se chay TRUOC: SessionMiddleware (ben duoi) bao ngoai auth.
    @app.middleware("http")
    async def auth_and_csrf(request: Request, call_next):
        path = request.url.path
        public = path in ("/login", "/healthz") or path.startswith("/static/")
        if not public and not request.session.get("user"):
            if path.startswith(("/api/", "/partials/")) or request.headers.get("hx-request"):
                return JSONResponse({"detail": "Chưa đăng nhập"}, status_code=401,
                                    headers={"HX-Redirect": "/login"})
            return RedirectResponse("/login", status_code=303)
        if not public and request.method not in ("GET", "HEAD", "OPTIONS"):
            sent = request.headers.get("x-csrf-token", "")
            if not hmac.compare_digest(sent, request.session.get("csrf", "")):
                return JSONResponse({"detail": "Phiên không hợp lệ, hãy tải lại trang."}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    app.add_middleware(SessionMiddleware, secret_key=cfg.session_secret, session_cookie="fp_session",
                       max_age=7 * 24 * 3600, same_site="lax", https_only=cfg.cookie_secure)
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

    def changed(payload: dict, status_code: int = 200) -> JSONResponse:
        # HTMX nghe su kien nay de tai lai danh sach.
        return JSONResponse(payload, status_code=status_code, headers={"HX-Trigger": "postsChanged"})

    def get_or_404(post_id: int) -> Post:
        post = db.get(post_id)
        if not post:
            raise HTTPException(404, "Không tìm thấy bài")
        return post

    def enabled_pages() -> list[Page]:
        return db.list_fanpages(enabled_only=True)

    def page_dict(p: Page) -> dict:
        return {"page_id": p.page_id, "name": p.name, "fb_name": p.fb_name, "alias": p.alias,
                "enabled": p.enabled, "source": p.source, "missing": p.missing,
                "make_account_id": p.make_account_id, "make_account_name": p.make_account_name,
                "synced_at": p.synced_at.astimezone(tz).isoformat() if p.synced_at else None}

    def account_dict(a: MakeAccount) -> dict:
        return {"id": a.id, "name": a.name, "webhook": mask_url(a.webhook_url),
                "has_api_key": bool(a.api_key), "page_count": a.page_count}

    def check_account(account_id: int | None) -> None:
        if account_id is not None and not db.get_account(account_id):
            raise ValidationError("Tài khoản Make không tồn tại.")

    def form_ctx() -> dict:
        return {"cloud_name": cloud_name, "max_video_mb": cfg.max_video_mb,
                "video_enabled": cfg.video_enabled, "max_photos": MAX_PHOTOS, "max_message": MAX_MESSAGE,
                "now_local": datetime.now(tz).strftime("%Y-%m-%dT%H:%M")}

    @app.exception_handler(ValidationError)
    async def _validation(_: Request, exc: ValidationError):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    # ----- Trang -----

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        if request.session.get("user"):
            return RedirectResponse("/", status_code=303)
        return render(request, "login.html")

    @app.post("/login")
    async def login(request: Request):
        form = await request.form()
        key = _client_ip(request)
        limiter: LoginLimiter = app.state.limiter
        if limiter.blocked(key):
            return render(request, "login.html", 429, error="Sai quá nhiều lần. Thử lại sau 15 phút.")
        if not _check_login(cfg, str(form.get("username", "")), str(form.get("password", ""))):
            limiter.fail(key)
            await asyncio.sleep(0.3)
            return render(request, "login.html", 401, error="Sai tài khoản hoặc mật khẩu.")
        limiter.reset(key)
        request.session.clear()
        request.session.update(user=cfg.admin_username, csrf=secrets.token_urlsafe(32))
        return RedirectResponse("/", status_code=303)

    @app.post("/logout")
    async def logout(request: Request):
        request.session.clear()
        return Response(status_code=204, headers={"HX-Redirect": "/login"})

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request, tab: str = "pending", page_id: str = ""):
        if tab not in TABS:
            tab = "pending"
        return render(request, "posts.html", tab=tab, tabs=TABS, page_id=page_id)

    @app.get("/partials/posts", response_class=HTMLResponse)
    async def posts_partial(request: Request, tab: str = "pending", page_id: str = ""):
        _, statuses, newest_first = TABS.get(tab, TABS["pending"])
        posts = db.list_posts(statuses, page_id or None, newest_first=newest_first)
        return render(request, "_posts_list.html", posts=posts, tab=tab)

    @app.get("/posts/new", response_class=HTMLResponse)
    async def new_post(request: Request, from_id: int | None = None):
        src = db.get(from_id) if from_id else None
        return render(request, "form.html", post=src, edit=False,
                      page_ids=[src.page_id] if src and src.page_id else [], scheduled_local="",
                      **form_ctx())

    @app.get("/posts/{post_id}/edit", response_class=HTMLResponse)
    async def edit_post(request: Request, post_id: int):
        post = get_or_404(post_id)
        if post.status != PENDING:
            return RedirectResponse("/", status_code=303)
        return render(request, "form.html", post=post, edit=True, page_ids=[post.page_id],
                      scheduled_local=local(post.scheduled_at, "%Y-%m-%dT%H:%M"), **form_ctx())

    @app.get("/calendar", response_class=HTMLResponse)
    async def calendar_page(request: Request, month: str = "", page_id: str = ""):
        today = datetime.now(tz).date()
        try:
            first = date.fromisoformat(f"{month}-01") if month else today.replace(day=1)
        except ValueError:
            first = today.replace(day=1)
        days_in = _calendar.monthrange(first.year, first.month)[1]
        start = datetime(first.year, first.month, 1, tzinfo=tz)
        end = start + timedelta(days=days_in)
        by_day: dict[int, list[Post]] = {}
        for p in db.list_between(start, end, page_id or None):
            by_day.setdefault(p.scheduled_at.astimezone(tz).day, []).append(p)
        weeks = _calendar.Calendar(firstweekday=0).monthdayscalendar(first.year, first.month)
        return render(request, "calendar.html", weeks=weeks, by_day=by_day, first=first, today=today,
                      prev_m=(first - timedelta(days=1)).strftime("%Y-%m"),
                      next_m=(first + timedelta(days=days_in)).strftime("%Y-%m"), page_id=page_id)

    @app.get("/collage", response_class=HTMLResponse)
    async def collage_page(request: Request):
        return render(request, "collage.html")

    report_cache: dict = {"at": 0.0, "data": None}
    REPORT_TTL = 300  # giay; tranh goi Facebook moi lan tai trang

    @app.get("/reports", response_class=HTMLResponse)
    async def reports_page(request: Request, refresh: bool = False):
        reports, fetched_at = [], None
        if cfg.fb_page_tokens:
            if refresh or not report_cache["data"] or time.monotonic() - report_cache["at"] > REPORT_TTL:
                report_cache["data"] = (await fetch_reports(cfg.fb_page_tokens), datetime.now(timezone.utc))
                report_cache["at"] = time.monotonic()
            reports, fetched_at = report_cache["data"]
        return render(request, "reports.html", reports=reports, fetched_at=fetched_at,
                      has_tokens=bool(cfg.fb_page_tokens), fmt_num=fmt_num, short_text=short_text)

    # ----- API -----

    @app.get("/fanpages", response_class=HTMLResponse)
    async def fanpages_page(request: Request):
        return render(request, "fanpages.html", pages=db.list_fanpages(), accounts=db.list_accounts(),
                      mask_url=mask_url, has_default_webhook=bool(cfg.make_webhook_url),
                      sync_enabled=bool(cfg.make_pages_webhook_url))

    @app.get("/api/fanpages")
    async def api_fanpages(all: bool = False):
        return [page_dict(p) for p in (db.list_fanpages() if all else enabled_pages())]

    @app.post("/api/fanpages/sync")
    async def api_fanpages_sync():
        if not cfg.make_pages_webhook_url:
            raise ValidationError("Chưa cấu hình MAKE_PAGES_WEBHOOK_URL (scenario lấy fanpage trên Make).")
        try:
            pages = await fetch_pages(cfg.make_pages_webhook_url, cfg.make_api_key)
        except PublishError as exc:
            raise ValidationError(str(exc)) from exc
        if not pages:  # khong danh dau "mat quyen" hang loat vi 1 lan tra ve rong
            raise ValidationError("Make trả về 0 fanpage. Kiểm tra kết nối Facebook trên Make.")
        return {**db.sync_fanpages(pages), "pages": [page_dict(p) for p in db.list_fanpages()]}

    @app.post("/api/fanpages")
    async def api_fanpages_add(body: FanpageIn):
        pid, name = body.page_id.strip(), body.name.strip()
        if not pid.isdigit() or not name:
            raise ValidationError("Cần Page ID (chỉ gồm số) và tên fanpage.")
        check_account(body.make_account_id)
        if not db.add_fanpage(pid, name, make_account_id=body.make_account_id):
            raise HTTPException(409, "Fanpage này đã có.")
        return page_dict(db.get_fanpage(pid))

    @app.patch("/api/fanpages/{page_id}")
    async def api_fanpages_update(page_id: str, body: FanpagePatch):
        if body.alias is not None and len(body.alias) > 100:
            raise ValidationError("Tên tối đa 100 ký tự.")
        extra = {}
        if "make_account_id" in body.model_fields_set:
            check_account(body.make_account_id)
            extra["make_account_id"] = body.make_account_id
        if not db.update_fanpage(page_id, alias=body.alias, enabled=body.enabled, **extra):
            raise HTTPException(404, "Không tìm thấy fanpage")
        return page_dict(db.get_fanpage(page_id))

    @app.get("/api/make-accounts")
    async def api_accounts():
        return [account_dict(a) for a in db.list_accounts()]

    @app.post("/api/make-accounts")
    async def api_accounts_add(body: MakeAccountIn):
        name = body.name.strip()
        if not name or len(name) > 100:
            raise ValidationError("Cần tên tài khoản Make (tối đa 100 ký tự).")
        new_id = db.add_account(name, validate_webhook_url(body.webhook_url),
                                (body.api_key or "").strip() or None)
        return JSONResponse(account_dict(db.get_account(new_id)), status_code=201)

    @app.patch("/api/make-accounts/{account_id}")
    async def api_accounts_update(account_id: int, body: MakeAccountPatch):
        fields: dict = {}
        if body.name is not None:
            if not body.name.strip() or len(body.name) > 100:
                raise ValidationError("Cần tên tài khoản Make (tối đa 100 ký tự).")
            fields["name"] = body.name.strip()
        if body.webhook_url is not None:
            fields["webhook_url"] = validate_webhook_url(body.webhook_url)
        if "api_key" in body.model_fields_set:
            fields["api_key"] = (body.api_key or "").strip() or None
        if not db.update_account(account_id, **fields):
            raise HTTPException(404, "Không tìm thấy tài khoản Make")
        return account_dict(db.get_account(account_id))

    @app.delete("/api/make-accounts/{account_id}")
    async def api_accounts_delete(account_id: int):
        if not db.delete_account(account_id):
            raise HTTPException(404, "Không tìm thấy tài khoản Make")
        return {"id": account_id}

    @app.post("/api/cloudinary/sign")
    async def api_sign(body: SignIn):
        if body.resource_type not in ("image", "video"):
            raise ValidationError("resource_type phải là image hoặc video.")
        if body.resource_type == "video" and not cfg.video_enabled:
            raise ValidationError("Đăng video chưa được bật (VIDEO_ENABLED).")
        params: dict = {"timestamp": int(time.time()), "folder": cfg.upload_folder}
        if body.resource_type == "image":
            params["format"] = "jpg"  # ep JPG: Facebook nhan on dinh nhat (ke ca anh HEIC/PNG)
        return {"params": params, "signature": sign_upload(params, cloud_secret), "api_key": cloud_key,
                "upload_url": f"https://api.cloudinary.com/v1_1/{cloud_name}/{body.resource_type}/upload"}

    @app.get("/api/posts")
    async def api_list(status: str = "pending", page_id: str = ""):
        _, statuses, newest_first = TABS.get(status, TABS["pending"])
        return [post_to_dict(p, tz) for p in db.list_posts(statuses, page_id or None, newest_first)]

    @app.post("/api/posts")
    async def api_create(body: PostIn):
        message, images, video, pages = validate_post(cfg, body, enabled_pages())
        when = parse_local_time(body.scheduled_at, body.post_now, tz)
        ids = [db.add(WEB_CHAT_ID, message, None, when, page_id=p.page_id, page_name=p.name,
                      images=images, video_url=video) for p in pages]
        if body.post_now:
            app.state.wake.set()
        return changed({"ids": ids}, 201)

    @app.get("/api/posts/{post_id}")
    async def api_get(post_id: int):
        return post_to_dict(get_or_404(post_id), tz)

    @app.patch("/api/posts/{post_id}")
    async def api_update(post_id: int, body: PostIn):
        get_or_404(post_id)
        message, images, video, pages = validate_post(cfg, body, enabled_pages(), single_page=True)
        when = parse_local_time(body.scheduled_at, body.post_now, tz)
        if not db.update_pending(post_id, message, images, video, when, pages[0].page_id, pages[0].name):
            raise HTTPException(409, "Chỉ sửa được bài đang chờ đăng.")
        if body.post_now:
            app.state.wake.set()
        return changed({"id": post_id})

    @app.delete("/api/posts/{post_id}")
    async def api_cancel(post_id: int):
        get_or_404(post_id)
        if not db.cancel_any(post_id):
            raise HTTPException(409, "Chỉ hủy được bài đang chờ đăng.")
        return changed({"id": post_id})

    @app.post("/api/posts/{post_id}/retry")
    async def api_retry(post_id: int, body: TimeIn | None = None):
        body = body or TimeIn(post_now=True)
        get_or_404(post_id)
        when = parse_local_time(body.scheduled_at, body.post_now, tz)
        if not db.retry(post_id, when):
            raise HTTPException(409, "Chỉ đăng lại được bài bị lỗi.")
        if body.post_now:
            app.state.wake.set()
        return changed({"id": post_id})

    @app.post("/api/posts/{post_id}/duplicate")
    async def api_duplicate(post_id: int, body: TimeIn):
        src = get_or_404(post_id)
        data = PostIn(message=src.message, images=list(src.images), video_url=src.video_url,
                      page_ids=[src.page_id] if src.page_id else [])
        message, images, video, pages = validate_post(cfg, data, enabled_pages())
        when = parse_local_time(body.scheduled_at, body.post_now, tz)
        new_id = db.add(WEB_CHAT_ID, message, None, when, page_id=pages[0].page_id,
                        page_name=pages[0].name, images=images, video_url=video)
        if body.post_now:
            app.state.wake.set()
        return changed({"id": new_id}, 201)

    return app


def __getattr__(name: str):
    # `uvicorn app:app`: chi doc .env khi can, de test import module ma khong can .env.
    if name == "app":
        logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
        instance = create_app()
        globals()["app"] = instance
        return instance
    raise AttributeError(name)
