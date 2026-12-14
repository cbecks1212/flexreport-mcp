"""get_macro_signals: derived + non_derived in one call, against both /fred-macro-signals shapes (FR-044)."""

import json
from types import SimpleNamespace

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from tools.macro import SIGNAL_KEYS, get_macro_signals

pytestmark = pytest.mark.anyio

FRED_ROW = {"series_id": "DGS10", "pillar": "rates_curve", "transform_class": "bp_delta_z", "as_of": "2025-06-13"}
DERIVED_ROW = {"signal_key": "real_10y", "pillar": "rates_curve", "as_of": "2025-06-14", "value": 2.1, "regime": None}


def ctx():
    headers = httpx.Headers({"authorization": "Bearer test-token"})
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers=headers)))


def _route(responses: dict):
    """A backend handler answering each path from `responses`."""
    return lambda request: httpx.Response(200, json=responses[request.url.path])


def test_derived_tools_are_gone(tools):
    assert "get_macro_derived" not in tools
    assert "list_macro_derived_signals" not in tools


def test_signal_key_description_lists_every_key(tools):
    props = tools["get_macro_signals"].inputSchema["properties"]
    assert "signal_key" in props
    description = json.dumps(props["signal_key"])
    for key in SIGNAL_KEYS:
        assert key in description
    assert len(SIGNAL_KEYS) == 11


async def test_new_api_shape_makes_one_call(backend):
    backend.handler = _route({"/fred-macro-signals": {"non_derived": [FRED_ROW], "derived": [DERIVED_ROW]}})
    result = await get_macro_signals(ctx(), ["rates_curve"], series_id=[" dgs10 "], signal_key=["real_10y"], limit=5)
    (request,) = backend.requests
    assert request.url.path == "/fred-macro-signals"
    assert json.loads(request.content) == {
        "pillar": ["rates_curve"], "series_id": ["DGS10"], "signal_key": ["real_10y"], "limit": 5,
    }
    assert [r.series_id for r in result.non_derived] == ["DGS10"]
    assert [r.signal_key for r in result.derived] == ["real_10y"]
    assert result.derived[0].regime is None
    assert result.note is None


async def test_old_api_shape_falls_back_to_derived_endpoint(backend):
    backend.handler = _route({"/fred-macro-signals": [FRED_ROW], "/fred-macro-derived": [DERIVED_ROW]})
    result = await get_macro_signals(ctx(), ["rates_curve", "inflation"], signal_key=["real_10y", "real_10y"])
    signals, derived = backend.requests
    assert signals.url.path == "/fred-macro-signals"
    assert json.loads(signals.content)["limit"] == 100
    assert derived.url.path == "/fred-macro-derived"
    assert json.loads(derived.content) == {"pillar": ["rates_curve", "inflation"], "signal_key": ["real_10y"]}
    assert [r.series_id for r in result.non_derived] == ["DGS10"]
    assert [r.signal_key for r in result.derived] == ["real_10y"]


async def test_old_api_fallback_omits_unset_signal_key(backend):
    backend.handler = _route({"/fred-macro-signals": [], "/fred-macro-derived": [DERIVED_ROW]})
    result = await get_macro_signals(ctx(), ["rates_curve"])
    _, derived = backend.requests
    assert json.loads(derived.content) == {"pillar": ["rates_curve"]}
    assert result.non_derived == [] and len(result.derived) == 1
    assert result.note is None  # only one list is empty


async def test_note_only_when_both_lists_empty(backend):
    backend.handler = _route({"/fred-macro-signals": {"non_derived": [], "derived": []}})
    result = await get_macro_signals(ctx(), ["fiscal"])
    assert result.note and "valid answer" in result.note


async def test_unexpected_response_is_a_tool_error(backend):
    backend.handler = _route({"/fred-macro-signals": {"rows": []}})
    with pytest.raises(ToolError, match="Unexpected /fred-macro-signals response"):
        await get_macro_signals(ctx(), ["fiscal"])


async def test_422_names_the_filters(backend):
    backend.handler = lambda r: httpx.Response(422, json={"detail": "bad pillar"})
    with pytest.raises(ToolError, match="HTTP 422.*signal_key"):
        await get_macro_signals(ctx(), ["fiscal"])
