"""Upload anh len Cloudinary va gui bai sang webhook Make."""
from __future__ import annotations

import asyncio
import io
import json
from urllib.parse import unquote, urlparse

import cloudinary
import cloudinary.uploader
import httpx


class PublishError(RuntimeError):
    pass


MAX_PHOTOS = 10


def cloudinary_credentials(cloudinary_url: str) -> tuple[str, str, str]:
    """cloudinary://<api_key>:<api_secret>@<cloud_name> -> (cloud_name, api_key, api_secret)."""
    parsed = urlparse(cloudinary_url.strip())
    if parsed.scheme != "cloudinary" or not (parsed.hostname and parsed.username and parsed.password):
        raise SystemExit("Cấu hình Cloudinary không hợp lệ (cần cloud name, API key, API secret).")
    # giu nguyen chu hoa/thuong cua cloud name
    return parsed.netloc.rsplit("@", 1)[1], unquote(parsed.username), unquote(parsed.password)


def configure_cloudinary(cloudinary_url: str) -> None:
    """Nap cau hinh Cloudinary.

    Luu y: cloudinary.config(cloudinary_url=...) KHONG tu tach chuoi nay,
    nen phai tach ra roi truyen tung gia tri.
    """
    cloud_name, api_key, api_secret = cloudinary_credentials(cloudinary_url)
    cloudinary.config(cloud_name=cloud_name, api_key=api_key, api_secret=api_secret, secure=True)


def sign_upload(params: dict, api_secret: str) -> str:
    """Chu ky cho upload truc tiep tu trinh duyet (signed upload). Secret khong roi server."""
    import cloudinary.utils

    return cloudinary.utils.api_sign_request(params, api_secret)


async def upload_image(data: bytes, folder: str = "fanpage") -> str:
    """Upload anh, tra ve link https cong khai (secure_url), da ep sang JPG."""

    def _upload() -> dict:
        return cloudinary.uploader.upload(
            io.BytesIO(data),
            folder=folder,
            resource_type="image",
            format="jpg",
        )

    try:
        result = await asyncio.to_thread(_upload)
    except Exception as exc:  # cloudinary nem nhieu loai loi khac nhau
        raise PublishError(f"Upload ảnh lên Cloudinary thất bại: {exc}") from exc
    url = result.get("secure_url")
    if not url:
        raise PublishError("Cloudinary không trả về secure_url.")
    return url


async def send_to_make(
    webhook_url: str,
    message: str,
    images: list[str] | tuple[str, ...] | str | None,
    api_key: str | None = None,
    timeout: float = 30.0,
    page_id: str | None = None,
    video_url: str | None = None,
) -> None:
    """Gui bai sang Make. Make tra 'Accepted' la da nhan, chua chac Facebook da dang.

    - image_url: anh dau tien (Router tren Make dung truong nay de chon nhanh "Co anh").
    - photos: tat ca anh theo thu tu, dung dinh dang o Photos cua module
      "Create a Post with Photos": [{"type": "url", "url": ...}, ...].
    - video_url: bai video (nhanh "Co video"), khong kem image_url/photos.

    Kiem tra truoc khi gui: request rong/sai se lam Make tu TAT scenario.
    """
    payload = build_payload(message, images, page_id=page_id, video_url=video_url)
    headers = {"x-make-apikey": api_key} if api_key else {}

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(webhook_url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise PublishError(f"Không gọi được webhook Make: {exc}") from exc

    if resp.status_code >= 400:
        raise PublishError(f"Make trả lỗi {resp.status_code}: {resp.text[:200]}")


NO_WEBHOOK_ERROR = ("Fanpage chưa gán tài khoản Make và chưa có MAKE_WEBHOOK_URL mặc định. "
                    "Vào trang Fanpage, chọn tài khoản Make cho page này.")


def resolve_webhook(db, page_id: str | None, default_url: str | None,
                    default_key: str | None) -> tuple[str, str | None]:
    """Webhook gui bai cho 1 fanpage: tai khoan Make duoc gan > webhook mac dinh.

    Nem PublishError neu khong co webhook nao (khong doan bua sang tai khoan khac).
    """
    account = db.account_for_page(page_id) if page_id else None
    if account:
        return account.webhook_url, account.api_key
    if default_url:
        return default_url, default_key
    raise PublishError(NO_WEBHOOK_ERROR)


def build_payload(
    message: str,
    images: list[str] | tuple[str, ...] | str | None,
    page_id: str | None = None,
    video_url: str | None = None,
) -> dict:
    """Tao JSON gui Make theo dung hop dong; nem PublishError neu bai khong hop le."""
    urls = [images] if isinstance(images, str) else [u for u in (images or []) if u]
    message = message or ""
    if urls and video_url:
        raise PublishError("Không được gộp ảnh và video trong cùng 1 bài.")
    if len(urls) > MAX_PHOTOS:
        raise PublishError(f"Tối đa {MAX_PHOTOS} ảnh mỗi bài.")
    if not urls and not video_url and not message.strip():
        raise PublishError("Bài trống: cần nội dung hoặc ảnh/video.")

    payload: dict = {"message": message}
    if urls:  # bo han cac truong anh khi khong co anh
        payload["image_url"] = urls[0]
        payload["photos"] = [{"type": "url", "url": u} for u in urls]
    if video_url:
        payload["video_url"] = video_url
    if page_id:
        payload["page_id"] = page_id
    return payload


async def fetch_pages(webhook_url: str, api_key: str | None = None, timeout: float = 40.0) -> list[tuple[str, str]]:
    """Hoi scenario "Lay danh sach fanpage" tren Make, tra ve [(page_id, ten), ...].

    Scenario: Webhook -> Facebook Pages "Make an API Call" (GET /me/accounts) -> Webhook Response.
    """
    headers = {"x-make-apikey": api_key} if api_key else {}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(webhook_url, json={"action": "list_pages"}, headers=headers)
    except httpx.HTTPError as exc:
        raise PublishError(f"Không gọi được webhook lấy fanpage: {exc}") from exc
    if resp.status_code >= 400:
        raise PublishError(f"Make trả lỗi {resp.status_code}: {resp.text[:200]}")
    return parse_pages(resp.text)


def _parse_lines(text: str) -> list[tuple[str, str]]:
    """Dinh dang tu Text aggregator tren Make: moi dong "page_id|ten"."""
    pages: list[tuple[str, str]] = []
    for line in text.splitlines():
        pid, sep, name = line.strip().partition("|")
        pid, name = pid.strip(), name.strip()
        if sep and pid.isdigit() and name and all(p != pid for p, _ in pages):
            pages.append((pid, name))
    return pages


def parse_pages(text: str) -> list[tuple[str, str]]:
    """Chap nhan dong "id|ten" (Text aggregator), mang [{id, name}], {"data": [...]} (nguyen van Graph API), {"pages"|"body": ...},
    ke ca khi bi boc thanh chuoi JSON."""
    if text.strip().lower() == "accepted":
        raise PublishError("Make chỉ trả “Accepted”: scenario lấy fanpage đang tắt "
                           "hoặc thiếu module Webhook Response.")
    try:
        data = json.loads(text)
    except ValueError:
        lines = _parse_lines(text)
        if lines:
            return lines
        raise PublishError(f"Make trả về không đúng định dạng: {text[:200]}") from None
    for _ in range(4):  # boc cac lop long nhau
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                break
        elif isinstance(data, dict):
            inner = next((data[k] for k in ("data", "pages", "body") if k in data), None)
            if inner is None:
                break
            data = inner
        else:
            break
    if not isinstance(data, list):
        raise PublishError("Không đọc được danh sách fanpage từ Make (cần mảng [{id, name}]).")
    pages: list[tuple[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        pid, name = str(item.get("id", "")).strip(), str(item.get("name", "")).strip()
        if pid.isdigit() and name and all(p != pid for p, _ in pages):
            pages.append((pid, name))
    return pages
