"""The HTTP app and the MCP protocol, end to end, offline.

The auth gate matters most: every /mcp request without a valid bearer must get a 401
challenge pointing at the authorization server. Losing it would serve user-scoped
tools to anyone.
"""

import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from starlette.testclient import TestClient

from mcp.server.auth.provider import AccessToken

import core
from core import CHATGPT_INSTRUCTIONS, INSTRUCTIONS, mcp

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}},
}
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


@pytest.fixture(scope="module")
def http():
    with TestClient(mcp.streamable_http_app()) as c:
        yield c


def test_health(http):
    r = http.get("/health")
    assert r.status_code == 200 and r.text == "ok"


def test_openai_challenge_404_until_configured(http):
    assert http.get("/.well-known/openai-apps-challenge").status_code == 404


def test_mcp_requires_bearer(http):
    r = http.post("/mcp", json=INIT, headers=MCP_HEADERS)
    assert r.status_code == 401
    assert "resource_metadata" in r.headers.get("www-authenticate", "")


def test_mcp_rejects_invalid_bearer(http):
    r = http.post("/mcp", json=INIT, headers={**MCP_HEADERS, "authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


def test_protected_resource_metadata(http):
    r = http.get("/.well-known/oauth-protected-resource/mcp")
    if r.status_code == 404:  # older SDKs serve it without the path suffix
        r = http.get("/.well-known/oauth-protected-resource")
    assert r.status_code == 200
    body = r.json()
    assert body["authorization_servers"], body
    assert body["resource"].endswith("/mcp")


@pytest.mark.anyio
async def test_protocol_round_trip(tools):
    """Initialize, list tools and prompts, and call get_workflow over a real MCP session."""
    from tools.workflows import WORKFLOWS

    async with create_connected_server_and_client_session(mcp._mcp_server) as session:
        listed = await session.list_tools()
        assert [t.name for t in listed.tools] == list(tools)

        prompts = await session.list_prompts()
        assert set(WORKFLOWS) <= {p.name for p in prompts.prompts}

        name = next(iter(WORKFLOWS))
        result = await session.call_tool("get_workflow", {"name": name})
        assert not result.isError
        assert result.content[0].text == WORKFLOWS[name]["document"]


@pytest.mark.anyio
async def test_backend_tool_without_auth_is_a_tool_error(backend):
    """With no inbound bearer a backend tool fails cleanly and never calls the backend."""
    async with create_connected_server_and_client_session(mcp._mcp_server) as session:
        result = await session.call_tool("submit_feature_request", {"request": "Please add a weekly earnings digest."})
    assert result.isError
    assert "Not authenticated" in result.content[0].text
    assert backend.requests == []


@pytest.mark.anyio
async def test_tool_input_validation(backend):
    async with create_connected_server_and_client_session(mcp._mcp_server) as session:
        result = await session.call_tool("submit_feature_request", {"request": "short"})
    assert result.isError
    assert backend.requests == []
    assert json.dumps(result.model_dump(mode="json"))  # serializable error result


@pytest.mark.parametrize("query,expected", [("", INSTRUCTIONS), ("?client=chatgpt", CHATGPT_INSTRUCTIONS)])
def test_initialize_serves_instructions_per_client(http, monkeypatch, query, expected):
    """/mcp?client=chatgpt gets the ChatGPT plugin's instructions; every other request the shared ones."""

    async def accept(token):
        return AccessToken(token=token, client_id="test", scopes=[], expires_at=None)

    monkeypatch.setattr(core._token_verifier, "verify_token", accept)
    r = http.post(f"/mcp{query}", json=INIT, headers={**MCP_HEADERS, "authorization": "Bearer ok"})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["instructions"] == expected
