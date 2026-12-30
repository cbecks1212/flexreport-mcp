"""get_plan_usage: wraps GET /get-user-plan and passes the backend's figures through."""

from types import SimpleNamespace

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from core import CHATGPT_HIDDEN_TOOLS
from tools.utility import get_plan_usage

pytestmark = pytest.mark.anyio

BEARER = "Bearer test-token"


def ctx(authorization: str | None = BEARER):
    headers = httpx.Headers({"authorization": authorization} if authorization else {})
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers=headers)))


async def test_limited_plan_passes_fields_through(backend):
    plan = {"plan": "pro", "is_active": True, "used": 42, "limit": 1000, "remaining": 958, "period": "monthly"}
    backend.handler = lambda r: httpx.Response(200, json=plan)
    result = await get_plan_usage(ctx())

    (request,) = backend.requests
    assert request.method == "GET" and request.url.path == "/get-user-plan"
    assert request.headers["authorization"] == BEARER
    assert not request.url.params

    dumped = result.model_dump()
    for key, value in plan.items():
        assert dumped[key] == value
    assert "pro" in result.message and "42/1000" in result.message and "958 left" in result.message
    assert "monthly" in result.message


async def test_unlimited_plan_says_not_counted_never_zero_used(backend):
    backend.handler = lambda r: httpx.Response(200, json={
        "plan": "enterprise", "is_active": True, "used": 0, "limit": None, "remaining": None, "period": "monthly",
    })
    result = await get_plan_usage(ctx())
    assert result.limit is None
    assert "no request limit" in result.message and "not counted" in result.message
    assert "0 used" not in result.message and "/" not in result.message


async def test_inactive_plan_is_flagged(backend):
    backend.handler = lambda r: httpx.Response(200, json={
        "plan": "pro", "is_active": False, "used": 5, "limit": 100, "remaining": 95, "period": "daily",
    })
    result = await get_plan_usage(ctx())
    assert result.is_active is False
    assert "not active" in result.message


async def test_new_backend_fields_pass_through(backend):
    backend.handler = lambda r: httpx.Response(200, json={
        "plan": "free", "is_active": True, "used": 1, "limit": 10, "remaining": 9, "period": "daily",
        "resets_at": "2026-12-01T00:00:00Z",
    })
    result = await get_plan_usage(ctx())
    assert result.model_dump()["resets_at"] == "2026-12-01T00:00:00Z"


async def test_backend_error_raises(backend):
    backend.handler = lambda r: httpx.Response(500, json={"detail": "boom"})
    with pytest.raises(ToolError, match="HTTP 500"):
        await get_plan_usage(ctx())


async def test_requires_auth(backend):
    with pytest.raises(ToolError, match="Not authenticated"):
        await get_plan_usage(ctx(None))
    assert backend.requests == []


def test_tool_is_advertised_with_no_arguments(tools):
    tool = tools["get_plan_usage"]
    assert tool.description == "Show your plan and how many requests you have used and have left."
    assert not tool.inputSchema.get("properties")
    assert tool.annotations.readOnlyHint is True
    assert "get_plan_usage" not in CHATGPT_HIDDEN_TOOLS
