"""Upload anh len Cloudinary va gui bai sang webhook Make."""
from __future__ import annotations

import asyncio
import io
from urllib.parse import unquote, urlparse

import cloudinary
import cloudinary.uploader
import httpx


class PublishError(RuntimeError):
    pass


def configure_cloudinary(cloudinary_url: str) -> None:
    """Nap cau hinh tu chuoi cloudinary://<api_key>:<api_secret>@<cloud_name>.

    Luu y: cloudinary.config(cloudinary_url=...) KHONG tu tach chuoi nay,
    nen phai tach ra roi truyen tung gia tri.
    """
    parsed = urlparse(cloudinary_url.strip())
    if parsed.scheme != "cloudinary" or not (parsed.hostname and parsed.username and parsed.password):
        raise SystemExit("Cấu hình Cloudinary không hợp lệ (cần cloud name, API key, API secret).")
    cloudinary.config(
        cloud_name=parsed.netloc.rsplit("@", 1)[1],  # giu nguyen chu hoa/thuong
        api_key=unquote(parsed.username),
        api_secret=unquote(parsed.password),
        secure=True,
    )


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
) -> None:
    """Gui bai sang Make. Make tra 'Accepted' la da nhan, chua chac Facebook da dang.

    - image_url: anh dau tien (Router tren Make dung truong nay de chon nhanh "Co anh").
    - photos: tat ca anh theo thu tu, dung dinh dang o Photos cua module
      "Create a Post with Photos": [{"type": "url", "url": ...}, ...].
    """
    urls = [images] if isinstance(images, str) else [u for u in (images or []) if u]
    payload: dict = {"message": message}
    if urls:  # bo han cac truong anh khi khong co anh
        payload["image_url"] = urls[0]
        payload["photos"] = [{"type": "url", "url": u} for u in urls]
    if page_id:
        payload["page_id"] = page_id
    headers = {"x-make-apikey": api_key} if api_key else {}

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(webhook_url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise PublishError(f"Không gọi được webhook Make: {exc}") from exc

    if resp.status_code >= 400:
        raise PublishError(f"Make trả lỗi {resp.status_code}: {resp.text[:200]}")
