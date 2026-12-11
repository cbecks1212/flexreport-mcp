"""stream_quotes: bounded read of GET /quotes/stream (FR-042)."""

import json
from types import SimpleNamespace

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from tools.event_subscriptions import stream_quotes

pytestmark = pytest.mark.anyio


def ctx():
    headers = httpx.Headers({"authorization": "Bearer test-token"})
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers=headers)))


def _sse(*frames: tuple[str, object]) -> bytes:
    out = []
    for kind, data in frames:
        out.append(f"event: {kind}\ndata: {json.dumps(data)}\n\n")
    return "".join(out).encode()


async def test_sends_params_and_keeps_order_drops_keepalives(backend):
    body = _sse(
        ("snapshot", {"symbol": "AAPL", "price": 190.1, "delay_status": "real time"}),
        ("keepalive", {}),
        ("update", {"symbol": "AAPL", "price": 190.4, "delay_status": "real time"}),
        ("error", {"symbol": "NOPE", "message": "unknown symbol"}),
        ("keepalive", {}),
    )
    backend.handler = lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    result = await stream_quotes(ctx(), [" AAPL", "NOPE"], fields=["price", "change"], max_wait_seconds=5)

    (request,) = backend.requests
    assert request.url.path == "/quotes/stream"
    assert request.url.params["symbols"] == "AAPL,NOPE"
    assert request.url.params["fields"] == "price,change"
    assert request.headers["authorization"] == "Bearer test-token"
    assert [e["event"] for e in result["events"]] == ["snapshot", "update", "error"]
    assert result["events"][1]["price"] == 190.4
    assert result["keepalives"] == 2
    assert result["closed"] is None
    assert "cursor" not in result


async def test_stops_at_max_events(backend):
    body = _sse(*[("update", {"symbol": "AAPL", "price": float(i)}) for i in range(5)])
    backend.handler = lambda r: httpx.Response(200, content=body)
    result = await stream_quotes(ctx(), ["AAPL"], max_events=2, max_wait_seconds=5)
    assert len(result["events"]) == 2


async def test_429_returns_detail_and_retry_after(backend):
    backend.handler = lambda r: httpx.Response(
        429, headers={"retry-after": "20"}, json={"detail": "3 quote streams already open"}
    )
    with pytest.raises(ToolError) as e:
        await stream_quotes(ctx(), ["AAPL"], max_wait_seconds=5)
    text = str(e.value)
    assert "429" in text
    assert "Retry-After: 20" in text
    assert "3 quote streams already open" in text


async def test_503_returns_detail_and_retry_after(backend):
    backend.handler = lambda r: httpx.Response(
        503, headers={"retry-after": "30"}, json={"detail": "quote stream capacity reached"}
    )
    with pytest.raises(ToolError) as e:
        await stream_quotes(ctx(), ["AAPL"], max_wait_seconds=5)
    text = str(e.value)
    assert "503" in text
    assert "Retry-After: 30" in text
    assert "capacity reached" in text
