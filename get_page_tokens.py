"""Lay Page Access Token KHONG HET HAN cho FB_PAGE_TOKENS (bao cao fanpage).

Cach dung (xem README, muc "Bao cao fanpage"):
  .venv\\Scripts\\python get_page_tokens.py              # tat ca fanpage
  .venv\\Scripts\\python get_page_tokens.py 15648... 1306...  # chi cac Page ID nay

Can: FB_APP_ID, FB_APP_SECRET (trong .env hoac nhap khi chay) va User Token ngan han
lay tu Graph API Explorer voi quyen pages_show_list, pages_read_engagement, read_insights.
"""
from __future__ import annotations

import getpass
import os
import sys

import httpx
from dotenv import load_dotenv

from insights import GRAPH_URL


def _ask(name: str, secret: bool = False) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    prompt = f"{name}: "
    return (getpass.getpass(prompt) if secret else input(prompt)).strip()


def _check(resp: httpx.Response, step: str) -> dict:
    data = resp.json()
    if resp.status_code >= 400 or "error" in data:
        msg = data.get("error", {}).get("message", resp.text[:200])
        raise SystemExit(f"Lỗi khi {step}: {msg}")
    return data


def main(wanted: list[str]) -> None:
    load_dotenv()
    app_id = _ask("FB_APP_ID")
    app_secret = _ask("FB_APP_SECRET", secret=True)
    short_token = getpass.getpass("User Token (dán từ Graph API Explorer, sẽ không hiện ra): ").strip()
    if not (app_id and app_secret and short_token):
        raise SystemExit("Thiếu App ID, App Secret hoặc User Token.")

    with httpx.Client(timeout=30) as client:
        long_user = _check(client.get(f"{GRAPH_URL}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": app_id,
            "client_secret": app_secret, "fb_exchange_token": short_token,
        }), "đổi sang token dài hạn")["access_token"]

        pages, url = [], f"{GRAPH_URL}/me/accounts"
        params = {"fields": "id,name,access_token", "limit": 100, "access_token": long_user}
        while url:
            data = _check(client.get(url, params=params), "lấy danh sách fanpage")
            pages += data.get("data", [])
            url, params = data.get("paging", {}).get("next"), None

    if wanted:
        pages = [p for p in pages if p["id"] in wanted]
        missing = set(wanted) - {p["id"] for p in pages}
        if missing:
            print(f"⚠️ Token không thấy các page: {', '.join(sorted(missing))} "
                  "(chưa tick page đó khi cấp quyền trong Graph API Explorer?)")
    if not pages:
        raise SystemExit("Không có fanpage nào. Kiểm tra lại quyền pages_show_list và các page đã tick.")

    print("\nFanpage tìm thấy:")
    for p in pages:
        print(f"  {p['id']}  {p['name']}")
    line = ";".join(f"{p['id']}={p['access_token']}" for p in pages)
    print("\nDán dòng sau vào file .env (và biến môi trường trên Coolify). GIỮ BÍ MẬT:\n")
    print(f"FB_PAGE_TOKENS={line}")


if __name__ == "__main__":
    main(sys.argv[1:])
