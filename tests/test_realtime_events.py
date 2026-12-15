"""list_realtime_events: enum-typed filters and the backend's 422 validation detail (FR-039).

The event-type, sector and market-cap enums come from the API at startup (FR-048,
schemas/api_options.py); conftest.py mocks the three endpoints before the server loads.
"""

import json
from types import SimpleNamespace
from typing import get_args

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from schemas import api_options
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


def _fetched(responses: dict) -> dict[str, list]:
    """The values the mocked option endpoints return, in API order."""
    return {
        "event_types": [o["event_type"] for o in responses["/list-realtime-event-options"]],
        "sectors": list(responses["/get-sectors"]),
        "market_caps": list(responses["/list-marketcap-options"]),
    }


def test_filters_are_enums_and_industry_stays_free(tools, api_option_responses):
    fetched = _fetched(api_option_responses)
    props = tools["list_realtime_events"].inputSchema["properties"]
    assert _enum(props["event_type"]) == fetched["event_types"]
    assert list(get_args(RealtimeEventType)) == fetched["event_types"]
    assert _enum(props["sector"]) == fetched["sectors"]
    assert list(get_args(RealtimeSector)) == fetched["sectors"]
    assert _enum(props["market_cap"]) == fetched["market_caps"]
    assert list(get_args(RealtimeMarketCap)) == fetched["market_caps"]
    assert _enum(props["industry"]) == []
    assert "event_type" in tools["list_realtime_events"].inputSchema["required"]


# Every tool property typed with one of the fetched lists.
_ENUM_PROPERTIES = {
    ("list_realtime_events", "event_type"): "event_types",
    ("list_realtime_events", "sector"): "sectors",
    ("list_realtime_events", "market_cap"): "market_caps",
    ("get_earnings_season_cohort", "sector"): "sectors",
    ("get_earnings_season_cohort", "marketcap_type"): "market_caps",
    ("get_earnings_season_cohort_summary", "sector"): "sectors",
    ("get_earnings_season_cohort_summary", "marketcap_type"): "market_caps",
    ("list_ir_documents_season", "sector"): "sectors",
    ("list_ir_documents_season", "marketcap_type"): "market_caps",
    ("get_13f_sector_weights", "sectors"): "sectors",
    ("get_technical_snapshot", "sectors"): "sectors",
    ("get_technical_snapshot", "marketcap_types"): "market_caps",
    ("get_sector_price_performance", "sectors"): "sectors",
    ("get_sector_volume_performance", "sectors"): "sectors",
    ("get_sector_volume_performance", "marketcap_types"): "market_caps",
    ("get_sector_valuation", "sectors"): "sectors",
    ("get_sector_valuation", "marketcap_types"): "market_caps",
    ("get_sector_beta", "sectors"): "sectors",
    ("get_sector_beta", "marketcap_types"): "market_caps",
    ("get_sector_rating_actions", "sectors"): "sectors",
    ("get_sector_rating_actions", "marketcap_types"): "market_caps",
    ("get_sector_estimate_growth", "sectors"): "sectors",
    ("get_sector_estimate_growth", "marketcap_types"): "market_caps",
}


def test_tool_enums_equal_the_fetched_lists(tools, api_option_responses):
    fetched = _fetched(api_option_responses)
    for (tool, prop), key in _ENUM_PROPERTIES.items():
        schema = tools[tool].inputSchema["properties"][prop]
        assert _enum(schema) == fetched[key], f"{tool}.{prop}"


def test_no_tool_keeps_its_own_copy_of_a_fetched_list(tools, api_option_responses):
    """Any enum sharing a value with a fetched list is that list, exactly (no stale copy)."""
    fetched = _fetched(api_option_responses)
    for name, tool in tools.items():
        for prop, schema in tool.inputSchema.get("properties", {}).items():
            enum = _enum(schema)
            for key, values in fetched.items():
                if set(enum) & set(values):
                    assert enum == values, f"{name}.{prop} has its own copy of {key}"


def test_module_exposes_the_fetched_values(api_option_responses):
    fetched = _fetched(api_option_responses)
    assert list(api_options.EVENT_TYPES) == fetched["event_types"]
    assert list(api_options.SECTORS) == fetched["sectors"]
    assert list(api_options.MARKET_CAPS) == fetched["market_caps"]


def _options_transport(responses: dict, fail_first: int = 0, calls: list | None = None) -> httpx.MockTransport:
    """Serve `responses` by path; the first `fail_first` requests get a 503."""
    seen = calls if calls is not None else []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if len(seen) <= fail_first:
            return httpx.Response(503, text="unavailable")
        return httpx.Response(200, json=responses[request.url.path])

    return httpx.MockTransport(handler)


def test_fetch_keeps_api_order(api_option_responses):
    fetched = api_options.fetch_options(transport=_options_transport(api_option_responses), sleep=lambda s: None)
    assert {k: list(v) for k, v in fetched.items()} == _fetched(api_option_responses)


def test_fetch_retries_with_backoff_then_succeeds(api_option_responses):
    sleeps: list[float] = []
    fetched = api_options.fetch_options(
        transport=_options_transport(api_option_responses, fail_first=2), sleep=sleeps.append)
    assert sleeps == list(api_options.RETRY_DELAYS[:2])
    assert {k: list(v) for k, v in fetched.items()} == _fetched(api_option_responses)


def test_fetch_raises_after_five_tries(api_option_responses):
    sleeps: list[float] = []
    calls: list[str] = []
    with pytest.raises(api_options.ApiOptionsError, match="after 5 tries"):
        api_options.fetch_options(
            transport=_options_transport(api_option_responses, fail_first=10**6, calls=calls),
            sleep=sleeps.append)
    assert sleeps == list(api_options.RETRY_DELAYS)
    assert len(calls) == 5
    assert sum(api_options.RETRY_DELAYS) <= 60


def test_fetch_rejects_an_empty_list(api_option_responses):
    responses = {**api_option_responses, "/get-sectors": []}
    with pytest.raises(api_options.ApiOptionsError, match="/get-sectors"):
        api_options.fetch_options(transport=_options_transport(responses), sleep=lambda s: None)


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
