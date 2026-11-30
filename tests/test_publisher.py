import asyncio
import json

import httpx
import pytest

import publisher


@pytest.fixture
def captured(monkeypatch):
    seen = {}

    def handler(request):
        seen["json"] = json.loads(request.content.decode("utf-8"))
        seen["headers"] = request.headers
        return httpx.Response(200, text="Accepted")

    real = httpx.AsyncClient
    monkeypatch.setattr(publisher.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return seen


def test_payload_multiple_photos_in_order(captured):
    asyncio.run(publisher.send_to_make("https://hook", "Xin chào 🚀", ["u1", "u2", "u3"], page_id="42"))
    assert captured["json"] == {
        "message": "Xin chào 🚀",
        "image_url": "u1",
        "photos": [{"type": "url", "url": "u1"}, {"type": "url", "url": "u2"}, {"type": "url", "url": "u3"}],
        "page_id": "42",
    }


def test_payload_text_only_has_no_image_fields(captured):
    asyncio.run(publisher.send_to_make("https://hook", "chữ", (), api_key="k"))
    assert captured["json"] == {"message": "chữ"}
    assert captured["headers"]["x-make-apikey"] == "k"


def test_payload_single_string_still_supported(captured):
    asyncio.run(publisher.send_to_make("https://hook", "a", "u1"))
    assert captured["json"]["photos"] == [{"type": "url", "url": "u1"}]


def test_http_error_raises(monkeypatch):
    real = httpx.AsyncClient
    monkeypatch.setattr(publisher.httpx, "AsyncClient", lambda **kw: real(
        transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom")), **kw))
    with pytest.raises(publisher.PublishError):
        asyncio.run(publisher.send_to_make("https://hook", "a", None))
