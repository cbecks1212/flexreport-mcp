"""The HTTP app and the MCP protocol, end to end, offline.

The auth gate matters most: every /mcp request without a valid bearer must get a 401
challenge pointing at the authorization server. Losing it would serve user-scoped
tools to anyone.
"""

import json

import httpx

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


def _rpc(http, monkeypatch, path, method, params=None):
    async def accept(token):
        return AccessToken(token=token, client_id="test", scopes=[], expires_at=None)

    monkeypatch.setattr(core._token_verifier, "verify_token", accept)
    body = {"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}}
    r = http.post(path, json=body, headers={**MCP_HEADERS, "authorization": "Bearer ok"})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _has_title(schema) -> bool:
    if isinstance(schema, list):
        return any(_has_title(v) for v in schema)
    if not isinstance(schema, dict):
        return False
    if isinstance(schema.get("title"), str):
        return True
    return any(
        _has_title(v) if k not in ("properties", "$defs") else any(_has_title(s) for s in v.values())
        for k, v in schema.items()
    )


def test_default_tool_list_is_lean(http, monkeypatch):
    """The directory reads /mcp: no outputSchema, no pydantic titles (250 KB listing cap)."""
    tools = _rpc(http, monkeypatch, "/mcp", "tools/list")["tools"]
    assert tools and not [t["name"] for t in tools if t.get("outputSchema")]
    assert not [t["name"] for t in tools if _has_title(t["inputSchema"])]


def test_schemas_full_lists_output_schemas(http, monkeypatch, tools):
    listed = {t["name"]: t for t in _rpc(http, monkeypatch, "/mcp?schemas=full", "tools/list")["tools"]}
    assert listed.keys() == tools.keys()
    assert all(listed[name].get("outputSchema") == t.outputSchema for name, t in tools.items() if t.outputSchema)


def test_lean_listing_still_returns_structured_content(http, monkeypatch, backend):
    backend.handler = lambda request: httpx.Response(200, json=True)
    _rpc(http, monkeypatch, "/mcp", "tools/list")
    result = _rpc(http, monkeypatch, "/mcp", "tools/call", {"name": "is_market_open", "arguments": {}})
    assert not result.get("isError"), result
    assert result["structuredContent"]["is_open"] is True


def test_every_guide_belongs_to_a_tool(tools):
    assert set(core.GUIDES) <= set(tools), sorted(set(core.GUIDES) - set(tools))


def test_guided_result_carries_its_guide(http, monkeypatch, backend):
    """A structured tool's reading guide rides inside structuredContent."""
    rows = [{"symbol": "AAPL", "date": "2026-10-30", "guidance_outlook": "INLINE", "last_updated": "2026-10-31"}]
    backend.handler = lambda request: httpx.Response(200, json=rows)
    result = _rpc(http, monkeypatch, "/mcp", "tools/call", {"name": "get_transcript_guidance", "arguments": {"symbol": "AAPL"}})
    assert not result.get("isError"), result
    # Claude Code shows the model only structuredContent, so the guide must be inside it,
    # and the text block mirrors it.
    assert result["structuredContent"]["guide"] == core.GUIDES["get_transcript_guidance"]
    assert result["structuredContent"]["rows"][0]["guidance_outlook"] == "INLINE"
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]


def test_unstructured_result_carries_its_guide_as_a_text_block(http, monkeypatch, backend):
    backend.handler = lambda request: httpx.Response(200, json={"shape": "named_types", "order": ["eps_update"]})
    result = _rpc(http, monkeypatch, "/mcp", "tools/call", {"name": "situate", "arguments": {"event_types": ["eps_update"]}})
    assert result["content"][-1]["text"].startswith("Guide to this situate result:")


def test_directory_listing_fits_the_budget(http, monkeypatch):
    """Anthropic's directory: listing text + tool list <= 250 KB. Keep headroom for the form text."""
    from pathlib import Path

    tools = _rpc(http, monkeypatch, "/mcp", "tools/list")["tools"]
    size = len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode())
    readme = len((Path(__file__).parent.parent / "README.md").read_bytes())
    assert size + readme <= 225 * 1024, f"tool list {size // 1024} KB + README {readme // 1024} KB"
    assert max(len(json.dumps(t).encode()) for t in tools) <= 100 * 1024


def test_chatgpt_sees_scheduling_without_optimizer_mentions(http, monkeypatch):
    tools = {t["name"]: t for t in _rpc(http, monkeypatch, "/mcp?client=chatgpt", "tools/list")["tools"]}
    assert {"schedule_task", "list_scheduled_tasks", "delete_scheduled_task"} <= set(tools)
    assert not core.CHATGPT_HIDDEN_TOOLS & set(tools)
    for name, edits in core.CHATGPT_DESCRIPTION_EDITS.items():
        full = mcp._tool_manager.get_tool(name).description
        assert all(old in full for old, _ in edits), f"stale ChatGPT edit for {name}"
    for t in tools.values():
        named = {h for h in core.CHATGPT_HIDDEN_TOOLS if h in t["description"]}
        named |= {e for e in core.CHATGPT_UNSCHEDULABLE_ENDPOINTS if e in t["description"]}
        assert not named, f"{t['name']} offers ChatGPT {sorted(named)}"


@pytest.mark.parametrize("step", [
    {"kind": "tool", "tool": "optimize_portfolio_default", "params_instruction": "x"},
    {"kind": "fetch", "endpoint": "/optimize-portfolio", "params": {}},
])
def test_chatgpt_cannot_schedule_hidden_operations(http, monkeypatch, backend, step):
    backend.handler = lambda request: pytest.fail("a blocked workflow must not reach the backend")
    steps = [{"kind": "fetch", "endpoint": "get-realtime-events", "params": {}}, step]
    args = {"name": "wf", "steps": steps, "regular_cron": "30 6 * * 1-5"}
    result = _rpc(http, monkeypatch, "/mcp?client=chatgpt", "tools/call", {"name": "schedule_task", "arguments": args})
    assert result["isError"] and "Not available in ChatGPT" in result["content"][0]["text"]


def test_plain_mcp_can_still_schedule_optimizers(http, monkeypatch, backend):
    backend.handler = lambda request: httpx.Response(201, json={"workflow_id": 1, "task_name": "wf:x:wf"})
    steps = [{"kind": "fetch", "endpoint": "optimize-portfolio", "params": {}}]
    args = {"name": "wf", "steps": steps, "regular_cron": "30 6 * * 1-5"}
    result = _rpc(http, monkeypatch, "/mcp", "tools/call", {"name": "schedule_task", "arguments": args})
    assert not result.get("isError"), result
