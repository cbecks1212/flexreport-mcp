"""Event subscription tools: push delivery of realtime events over the backend's
Server-Sent Events streams (`/events`, `/event-subscription/{id}`).

A tool call returns once, so the two stream tools are BOUNDED READS: open the SSE
stream with the caller's bearer, collect up to `max_events` matched events or wait
up to `max_wait_seconds`, close the connection, and return the events plus the last
cursor seen. The MCP server keeps no state — subscriptions, filters and saved
cursors all live in the API.
"""

import asyncio
import json
import time
from typing import Annotated, Any, Literal, Optional

import httpx
from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from client import MissingAuthError, auth_headers, get_client
from core import guide, mcp, _inbound_request, _send, _ok, _too_many_requests
from schemas.event_subscriptions import (
    DeleteSubscriptionResult,
    QuoteStreamResult,
    RegisterSubscriptionResult,
    StreamReadResult,
)

# The backend emits a heartbeat every <= 8 s on an idle stream and the ALB idle timeout
# is 60 s; a read timeout comfortably above the heartbeat keeps a quiet stream open
# while a stalled one still fails fast.
_SSE_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0)

# One MCP call is itself one HTTP request through the same ALB, so a bounded read
# must return before the 60 s idle timeout cuts it off.
_MAX_WAIT_CAP_S = 55
_MAX_EVENTS_CAP = 200

# Parameter types shared by the two stream tools. Out-of-range values are clamped
# in `_read_sse`, not rejected, so the caps are documented rather than enforced.
_Cursor = Annotated[
    Optional[str],
    Field(description="The `cursor` returned by the previous read; resume after it. Omit to start at now."),
]
_MaxEvents = Annotated[
    int,
    Field(description=f"Return after this many matched events (clamped to 1-{_MAX_EVENTS_CAP})."),
]
_MaxWait = Annotated[
    int,
    Field(description=f"Return after this many seconds even if fewer events arrived (clamped to 1-{_MAX_WAIT_CAP_S})."),
]
_Topics = Annotated[
    Optional[list[str]],
    Field(description="Event types or families from list_options(\"event_types\") (e.g. \"eps_update\", "
                      "\"earnings\"), plus the stream-only \"report_plan\"; case-insensitive. Omit for every topic."),
]
_Symbols = Annotated[
    Optional[list[str]],
    Field(description="Tickers to listen for (13f_* filer events carry the filer's CIK in the symbol slot). "
                      "Omit for every symbol."),
]
_SubscriptionId = Annotated[
    str,
    Field(description="The `subscription_id` returned by register_event_subscription.", min_length=1),
]


# stream_quotes (GET /quotes/stream). Same values as QuoteField in tools/market_data.py;
# not imported from there, since importing that module here would register its tools
# ahead of their place in tools/__init__.
_QuoteField = Literal["price", "change", "change_percent", "volume", "timestamp"]
_QUOTE_EVENT_KINDS = frozenset({"snapshot", "update", "error"})


def _quote_stream_error(status: int, detail: Any, retry_after: Optional[str]) -> dict[str, Any]:
    """Structured error for a 429 / 503 from GET /quotes/stream, in `_send`'s error-dict shape.

    A 429 there is the 3-open-streams-per-user cap, not a per-minute rate limit, so it
    gets its own next_step rather than `_too_many_requests`' wording (a plan-quota 429,
    if the backend ever sends one, still goes through that helper). A 503 is the
    process-wide stream cap. Both carry the backend detail and Retry-After.
    """
    msg = f"Backend returned HTTP {status}"
    text = detail if isinstance(detail, str) else json.dumps(detail, default=str)
    if status == 429 and "quota" in (text or "").lower():
        return _too_many_requests(msg, detail, retry_after)
    if not retry_after:
        wait = "a little while"
    elif retry_after.strip().isdigit():
        wait = f"{retry_after.strip()} seconds"
    else:
        wait = f"until {retry_after}"
    if status == 429:
        return {
            "error": f"{msg} — too many open quote streams (max 3 per user)",
            "detail": detail,
            "limit": "stream_cap",
            "retry_after": retry_after,
            "next_step": f"Open-stream cap, not a per-minute rate limit: wait {wait}, or until an earlier "
                         "stream_quotes read (or another open quote stream) closes, then call stream_quotes "
                         "again. Use get_quotes for one-off prices meanwhile.",
        }
    return {
        "error": f"{msg} — quote streaming is at capacity",
        "detail": detail,
        "retry_after": retry_after,
        "next_step": f"The server's quote-stream capacity is full: wait {wait} before calling stream_quotes "
                     "again, and use get_quotes for one-off prices meanwhile.",
    }


def _parse_frame(lines: list[str]) -> dict[str, Any]:
    """Assemble one SSE frame from its field lines (the text between blank lines)."""
    frame: dict[str, Any] = {"id": None, "event": None, "data": []}
    for line in lines:
        if not line or line.startswith(":"):
            continue  # comment / keep-alive
        field, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if field == "data":
            frame["data"].append(value)
        elif field in ("id", "event"):
            frame[field] = value
    frame["data"] = "\n".join(frame["data"])
    return frame


async def _read_sse(
    ctx: Context,
    path: str,
    params: dict[str, Any],
    *,
    cursor: Optional[str],
    max_events: int,
    max_wait_seconds: int,
    quote_stream: bool = False,
) -> dict[str, Any]:
    """Bounded read of a backend SSE stream.

    Returns {"events": [...], "cursor": <last id seen, matched or not>, "closed": None | reason,
    "elapsed_seconds": n}. `cursor` falls back to the one passed in when no frame carried an id,
    so the agent can always feed it straight back into the next call. Errors come back as
    `_send`'s {"error", "detail"} dict, so callers wrap the result in `_ok(...)`.

    `quote_stream=True` (stream_quotes only) collects `snapshot` / `update` / `error`
    frames in arrival order, counts keepalive frames instead of keeping them, turns a
    429 / 503 into `_quote_stream_error`'s structured error, and returns
    {"events", "closed", "elapsed_seconds", "keepalives"} (no cursor).
    """
    max_events = max(1, min(int(max_events), _MAX_EVENTS_CAP))
    max_wait_seconds = max(1, min(int(max_wait_seconds), _MAX_WAIT_CAP_S))

    try:
        headers = auth_headers(_inbound_request(ctx), required=True)
    except MissingAuthError as e:
        return {"error": str(e)}
    headers["Accept"] = "text/event-stream"

    events: list[Any] = []
    last_id: Optional[str] = cursor
    closed: Optional[str] = None
    keepalives = 0
    started = time.monotonic()

    try:
        async with asyncio.timeout(max_wait_seconds):
            async with get_client().stream(
                "GET", path, params=params, headers=headers, timeout=_SSE_TIMEOUT
            ) as resp:
                if resp.status_code >= 400:
                    body = await resp.aread()
                    try:
                        detail: Any = json.loads(body)
                    except Exception:
                        detail = body.decode(errors="replace")
                    msg = f"Backend returned HTTP {resp.status_code}"
                    if resp.status_code == 401:
                        msg += " — not authenticated / token expired. Your MCP client should re-run the OAuth sign-in flow."
                    if quote_stream and resp.status_code in (429, 503):
                        return _quote_stream_error(resp.status_code, detail, resp.headers.get("retry-after"))
                    return {"error": msg, "detail": detail}

                pending: list[str] = []
                async for line in resp.aiter_lines():
                    if line.strip():
                        pending.append(line.rstrip("\r"))
                        continue
                    if not pending:
                        continue
                    comment_only = all(p.startswith(":") for p in pending)
                    frame = _parse_frame(pending)
                    pending = []
                    if frame["id"]:
                        last_id = frame["id"]
                    kind = frame["event"]
                    if quote_stream:
                        if kind in _QUOTE_EVENT_KINDS:
                            try:
                                data: Any = json.loads(frame["data"])
                            except Exception:
                                data = {"raw": frame["data"]}
                            if isinstance(data, dict):
                                data.setdefault("event", kind)
                            else:
                                data = {"event": kind, "data": data}
                            events.append(data)
                            if len(events) >= max_events:
                                break
                            continue
                        if kind == "keepalive" or (kind is None and comment_only):
                            keepalives += 1
                            continue
                    if kind == "event":
                        try:
                            events.append(json.loads(frame["data"]))
                        except Exception:
                            events.append({"raw": frame["data"]})
                        if len(events) >= max_events:
                            break
                    elif kind == "closed":
                        try:
                            closed = json.loads(frame["data"]).get("reason") or "closed"
                        except Exception:
                            closed = frame["data"] or "closed"
                        break
                    # heartbeat (and anything unknown): the id above is all we keep
    except TimeoutError:
        pass  # max_wait_seconds elapsed — return what was collected
    except httpx.HTTPError as e:
        if not events and last_id == cursor:
            return {"error": f"Request to backend failed: {e}"}
        # a transport hiccup after some frames: return them, the cursor resumes the rest

    if quote_stream:
        return {
            "events": events,
            "closed": closed,
            "elapsed_seconds": round(time.monotonic() - started, 1),
            "keepalives": keepalives,
        }
    return {
        "events": events,
        "cursor": last_id,
        "closed": closed,
        "elapsed_seconds": round(time.monotonic() - started, 1),
    }


@mcp.tool(annotations=ToolAnnotations(title="Stream Realtime Events (Ad-Hoc)", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    Returns {"events": [...], "cursor": "<last id seen>", "closed": null | reason, "elapsed_seconds": n}. Each event is the object list_realtime_events returns ({event_type, symbol, payload, published_at, id}: summary, thesis impact, significant changes, citations), the moment it publishes.
    There is NO PDF link on an event: its report lands a few minutes later, announced on `report_plan` ({symbol, event_type, planned_at, queued_at, plan_key, report_key}); get_latest_report([symbol]) then returns it (`stale: false`). Stale or missing with no report on the way -> generate_report_for_stock(ticker).
    The cursor advances on heartbeats too (events the filter dropped), so an empty `events` list with a moved cursor is normal on a quiet tape. `closed` set means the server ended the stream: do not reconnect with that id.
    Dashboard delivery: the page calls this tool in its own loop, carrying `cursor` from read to read, and renders each event as it lands; one prompt keeps the stream open. If the page cannot reach this server, run the loop yourself and write each event into the dashboard's shared store.
""")
async def stream_events(
    ctx: Context,
    topics: _Topics = None,
    symbols: _Symbols = None,
    cursor: _Cursor = None,
    max_events: _MaxEvents = 20,
    max_wait_seconds: _MaxWait = 30,
) -> StreamReadResult:
    """Listen for realtime events as they publish: a bounded read of the ad-hoc stream, with the filter passed inline and nothing saved server-side. Returns after `max_events` matched events or `max_wait_seconds` (cap 55 s); call again to keep listening and ALWAYS pass the returned `cursor` back, or the next call starts at "now" and drops what published in between. Omit `cursor` on the first call.

    `topics` (any mix): event types or families from list_options("event_types"), plus the stream-only `report_plan` topic, a frame each time a symbol's new report is published (then get_latest_report([symbol]) returns it). `symbols`: tickers (13f_* filer events carry the filer's CIK). Neither = everything; an unknown topic is a 422 listing the allowed values.

    For a live-streaming ask, the default delivery is a dashboard (in Claude, an Artifact) whose page loops this call with its cursor; stream into chat only when asked. Screening the stream for ideas: get_workflow("stock-screener") first. For a subscription that resumes by itself, use register_event_subscription. Requires sign-in. The result carries a `guide`.
    """
    params: dict[str, Any] = {}
    if topics:
        params["topics"] = [t.strip() for t in topics if t and t.strip()]
    if symbols:
        params["symbols"] = [s.strip() for s in symbols if s and s.strip()]
    if cursor:
        params["cursor"] = cursor
    return _ok(await _read_sse(
        ctx, "/events", params,
        cursor=cursor, max_events=max_events, max_wait_seconds=max_wait_seconds,
    ))


@mcp.tool(annotations=ToolAnnotations(title="Stream Quotes", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def stream_quotes(
    ctx: Context,
    symbols: Annotated[
        list[str],
        Field(description="Tickers to watch, e.g. [\"AAPL\", \"VOD.L\", \"^GSPC\"] (1-25); sent as one "
                          "comma-separated `symbols` parameter.",
              min_length=1, max_length=25),
    ],
    fields: Annotated[
        Optional[list[_QuoteField]],
        Field(description="Quote fields to return: price, change, change_percent, volume, timestamp. Omit for all."),
    ] = None,
    max_events: _MaxEvents = 50,
    max_wait_seconds: _MaxWait = 30,
) -> QuoteStreamResult:
    """Watch live prices for up to 25 US/UK tickers — a bounded read of the backend's
    quote stream (`GET /quotes/stream`, SSE). Use this for "stream / watch / live
    quotes"; for a one-off price use get_quotes.

    THE LOOP: call repeatedly to keep watching prices; each call opens with a snapshot
    of every symbol, then updates as quotes change (about every 15 s while the market is
    open). A call returns after `max_events` events or `max_wait_seconds` (cap 55 s),
    whichever comes first, and always closes its stream. When the market is closed only
    snapshots and keepalives arrive, so use get_quotes instead.

    Returns {"events": [...], "closed": null | reason, "elapsed_seconds": n,
    "keepalives": n}. `events` holds snapshot, update and error frames in arrival
    order, each tagged by `event`; quote frames carry {symbol, price, change,
    change_percent, volume, timestamp, delay_status} (fields not requested are left
    out). Keepalive frames are dropped and only counted. delay_status on each event says
    real time, delayed or closed. UK .L prices are in pence.

    Limits: at most 25 symbols per stream and 3 open streams per user — a 429 means
    the stream cap (wait for Retry-After or for another stream to close); a 503 means
    the server's stream capacity is full (wait for Retry-After). Either way get_quotes
    still works meanwhile. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    syms = [s.strip() for s in symbols if s and s.strip()]
    if not syms:
        raise ToolError("`symbols` is required — 1-25 tickers, e.g. [\"AAPL\", \"VOD.L\"].")
    params: dict[str, Any] = {"symbols": ",".join(syms)}
    if fields:
        params["fields"] = ",".join(fields)
    return _ok(await _read_sse(
        ctx, "/quotes/stream", params,
        cursor=None, max_events=max_events, max_wait_seconds=max_wait_seconds,
        quote_stream=True,
    ))


@mcp.tool(annotations=ToolAnnotations(title="Register Event Subscription", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
async def register_event_subscription(
    ctx: Context,
    topics: _Topics = None,
    symbols: _Symbols = None,
) -> RegisterSubscriptionResult:
    """Save a realtime-event filter server-side and get a `subscription_id` whose
    stream resumes where the last read stopped (`POST /register-subscription`).

    For a live-streaming ask, the default is a dashboard (in Claude, an Artifact) that
    loops stream_events itself — see stream_events. Register a subscription when the
    user wants a saved filter that resumes across sessions.

    Returns {subscription_id, filter, cursor, created_at}. `filter` echoes the
    normalised filter (topics lower-cased, symbols upper-cased, duplicates dropped);
    `cursor` is the position the subscription starts from — only events published
    AFTER registration are ever delivered. KEEP the subscription_id: there is no list
    endpoint yet, and it is what stream_event_subscription and
    delete_event_subscription take.

    `topics` / `symbols` as in stream_events: event types and families from
    list_options("event_types") plus the stream-only `report_plan` topic; an empty
    body listens to everything. Same vocabulary rules — `report_plan` for "stream
    full research as it is minted", a family for "everything earnings-related",
    symbols for a watchlist. 30 registrations/hour per user; delete what you no
    longer need. The stream keeps ~2,000 entries (several days at current volume): a
    subscription idle longer than that resumes at the oldest entry and may have
    missed events.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    body: dict[str, Any] = {}
    if topics:
        body["topics"] = [t.strip() for t in topics if t and t.strip()]
    if symbols:
        body["symbols"] = [s.strip() for s in symbols if s and s.strip()]
    return _ok(await _send(ctx, "POST", "/register-subscription", json=body))


@mcp.tool(annotations=ToolAnnotations(title="Stream Event Subscription (Resumable)", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
@guide("""
    An `event` item is the full realtime event: use it directly. To hand over research, call get_latest_report([symbol]) first (batch up to 50 symbols); only if it comes back stale or missing with no report on the way, a generate_report_for_stock(ticker) note. A `report_plan` item means the symbol's new report was just published: get_latest_report([symbol]) returns it.
""")
async def stream_event_subscription(
    ctx: Context,
    subscription_id: _SubscriptionId,
    cursor: Annotated[
        Optional[str],
        Field(description="Override the saved position for this one connection (not persisted). "
                          "Omit to resume where the last read stopped."),
    ] = None,
    max_events: _MaxEvents = 20,
    max_wait_seconds: _MaxWait = 30,
) -> StreamReadResult:
    """Read the next events on a saved subscription (from register_event_subscription): a bounded read that resumes from the position saved when the previous read closed, so repeated calls see every matching event exactly once, with no cursor bookkeeping. Same result shape and limits as stream_events (`max_events`, `max_wait_seconds` up to 55 s); `cursor` only overrides the saved position for one read.

    For a dashboard, prefer the ad-hoc stream_events loop: a subscription read can stall. An empty `events` list means nothing matched in the window. `closed` = "subscription deleted" means stop reconnecting. 404 covers both a missing id and another user's id. Requires sign-in.
    """
    sid = (subscription_id or "").strip()
    if not sid:
        raise ToolError("`subscription_id` is required — the id returned by register_event_subscription.")
    params: dict[str, Any] = {}
    if cursor:
        params["cursor"] = cursor
    return _ok(await _read_sse(
        ctx, f"/event-subscription/{sid}", params,
        cursor=cursor, max_events=max_events, max_wait_seconds=max_wait_seconds,
    ))


@mcp.tool(annotations=ToolAnnotations(title="Delete Event Subscription", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
async def delete_event_subscription(ctx: Context, subscription_id: _SubscriptionId) -> DeleteSubscriptionResult:
    """Remove a saved event subscription (`DELETE /event-subscription/{subscription_id}`).

    Returns {"status": "DELETED", "subscription_id": ...}; any stream still open on it
    ends with a `closed` frame within one read cycle (<= 8 s). 404 `unknown
    subscription_id` for a missing id or another user's id. Registrations are
    rate-limited (30/hour), so delete subscriptions the user is done with rather than
    registering fresh ones for every session.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    sid = (subscription_id or "").strip()
    if not sid:
        raise ToolError("`subscription_id` is required — the id returned by register_event_subscription.")
    return _ok(await _send(ctx, "DELETE", f"/event-subscription/{sid}"))
