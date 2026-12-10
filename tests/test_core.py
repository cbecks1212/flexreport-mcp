"""core.py plumbing every tool goes through: `_send`, `_ok` and `compact_output`."""

import json
from types import SimpleNamespace

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import TextContent

import core
from core import _ok, _send, compact_output

pytestmark = pytest.mark.anyio

BEARER = "Bearer test-token"


def ctx(authorization: str | None = BEARER):
    """A stand-in for the MCP Context: `_send` reads only ctx.request_context.request.headers."""
    headers = httpx.Headers({"authorization": authorization} if authorization else {})
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers=headers)))


async def test_send_forwards_bearer_and_returns_json(backend):
    backend.handler = lambda r: httpx.Response(200, json={"ok": True})
    assert await _send(ctx(), "GET", "/thing", params={"a": "1"}) == {"ok": True}
    (request,) = backend.requests
    assert request.headers["authorization"] == BEARER
    assert request.url.path == "/thing"
    assert request.url.params["a"] == "1"


async def test_send_without_bearer_never_calls_backend(backend):
    result = await _send(ctx(None), "GET", "/thing")
    assert "Not authenticated" in result["error"]
    assert backend.requests == []


async def test_send_without_bearer_when_auth_optional(backend):
    await _send(ctx(None), "GET", "/public", require_auth=False)
    (request,) = backend.requests
    assert "authorization" not in request.headers


async def test_send_401_tells_client_to_reauth(backend):
    backend.handler = lambda r: httpx.Response(401, json={"detail": "expired"})
    result = await _send(ctx(), "GET", "/thing")
    assert "401" in result["error"] and "OAuth" in result["error"]
    assert result["detail"] == {"detail": "expired"}


async def test_send_error_with_text_body(backend):
    backend.handler = lambda r: httpx.Response(502, text="Bad Gateway")
    assert await _send(ctx(), "GET", "/thing") == {"error": "Backend returned HTTP 502", "detail": "Bad Gateway"}


async def test_send_non_json_success(backend):
    backend.handler = lambda r: httpx.Response(200, text="<html>")
    result = await _send(ctx(), "GET", "/thing")
    assert result["error"] == "Backend returned a non-JSON response"


async def test_send_raw_returns_bytes(backend):
    backend.handler = lambda r: httpx.Response(200, content=b"%PDF-1.7")
    assert await _send(ctx(), "GET", "/file.pdf", raw=True) == b"%PDF-1.7"


async def test_send_transport_failure_is_an_error_not_a_raise(backend):
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    backend.handler = boom
    assert "Request to backend failed" in (await _send(ctx(), "GET", "/thing"))["error"]


async def test_send_refuses_oversized_body(backend):
    """A response past the cap is abandoned, not buffered (OOM outages 2026-09-10 and 10-20)."""
    backend.handler = lambda r: httpx.Response(200, content=b"x" * 5000)
    result = await _send(ctx(), "GET", "/big", max_bytes=1000)
    assert result["error"].startswith("Result too large")
    assert result["detail"]["too_large_bytes"] > 1000
    assert result["detail"]["limit_bytes"] == 1000
    assert core._too_large(result) == result["detail"]["too_large_bytes"]


async def test_send_default_cap_is_set():
    assert 0 < core.MAX_RESPONSE_BYTES <= 64_000_000


def test_ok_raises_send_errors():
    with pytest.raises(ToolError, match="Backend returned HTTP 500: boom"):
        _ok({"error": "Backend returned HTTP 500", "detail": "boom"})
    with pytest.raises(ToolError, match='"code": 1'):
        _ok({"error": "x", "detail": {"code": 1}})


def test_ok_passes_data_through():
    assert _ok({"rows": []}) == {"rows": []}
    # a payload that merely carries an "error" field alongside data is not an error
    payload = {"error": None, "rows": [1]}
    assert _ok(payload) is payload


async def test_compact_output_drops_indentation():
    @compact_output
    async def tool():
        return {"a": [1, 2], "b": {"c": "d"}}

    result = await tool()
    assert isinstance(result, TextContent)
    assert result.text == '{"a":[1,2],"b":{"c":"d"}}'
    assert json.loads(result.text) == {"a": [1, 2], "b": {"c": "d"}}


async def test_compact_output_passes_strings_through():
    @compact_output
    async def tool():
        return "plain"

    assert await tool() == "plain"
