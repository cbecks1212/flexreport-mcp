"""The not-investment-advice notice on strategy and optimizer output (Anthropic directory review)."""

import json
from types import SimpleNamespace

import httpx
import pytest

import tools.strategies as strategies
from schemas.strategies import NOT_ADVICE_NOTICE

pytestmark = pytest.mark.anyio

BACKEND = {
    "/get-stock-picks": [{"symbol": "AAPL", "strategy_name": "momentum", "weight": "0.1"}],
    "/optimize-symbols-non-llm": {"status": "OK", "holdings": [{"symbol": "AAPL"}], "missing": []},
    "/get-strategy-swaps": {"strategy_name": "momentum", "trades": [], "summary": {"n_adds": 0, "n_drops": 0}},
    "/get-strategy-track-record": {"strategy_name": "momentum", "summary": {}, "series": []},
    "/get-strategy-performance-summary": [],
}

CALLS = [
    ("get_stock_picks", {}),
    ("optimize_portfolio_default", {"symbols": ["AAPL"]}),
    ("get_strategy_swaps", {"strategy_name": "momentum"}),
    ("get_strategy_track_record", {"strategy_name": "momentum"}),
    ("get_strategy_performance_summary", {}),
]


def ctx():
    headers = httpx.Headers({"authorization": "Bearer test-token"})
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers=headers)))


@pytest.mark.parametrize("name,args", CALLS)
async def test_result_carries_the_notice(backend, name, args):
    backend.handler = lambda request: httpx.Response(200, json=BACKEND[request.url.path])
    result = await getattr(strategies, name)(ctx(), **args)
    assert result.model_dump()["notice"] == NOT_ADVICE_NOTICE


def test_notice_says_not_advice_and_discloses_no_promotion_or_positions():
    text = NOT_ADVICE_NOTICE.lower()
    assert "not personal or professional investment advice" in text
    assert "not paid to promote" in text
    assert "holds no positions" in text


@pytest.mark.parametrize("name", [n for n, _ in CALLS] + ["optimize_portfolio"])
def test_description_says_not_investment_advice(tools, name):
    assert "not investment advice" in json.dumps(tools[name].description).lower()
