"""Shared plumbing for every tool module: the FastMCP instance, the server
instructions, and `_send`, the one function that forwards a call to the backend.

Tool modules under `tools/` do `from core import mcp, _send` and register with
`@mcp.tool(...)`; `server.py` imports the package (which registers everything),
adds the health route and runs the transport. A tool that returns a `schemas/`
model wraps its backend call in `_ok(...)` so errors raise instead of failing
output-schema validation.
"""

import contextvars
import functools
import inspect
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pydantic_core
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ContentBlock, TextContent

from client import MissingAuthError, auth_headers, get_client

# Non-code text (server instructions, auth playbooks) lives in instructions.json
# so the copy can be edited without touching the server logic.
_TEXT = json.loads((Path(__file__).parent / "instructions.json").read_text())

# Auth: OAuth 2.0 Resource Server, always on. The SDK serves
# /.well-known/oauth-protected-resource and returns 401 + WWW-Authenticate challenges
# pointing clients at the backend Authorization Server (issuer_url); only RS256 tokens
# validated against the backend JWKS are accepted.
from mcp.server.auth.settings import AuthSettings

from auth_verifier import (
    MCP_RESOURCE_URL,
    OAUTH_ISSUER,
    FlexReportTokenVerifier,
)

INSTRUCTIONS = _TEXT["instructions"].replace("{auth_block}", _TEXT["auth_block_oauth"])
# The ChatGPT plugin's own instructions: plain routing that names only the tools it sees
# (OpenAI's 2026-12 scan flagged the shared text, which names hidden tools and pushes
# situate on every question).
CHATGPT_INSTRUCTIONS = _TEXT["instructions_chatgpt"]

_token_verifier = FlexReportTokenVerifier()
_auth_settings = AuthSettings(
    issuer_url=OAUTH_ISSUER,
    resource_server_url=MCP_RESOURCE_URL,
    required_scopes=[],  # backend enforces scope/plan; don't gate at the transport
)
# --- Discovery / metadata catalogues ---------------------------------------
# One tool (`list_options`) enumerates valid parameter values (event types,
# report override items, sectors, tickers, indicators, ...) instead
# of a standalone tool per catalogue. All read-only and public.


# --- ChatGPT plugin tool set ------------------------------------------------
# The OpenAI plugin connects to /mcp?client=chatgpt, and these tools are left out
# for it: OpenAI's plugin rules forbid subscription checkout / billing links
# (upgrade_plan, manage_billing), and OpenAI's review (2026-12, v1.0.1) read the
# portfolio optimizers' weights, fitted to the user's risk tolerance, as
# personalized investment advice. Every other request, including /mcp with no
# marker, sees every tool.
CHATGPT_HIDDEN_TOOLS = frozenset({
    "upgrade_plan",
    "manage_billing",
    "optimize_portfolio_default",
    "optimize_portfolio",
})

# Scheduling is offered to ChatGPT, but a workflow saved from there may only run
# operations ChatGPT itself exposes: OpenAI's plugin guidelines (6.2(b)) bar an
# executor that reaches operations not individually exposed for review. These
# fetch endpoints are the optimizers' backend routes.
CHATGPT_UNSCHEDULABLE_ENDPOINTS = frozenset({
    "optimize-symbols",
    "optimize-portfolio",
    "list-optimized-stock-picks",
})

# ChatGPT-only edits to tool descriptions, so a description never offers ChatGPT
# an operation it cannot use. Each `old` must occur in the description (tested).
CHATGPT_DESCRIPTION_EDITS: dict[str, list[tuple[str, str]]] = {
    "schedule_task": [
        (", optimize_portfolio, optimize_portfolio_default.", "."),
        (", optimize-symbols, optimize-portfolio, list-optimized-stock-picks.", "."),
    ],
}


def chatgpt_schedule_violations(steps: list[dict]) -> list[str]:
    """Steps of a workflow that would run an operation hidden from ChatGPT."""
    bad = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        tool = str(step.get("tool") or "")
        endpoint = str(step.get("endpoint") or "").strip().strip("/").lower()
        if tool in CHATGPT_HIDDEN_TOOLS:
            bad.append(f"step {i + 1} uses tool {tool!r}")
        if endpoint in CHATGPT_UNSCHEDULABLE_ENDPOINTS:
            bad.append(f"step {i + 1} fetches {endpoint!r}")
    return bad


# The `client` query parameter of the HTTP request being served. The initialize reply is
# built in a task the SDK starts from inside the request, which inherits this context;
# the lowlevel server's request_context is not set yet at that point.
_CLIENT: contextvars.ContextVar[str] = contextvars.ContextVar("flexreport_client", default="")


class _ClientMarker:
    """ASGI middleware: record the request's `?client=` value in `_CLIENT`."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        token = _CLIENT.set(query.get("client", [""])[0])
        try:
            await self.app(scope, receive, send)
        finally:
            _CLIENT.reset(token)


# Lean tool list by default (Anthropic directory review, 2026-12: listing text plus the
# tool list must fit in 250 KB). The default tools/list leaves out each tool's
# outputSchema and pydantic's auto-generated "title" keys. Results are unchanged: the
# schemas/ models still shape and validate every result, and structuredContent is still
# sent (MCP allows it without an advertised schema). /mcp?schemas=full lists the full
# schemas, for registries that score them (Smithery).
def _strip_titles(schema: Any) -> Any:
    """Drop the string "title" keys pydantic adds to every schema and property.

    Keys under "properties" are property names, so a parameter called `title` is kept.
    """
    if isinstance(schema, list):
        return [_strip_titles(v) for v in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    for key, value in schema.items():
        if key == "title" and isinstance(value, str):
            continue
        if key in ("properties", "$defs", "definitions") and isinstance(value, dict):
            out[key] = {name: _strip_titles(sub) for name, sub in value.items()}
        else:
            out[key] = _strip_titles(value)
    return out


# Reading guides. A tool's description says what it does and when to call it; how to
# read its result and which call comes next rides on the result itself (a `guide` key
# in a structured result, an extra text block otherwise), so the guidance reaches the model when it is needed and costs nothing in
# the tool list (Anthropic directory review, 2026-12: 250 KB listing cap).
GUIDES: dict[str, str] = {}


def guide(text: str):
    """Register `text` as the reading guide appended to every successful result of the tool.

    Put it directly above the `async def`, under `@mcp.tool(...)`.
    """
    def register(fn):
        GUIDES[fn.__name__] = inspect.cleandoc(text)
        return fn

    return register


def _with_guide(name: str, result: Any) -> Any:
    text = GUIDES.get(name)
    if not text:
        return result
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        # Structured result: clients such as Claude Code show the model only
        # structuredContent, so the guide goes inside it (a `guide` key; every schema
        # allows extra keys) and the text block is re-serialized to match.
        structured = {**result[1], "guide": text}
        return [TextContent(type="text", text=pydantic_core.to_json(structured).decode())], structured
    if isinstance(result, list):
        return [*result, TextContent(type="text", text=f"Guide to this {name} result:\n{text}")]
    return result


def _chatgpt_description(tool):
    edits = CHATGPT_DESCRIPTION_EDITS.get(tool.name)
    if not edits:
        return tool
    description = tool.description or ""
    for old, new in edits:
        description = description.replace(old, new)
    return tool.model_copy(update={"description": description})


class FlexreportMCP(FastMCP):
    """FastMCP that serves the ChatGPT plugin's reduced tool set and instructions when asked to."""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        base = self._mcp_server.create_initialization_options

        def initialization_options(*a: Any, **kw: Any):
            options = base(*a, **kw)
            if _CLIENT.get() == "chatgpt":
                options = options.model_copy(update={"instructions": CHATGPT_INSTRUCTIONS})
            return options

        self._mcp_server.create_initialization_options = initialization_options

    def streamable_http_app(self):
        app = super().streamable_http_app()
        app.add_middleware(_ClientMarker)
        return app

    def _query_param(self, name: str) -> str:
        try:
            request = self._mcp_server.request_context.request
        except LookupError:  # outside a request (e.g. startup, tests)
            return ""
        return request.query_params.get(name, "") if request is not None else ""

    def _is_chatgpt(self) -> bool:
        return self._query_param("client") == "chatgpt"

    async def list_tools(self):
        tools = await super().list_tools()
        if self._is_chatgpt():
            tools = [t for t in tools if t.name not in CHATGPT_HIDDEN_TOOLS]
            tools = [_chatgpt_description(t) for t in tools]
        if self._query_param("schemas") != "full":
            tools = [
                t.model_copy(update={
                    "outputSchema": None,
                    "inputSchema": _strip_titles(t.inputSchema),
                    "description": inspect.cleandoc(t.description or ""),
                })
                for t in tools
            ]
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        if name in CHATGPT_HIDDEN_TOOLS and self._is_chatgpt():
            raise ToolError(f"Unknown tool: {name}")
        return _with_guide(name, await super().call_tool(name, arguments))


mcp = FlexreportMCP(
    "flexreport",
    instructions=INSTRUCTIONS,
    host=os.environ.get("MCP_HOST", "0.0.0.0"),
    port=int(os.environ.get("MCP_PORT", "8000")),
    # Behind a load balancer (ALB): make each request self-contained instead of
    # holding a long-lived per-session SSE stream the LB would choke on, and return
    # plain JSON rather than text/event-stream. Stateless mode has no persistent
    # session, so auth is per-call (the validated OAuth bearer), not a cache.
    stateless_http=True,
    json_response=True,
    auth=_auth_settings,
    token_verifier=_token_verifier,
)


# Every backend response is streamed and refused past this size instead of buffered:
# explore and task results are unbounded by design, and a 67 MB one OOM-killed the
# 512 MB proxy on 2026-10-20 (127 MB on 09-10). A tool can pass a tighter max_bytes.
MAX_RESPONSE_BYTES = int(os.environ.get("MCP_MAX_RESPONSE_BYTES", str(16_000_000)))


def _too_large(resp: Any) -> int | None:
    """The byte count `_send` stopped at when it refused an oversized response, else None."""
    if isinstance(resp, dict) and isinstance(resp.get("detail"), dict):
        return resp["detail"].get("too_large_bytes")
    return None


def _inbound_request(ctx: Context):
    """Best-effort fetch of the inbound Starlette Request from the MCP context."""
    return getattr(ctx.request_context, "request", None)


async def _send(
    ctx: Context,
    method: str,
    path: str,
    *,
    require_auth: bool = True,
    raw: bool = False,
    max_bytes: int | None = None,
    **kwargs: Any,
) -> Any:
    """Forward a request to the backend, returning parsed JSON or a structured error.

    Auth (handled by auth_headers): the validated inbound OAuth bearer is
    forwarded to the backend on every call.

    With `raw=True`, a 2xx response's body is returned as bytes (for binary endpoints
    like a PDF download) instead of being parsed as JSON.

    Every body is streamed and abandoned once it passes `max_bytes` (default
    MAX_RESPONSE_BYTES), so an unbounded result never reaches memory; the call then
    returns a "result too large" error whose detail carries `too_large_bytes`.

    Errors (missing auth, transport failure, non-2xx) are returned as a dict with
    an "error" key rather than raised, so the agent receives a clean, readable message.
    A 429 also carries `limit`, `retry_after` and `next_step` (see `_too_many_requests`).
    """
    try:
        headers = auth_headers(_inbound_request(ctx), required=require_auth)
    except MissingAuthError as e:
        return {"error": str(e)}

    try:
        cap = max_bytes or MAX_RESPONSE_BYTES
        resp = await _request_capped(method, path, headers, cap, **kwargs)
        if isinstance(resp, int):
            return {"error": f"Result too large (over {cap // 1_000_000} MB): narrow the query — fewer "
                             "tickers, a shorter date window, or a row limit in the wording",
                    "detail": {"too_large_bytes": resp, "limit_bytes": cap}}
    except httpx.HTTPError as e:
        return {"error": f"Request to backend failed: {e}"}

    if resp.status_code >= 400:
        try:
            detail = resp.json()
        except Exception:
            detail = resp.text
        msg = f"Backend returned HTTP {resp.status_code}"
        if resp.status_code == 401:
            msg += " — not authenticated / token expired. Your MCP client should re-run the OAuth sign-in flow."
        if resp.status_code == 429:
            return _too_many_requests(msg, detail, resp.headers.get("retry-after"))
        return {"error": msg, "detail": detail}

    if raw:
        return resp.content

    try:
        return resp.json()
    except Exception:
        return {"error": "Backend returned a non-JSON response", "detail": resp.text}


# Keys `_send` may put in an error dict. Only a 429 adds more than error/detail:
# `limit` ("plan_quota" or "rate_limit"), `retry_after` (the Retry-After header, or
# None) and `next_step` (what the agent should do).
ERROR_KEYS = frozenset({"error", "detail", "limit", "retry_after", "next_step"})


def _is_error(resp: Any) -> bool:
    """True when `resp` is the error dict `_send` returns rather than backend data."""
    return isinstance(resp, dict) and "error" in resp and set(resp) <= ERROR_KEYS


def _is_quota(resp: Any) -> bool:
    """True when `resp` is `_send`'s 429 error for a used-up plan quota (not a per-minute limit)."""
    return _is_error(resp) and resp.get("limit") == "plan_quota"


def _too_many_requests(msg: str, detail: Any, retry_after: str | None) -> dict:
    """`_send`'s structured error for a 429, carrying the backend detail and Retry-After.

    The backend answers 429 both for a used-up plan quota and for a per-minute rate
    limit; its detail names the quota for the former, so that is how the two are told
    apart. A quota is not retried (it resets on the plan's schedule; upgrade_plan
    raises it); a rate limit is retried after Retry-After.
    """
    text = detail if isinstance(detail, str) else json.dumps(detail, default=str)
    # Retry-After is delta-seconds or an HTTP date
    if not retry_after:
        wait = "a minute"
    elif retry_after.strip().isdigit():
        wait = f"{retry_after.strip()} seconds"
    else:
        wait = f"until {retry_after}"
    if "quota" in (text or "").lower():
        return {
            "error": f"{msg} — plan quota used up",
            "detail": detail,
            "limit": "plan_quota",
            "retry_after": retry_after,
            "next_step": "Do not retry. Tell the user their plan quota is used up, with the reset time from "
                         "the detail if it gives one, and offer upgrade_plan for a link to raise the limit. "
                         "Answer from results already fetched meanwhile.",
        }
    return {
        "error": f"{msg} — rate limited",
        "detail": detail,
        "limit": "rate_limit",
        "retry_after": retry_after,
        "next_step": f"Per-minute rate limit, not the plan quota: wait {wait} before retrying, "
                     "and answer from results already fetched meanwhile.",
    }


def _error_text(resp: dict) -> str:
    """One readable line for `_send`'s error dict: error, next step, Retry-After, backend detail."""
    msg = str(resp["error"])
    if resp.get("next_step"):
        msg += f". {resp['next_step']}"
    if resp.get("retry_after"):
        msg += f" Retry-After: {resp['retry_after']}."
    if resp.get("detail") not in (None, ""):
        detail = resp["detail"] if isinstance(resp["detail"], str) else json.dumps(resp["detail"], default=str)
        msg += f": {detail[:2000]}" if not resp.get("next_step") else f" Backend detail: {detail[:2000]}"
    return msg


async def _request_capped(method: str, path: str, headers: dict, max_bytes: int, **kwargs: Any) -> httpx.Response | int:
    """The response with its body read, or the bytes read so far once the body passes max_bytes.
    `path` may be an absolute URL (a dataset file link), which overrides the backend base URL."""
    async with get_client().stream(method, path, headers=headers, **kwargs) as resp:
        declared = int(resp.headers.get("content-length") or 0)
        if declared > max_bytes and "content-encoding" not in resp.headers:
            return declared
        body = bytearray()
        async for chunk in resp.aiter_bytes():
            body += chunk
            if len(body) > max_bytes:
                return len(body)
    # aiter_bytes already decoded any content-encoding, so rebuild without it
    plain = {k: v for k, v in resp.headers.items() if k.lower() not in ("content-encoding", "content-length")}
    return httpx.Response(resp.status_code, headers=plain, content=bytes(body), request=resp.request)


def _ok(resp: Any) -> Any:
    """Raise `_send`'s error dict as a ToolError; pass any other response through.

    A tool with an output schema (a `schemas/` model as its return type) has every
    successful result validated against that schema, so the `{"error", "detail", ...}`
    dict `_send` returns would fail validation. Raised, it becomes an isError result,
    which the SDK does not validate, and the agent still reads the backend detail.
    """
    if _is_error(resp):
        raise ToolError(_error_text(resp))
    return resp


def compact_output(fn):
    """Serialize an UNSTRUCTURED tool's result as compact JSON.

    For a tool registered with structured_output=False, FastMCP turns a returned dict or
    model into text with indent=2, which on these large payloads is ~40% whitespace: a
    one-symbol situate was 35.9K characters of JSON delivered as 63K, and a five-symbol one
    (292K) went over Claude Code's tool-result limit (2026-11-02 prod test). Same
    serializer, no indent. Put it UNDER @mcp.tool(...); functools.wraps keeps the
    signature and docstring FastMCP reads. A str or content block passes through as is.
    """
    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        result = await fn(*args, **kwargs)
        if result is None or isinstance(result, (str, ContentBlock)):
            return result
        return TextContent(type="text", text=pydantic_core.to_json(result, fallback=str).decode())
    return wrapper


def client_is_chatgpt() -> bool:
    """True while serving a request from the ChatGPT plugin (/mcp?client=chatgpt)."""
    return mcp._is_chatgpt()
