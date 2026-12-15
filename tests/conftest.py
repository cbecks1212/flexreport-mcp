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

# What the three public option endpoints return in the tests. server.py loads them before
# importing the tools (their schemas are built at import), so they are faked here first;
# api_options.load() is once per process, so server's own call is then a no-op.
MOCK_EVENT_TYPES = ["eps_update", "8k_release", "ir_publication", "biggest_mover", "data_update"]
MOCK_SECTORS = ["Technology", "Consumer Cyclical", "Real Estate"]
MOCK_MARKET_CAPS = ["Small-cap", "Large-cap", "Mega-cap"]


def _options_handler(request: httpx.Request) -> httpx.Response:
    routes = {
        api_options.EVENT_TYPES_PATH: [{"event_type": t, "family": "test", "description": t} for t in MOCK_EVENT_TYPES],
        api_options.SECTORS_PATH: MOCK_SECTORS,
        api_options.MARKET_CAPS_PATH: MOCK_MARKET_CAPS,
    }
    if request.url.path in routes:
        return httpx.Response(200, json=routes[request.url.path])
    return httpx.Response(404, json={"detail": "not mocked"})


api_options.load(transport=httpx.MockTransport(_options_handler), attempts=1)

import server  # noqa: E402,F401  (registers every tool, prompt and route)
import client as client_module  # noqa: E402
from core import mcp  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"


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
