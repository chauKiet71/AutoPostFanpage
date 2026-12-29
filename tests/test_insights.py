import asyncio
from datetime import datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
import pytest

import insights
from bot import split_message
from config import parse_fb_tokens, parse_report_time

VN = ZoneInfo("Asia/Ho_Chi_Minh")


def reel(i, day):
    return {"id": f"r{i}", "description": f"Reel số {i} <b>", "created_time": f"2026-11-{day:02d}T02:00:00+0000",
            "permalink_url": f"/reel/{i}"}


def fake_graph(monkeypatch, routes, calls=None):
    """routes: {path: (status, json) | callable(params)}"""

    def handler(request: httpx.Request):
        path = urlparse(str(request.url)).path.split("/v23.0/", 1)[1]
        params = dict(request.url.params)
        if calls is not None:
            calls.append((path, params))
        route = routes.get(path)
        if callable(route):
            route = route(params)
        if route is None:
            return httpx.Response(404, json={"error": {"code": 803, "message": "not found"}})
        return httpx.Response(route[0], json=route[1])

    real = httpx.AsyncClient
    monkeypatch.setattr(insights.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def views(n):
    return (200, {"data": [{"name": "blue_reels_play_count", "values": [{"value": n}]}]})


def test_report_newest_five_reels_with_views(monkeypatch):
    calls = []
    reels = [reel(i, i) for i in (3, 7, 1, 6, 2, 5, 4)]  # 7 reel, thu tu lon xon
    routes = {
        "111": (200, {"name": "Kiet LEs", "followers_count": 12345, "fan_count": 10000}),
        "111/video_reels": (200, {"data": reels}),
    }
    for i in range(1, 8):
        routes[f"r{i}/video_insights"] = views(i * 100)
    fake_graph(monkeypatch, routes, calls)

    [rp] = asyncio.run(insights.fetch_reports({"111": "tok"}))

    assert rp.name == "Kiet LEs" and rp.followers == 12345 and rp.error is None
    assert [r.reel_id for r in rp.reels] == ["r7", "r6", "r5", "r4", "r3"]
    assert [r.views for r in rp.reels] == [700, 600, 500, 400, 300]
    assert rp.total_views == 2500
    assert rp.reels[0].url == "https://www.facebook.com/reel/7"
    assert all(p["access_token"] == "tok" for _, p in calls)
    listing = next(p for path, p in calls if path == "111/video_reels")
    assert listing["limit"] == "5"


def test_views_fall_back_to_next_metric(monkeypatch):
    def insights_route(params):
        if params["metric"] == "blue_reels_play_count":
            return (400, {"error": {"code": 100, "message": "invalid metric"}})
        return (200, {"data": [{"values": [{"value": 42}]}]})

    fake_graph(monkeypatch, {
        "1": (200, {"name": "P", "fan_count": 5}),
        "1/video_reels": (200, {"data": [reel(1, 1)]}),
        "r1/video_insights": insights_route,
    })
    [rp] = asyncio.run(insights.fetch_reports({"1": "t"}))
    assert rp.followers == 5  # khong co followers_count -> dung fan_count
    assert rp.reels[0].views == 42


def test_views_unknown_when_all_metrics_fail(monkeypatch):
    fake_graph(monkeypatch, {"1": (200, {"name": "P"}), "1/video_reels": (200, {"data": [reel(1, 1)]})})
    [rp] = asyncio.run(insights.fetch_reports({"1": "t"}))
    assert rp.reels[0].views is None and rp.total_views == 0


def test_expired_token_is_per_page_error(monkeypatch):
    fake_graph(monkeypatch, {
        "1": (400, {"error": {"code": 190, "message": "Session has expired"}}),
        "2": (200, {"name": "Ok page", "followers_count": 1}),
        "2/video_reels": (200, {"data": []}),
    })
    bad, ok = asyncio.run(insights.fetch_reports({"1": "old", "2": "t"}))
    assert "hết hạn" in bad.error
    assert ok.error is None and ok.reels == ()


def test_missing_permission_for_reels(monkeypatch):
    fake_graph(monkeypatch, {
        "1": (200, {"name": "P", "followers_count": 3}),
        "1/video_reels": (403, {"error": {"code": 10, "message": "requires read_insights"}}),
    })
    [rp] = asyncio.run(insights.fetch_reports({"1": "t"}))
    assert rp.followers == 3 and "thiếu quyền" in rp.reel_error


def test_network_error_does_not_leak_token(monkeypatch):
    def handler(request):
        raise httpx.ConnectError(f"boom {request.url}")

    real = httpx.AsyncClient
    monkeypatch.setattr(insights.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    [rp] = asyncio.run(insights.fetch_reports({"1": "SECRET"}))
    assert "SECRET" not in rp.error


def test_format_report_html_escapes_and_formats():
    rp = insights.PageReport("1", "A & B", 1234567, (
        insights.ReelStat("r1", "Reel <script>", datetime(2026, 12, 3, 2, tzinfo=ZoneInfo("UTC")), 1500,
                          "https://www.facebook.com/reel/1"),
        insights.ReelStat("r2", "", None, None, None),
    ))
    err = insights.PageReport("2", "2", None, error="Token hết hạn")
    text = insights.format_report_html([rp, err], VN, now=datetime(2026, 12, 4, 8, tzinfo=VN))
    assert "04/12/2026 08:00" in text
    assert "A &amp; B" in text and "1.234.567" in text
    assert "Reel &lt;script&gt;" in text and "<script>" not in text
    assert "03/12" in text and "<b>1.500</b> view" in text
    assert "(không mô tả) – <b>?</b> view" in text
    assert "⚠️ <b>2</b>: Token hết hạn" in text


def test_format_report_without_tokens():
    assert "FB_PAGE_TOKENS" in insights.format_report_html([], VN)


def test_split_message_keeps_pages_together():
    text = "header\n\n" + "\n\n".join("x" * 1500 for _ in range(5))
    chunks = split_message(text, limit=4000)
    assert all(len(c) <= 4000 for c in chunks)
    assert "\n\n".join(chunks) == text


def test_parse_fb_tokens():
    assert parse_fb_tokens(" 111=abc ; 222=d=e ;") == {"111": "abc", "222": "d=e"}
    assert parse_fb_tokens("") == {}
    with pytest.raises(SystemExit):
        parse_fb_tokens("abc=tok")
    with pytest.raises(SystemExit):
        parse_fb_tokens("111=")


def test_parse_report_time():
    assert parse_report_time("08:00").hour == 8
    assert parse_report_time("8h30").minute == 30
    assert parse_report_time("") is None
    with pytest.raises(SystemExit):
        parse_report_time("25:00")
