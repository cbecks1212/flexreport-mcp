"""list_realtime_events: enum-typed filters and the backend's 422 validation detail (FR-039)."""

import json
from types import SimpleNamespace
from typing import get_args

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from tools.realtime_events import (
    RealtimeEventType,
    RealtimeMarketCap,
    RealtimeSector,
    list_realtime_events,
)

pytestmark = pytest.mark.anyio


def ctx():
    headers = httpx.Headers({"authorization": "Bearer test-token"})
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers=headers)))


def _enum(schema: dict) -> list:
    """The enum of a property, looking through anyOf (Optional) and array items."""
    for option in schema.get("anyOf", [schema]):
        if "enum" in option:
            return option["enum"]
        if option.get("type") == "array":
            return _enum(option["items"])
    return []


def test_filters_are_enums_and_industry_stays_free(tools):
    props = tools["list_realtime_events"].inputSchema["properties"]
    assert _enum(props["event_type"]) == list(get_args(RealtimeEventType))
    assert len(get_args(RealtimeEventType)) == 20
    assert _enum(props["sector"]) == list(get_args(RealtimeSector))
    assert len(get_args(RealtimeSector)) == 11
    assert _enum(props["market_cap"]) == ["Micro-cap", "Small-cap", "Medium-cap", "Large-cap", "Mega-cap"]
    assert _enum(props["market_cap"]) == list(get_args(RealtimeMarketCap))
    assert _enum(props["industry"]) == []
    assert "event_type" in tools["list_realtime_events"].inputSchema["required"]


async def test_sends_filters_in_body(backend):
    backend.handler = lambda r: httpx.Response(200, json=[{"symbol": "MAR", "report_inputs": {"x": 1}}])
    result = await list_realtime_events(ctx(), "eps_update", tickers=["MAR"], sector=["Consumer Cyclical"],
                                        market_cap=["Large-cap"])
    (request,) = backend.requests
    assert json.loads(request.content) == {"event_type": "eps_update", "tickers": ["MAR"],
                                           "sector": ["Consumer Cyclical"], "market_cap": ["Large-cap"]}
    assert [e.model_dump(exclude_none=True) for e in result.events] == [{"symbol": "MAR"}]


async def test_422_returns_field_and_allowed_values(backend):
    detail = {"detail": [{
        "type": "enum",
        "loc": ["body", "sector", 0],
        "msg": "Input should be 'Real Estate', 'Healthcare' or 'Technology'",
        "input": "Tech",
        "ctx": {"expected": "'Real Estate', 'Healthcare' or 'Technology'"},
    }]}
    backend.handler = lambda r: httpx.Response(422, json=detail)
    with pytest.raises(ToolError) as e:
        await list_realtime_events(ctx(), "eps_update", sector=["Technology"])
    text = str(e.value)
    assert "422" in text
    assert "sector.0" in text
    assert "'Real Estate', 'Healthcare' or 'Technology'" in text
    assert "'Tech'" in text


async def test_422_with_unexpected_body_falls_back_to_generic_error(backend):
    backend.handler = lambda r: httpx.Response(422, text="Unprocessable")
    with pytest.raises(ToolError, match="HTTP 422: Unprocessable"):
        await list_realtime_events(ctx(), "eps_update")
