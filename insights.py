"""Lay so lieu fanpage tu Facebook Graph API: ten, so follow, luot xem 5 reel moi nhat.

Can Page Access Token cua tung fanpage (FB_PAGE_TOKENS), quyen:
pages_show_list, pages_read_engagement, read_insights. Lay token: python get_page_tokens.py
(Module Facebook Pages tren Make khong lay duoc danh sach reel va luot xem.)
"""
from __future__ import annotations

import asyncio
import html
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx

GRAPH_URL = "https://graph.facebook.com/v23.0"
REEL_LIMIT = 5
# Thu lan luot: Meta doi ten metric luot xem reel qua cac phien ban.
VIEW_METRICS = ("blue_reels_play_count", "fb_reels_total_plays", "post_video_views")


class InsightsError(RuntimeError):
    pass


@dataclass(frozen=True)
class ReelStat:
    reel_id: str
    description: str
    created: datetime | None
    views: int | None  # None = Facebook khong tra luot xem
    url: str | None


@dataclass(frozen=True)
class PageReport:
    page_id: str
    name: str
    followers: int | None
    reels: tuple[ReelStat, ...] = ()
    error: str | None = None  # loi rieng cua page nay (token sai, het han...)
    reel_error: str | None = None  # lay duoc page nhung khong lay duoc reel

    @property
    def total_views(self) -> int:
        return sum(r.views or 0 for r in self.reels)


def _graph_error(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error", {})
    except ValueError:
        return f"Facebook trả lỗi {resp.status_code}"
    code, msg = err.get("code"), err.get("message", "")
    if code == 190:
        return "Token hết hạn hoặc không hợp lệ, hãy lấy lại bằng get_page_tokens.py."
    if code in (10, 200) or (isinstance(code, int) and 200 <= code < 300):
        return f"Token thiếu quyền (cần read_insights, pages_read_engagement): {msg}"[:300]
    if code in (4, 17, 32, 613):
        return "Facebook đang giới hạn số lần gọi, thử lại sau ít phút."
    return f"Facebook trả lỗi {code}: {msg}"[:300]


async def _get(client: httpx.AsyncClient, path: str, token: str, **params) -> dict:
    try:
        resp = await client.get(f"{GRAPH_URL}/{path}", params={**params, "access_token": token})
    except httpx.HTTPError as exc:  # khong dua str(exc) vi URL co token
        raise InsightsError(f"Không gọi được Facebook: {exc.__class__.__name__}") from None
    if resp.status_code >= 400:
        raise InsightsError(_graph_error(resp))
    try:
        return resp.json()
    except ValueError:
        raise InsightsError("Facebook trả về dữ liệu không đọc được.") from None


def _parse_time(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:  # Graph API: 2026-12-01T09:00:00+0000
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None


def _metric_value(data: dict) -> int | None:
    for item in data.get("data") or []:
        for v in item.get("values") or []:
            value = v.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return int(value)
    return None


async def _reel_views(client: httpx.AsyncClient, reel_id: str, token: str) -> int | None:
    for metric in VIEW_METRICS:
        try:
            value = _metric_value(await _get(client, f"{reel_id}/video_insights", token, metric=metric))
        except InsightsError:
            continue
        if value is not None:
            return value
    return None


_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


async def fetch_page_report(page_id: str, token: str, client: httpx.AsyncClient,
                            reel_limit: int = REEL_LIMIT) -> PageReport:
    try:
        page = await _get(client, page_id, token, fields="name,followers_count,fan_count")
    except InsightsError as exc:
        return PageReport(page_id=page_id, name=page_id, followers=None, error=str(exc))
    followers = page.get("followers_count", page.get("fan_count"))
    name = page.get("name") or page_id

    try:  # /video_reels tra reel moi nhat truoc
        listing = await _get(client, f"{page_id}/video_reels", token,
                             fields="id,description,created_time,permalink_url", limit=reel_limit)
    except InsightsError as exc:
        return PageReport(page_id, name, followers, reel_error=str(exc))

    items = [r for r in listing.get("data") or [] if r.get("id")]
    items.sort(key=lambda r: _parse_time(r.get("created_time")) or _EPOCH, reverse=True)
    items = items[:reel_limit]
    views = await asyncio.gather(*(_reel_views(client, r["id"], token) for r in items))
    reels = []
    for r, v in zip(items, views):
        link = r.get("permalink_url")
        if link and link.startswith("/"):
            link = "https://www.facebook.com" + link
        reels.append(ReelStat(reel_id=r["id"], description=(r.get("description") or "").strip(),
                              created=_parse_time(r.get("created_time")), views=v, url=link))
    return PageReport(page_id, name, followers, tuple(reels))


async def fetch_reports(tokens: dict[str, str], timeout: float = 20.0,
                        reel_limit: int = REEL_LIMIT) -> list[PageReport]:
    """Lay so lieu tat ca fanpage co token (song song, loi page nay khong chan page khac)."""
    if not tokens:
        return []
    async with httpx.AsyncClient(timeout=timeout) as client:
        return list(await asyncio.gather(
            *(fetch_page_report(pid, tok, client, reel_limit) for pid, tok in tokens.items())))


# ---------- Dinh dang ----------

def fmt_num(n: int | None) -> str:
    return "?" if n is None else f"{n:,}".replace(",", ".")


def short_text(text: str, limit: int = 40) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def format_report_html(reports: list[PageReport], tz: ZoneInfo, now: datetime | None = None) -> str:
    """Tin nhan Telegram (parse_mode HTML)."""
    now = now or datetime.now(tz)
    lines = [f"📊 <b>Báo cáo fanpage</b> – {now.astimezone(tz):%d/%m/%Y %H:%M}"]
    if not reports:
        lines.append("\nChưa có fanpage nào có token (FB_PAGE_TOKENS).")
    for rp in reports:
        lines.append("")
        if rp.error:
            lines.append(f"⚠️ <b>{html.escape(rp.name)}</b>: {html.escape(rp.error)}")
            continue
        lines.append(f"📄 <b>{html.escape(rp.name)}</b>")
        lines.append(f"👥 Follow: <b>{fmt_num(rp.followers)}</b>")
        if rp.reel_error:
            lines.append(f"🎬 Không lấy được reel: {html.escape(rp.reel_error)}")
            continue
        if not rp.reels:
            lines.append("🎬 Chưa có reel nào.")
            continue
        lines.append(f"🎬 {len(rp.reels)} reel mới nhất (tổng {fmt_num(rp.total_views)} lượt xem):")
        for i, r in enumerate(rp.reels, 1):
            day = r.created.astimezone(tz).strftime("%d/%m") if r.created else "?"
            label = html.escape(short_text(r.description) or "(không mô tả)")
            if r.url:
                label = f'<a href="{html.escape(r.url, quote=True)}">{label}</a>'
            lines.append(f"{i}. {day} · {label} – <b>{fmt_num(r.views)}</b> view")
    return "\n".join(lines)
