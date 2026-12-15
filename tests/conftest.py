"""Shared setup for the MCP server's test suite.

The suite runs offline (CI runs it with `--network none`): nothing here may reach the
backend, the JWKS endpoint or any other host. Backend calls are faked with
`httpx.MockTransport` via the `backend` fixture.

These env vars are set before any server module is imported, so a test that forgets
to fake the backend fails fast on an unresolvable host instead of calling production.
"""

import os

os.environ["API_BASE_URL"] = "http://backend.invalid"
os.environ["OAUTH_ISSUER"] = "http://issuer.invalid"
os.environ.pop("OAUTH_AUDIENCE", None)
os.environ.pop("OAUTH_JWKS_URL", None)
os.environ.pop("OPENAI_APPS_CHALLENGE", None)

import anyio  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402

from schemas import api_options  # noqa: E402

# The three public option endpoints server.py fetches at startup (FR-048), as the API
# answered them on 2026-12-15. Loaded here, before `import server`, so its own load()
# is a no-op and the tool schemas are built from these responses.
API_OPTION_RESPONSES = {
    "/list-realtime-event-options": [
        {"event_type": t, "family": "test", "description": "", "related_events": [], "related_endpoints": []}
        for t in (
            "eps_update", "eps_release", "financials_release", "transcript_update", "8k_release",
            "ir_publication", "earnings_themes", "news_evolution", "company_update", "data_update",
            "biggest_mover", "biggest_loser", "13f_new", "13f_exited", "13f_significant_position_change",
            "realtime_ratings_update", "financial_estimate_update", "strategy_update", "llm_basket_update",
            "stock_return_prediction_update",
        )
    ],
    "/get-sectors": [
        "Real Estate", "Healthcare", "Basic Materials", "Industrials", "Energy", "Consumer Cyclical",
        "Utilities", "Consumer Defensive", "Financial Services", "Technology", "Communication Services",
    ],
    "/list-marketcap-options": ["Micro-cap", "Small-cap", "Medium-cap", "Large-cap", "Mega-cap"],
}


def _api_options_handler(request: httpx.Request) -> httpx.Response:
    body = API_OPTION_RESPONSES.get(request.url.path)
    return httpx.Response(200, json=body) if body is not None else httpx.Response(404)


api_options.load(transport=httpx.MockTransport(_api_options_handler))

import server  # noqa: E402,F401  (registers every tool, prompt and route)
import client as client_module  # noqa: E402
from core import mcp  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def api_option_responses():
    """The mocked bodies of the three option endpoints, keyed by path (see API_OPTION_RESPONSES)."""
    return API_OPTION_RESPONSES


@pytest.fixture(scope="session")
def tools():
    """Every registered tool, keyed by name."""
    return {t.name: t for t in anyio.run(mcp.list_tools)}


@pytest.fixture
def backend(monkeypatch):
    """Fake the backend: set `backend.handler` to a function(request) -> httpx.Response.

    Every request the tools send is recorded on `backend.requests`.
    """

    class FakeBackend:
        def __init__(self):
            self.requests: list[httpx.Request] = []
            self.handler = lambda request: httpx.Response(200, json={})

        def _handle(self, request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.handler(request)

    fake = FakeBackend()
    monkeypatch.setattr(
        client_module,
        "_client",
        httpx.AsyncClient(base_url=client_module.API_BASE_URL, transport=httpx.MockTransport(fake._handle)),
    )
    return fake
