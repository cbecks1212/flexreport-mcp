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
from core import MAX_RESPONSE_BYTES, guide, mcp, _inbound_request, _send, _ok, _too_many_requests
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
# stream_quotes only: up to 100 symbols each send an opening snapshot, so its cap is higher.
_QUOTE_MAX_EVENTS_CAP = 500
_QUOTE_MAX_SYMBOLS = 100
# Extra events on top of one opening snapshot per symbol when max_events is omitted.
_QUOTE_DEFAULT_EXTRA_EVENTS = 50

# Parameter types shared by the two stream tools. Out-of-range values are clamped
# in `_read_sse`, not rejected, so the caps are documented rather than enforced.
_Cursor = Annotated[
    Optional[str],
    Field(description='Cursor from the last call. Omit on the first call.'),
]
_MaxEvents = Annotated[
    int,
    Field(description='Stop after this many events (1-200).'),
]
_MaxWait = Annotated[
    int,
    Field(description='Stop waiting after this many seconds (1-55).'),
]
_Topics = Annotated[
    Optional[list[str]],
    Field(description='Event types or families, or report_plan for new reports. Omit for all.'),
]
_Symbols = Annotated[
    Optional[list[str]],
    Field(description='Only these tickers. Omit for all.'),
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
    quote_symbols: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Bounded read of a backend SSE stream.

    Returns {"events": [...], "cursor": <last id seen, matched or not>, "closed": None | reason,
    "elapsed_seconds": n}. `cursor` falls back to the one passed in when no frame carried an id,
    so the agent can always feed it straight back into the next call. Errors come back as
    `_send`'s {"error", "detail"} dict, so callers wrap the result in `_ok(...)`.

    `quote_stream=True` (stream_quotes only) collects `snapshot` / `update` / `error`
    frames in arrival order, counts keepalive frames instead of keeping them, turns a
    429 / 503 into `_quote_stream_error`'s structured error, and returns
    {"events", "closed", "elapsed_seconds", "keepalives", "missing_openings"} (no cursor).
    `max_events` (capped at 500 there) never ends that read while an opening is still
    outstanding: the read stops at `max_events` only once every symbol in `quote_symbols`
    has opened, and otherwise runs until the stream closes or `max_wait_seconds` runs out.
    An opening is a `snapshot` or `error` frame, tracked per upper-cased `symbol`; a
    `snapshot` without a symbol is counted instead, and an `error` without one is a
    stream-wide error, not an opening. Symbols still unopened when the read ends are listed
    in `missing_openings`. If the kept frames pass MAX_RESPONSE_BYTES the read returns a
    "too large" error instead of a cut-down result.
    """
    events_cap = _QUOTE_MAX_EVENTS_CAP if quote_stream else _MAX_EVENTS_CAP
    max_events = max(1, min(int(max_events), events_cap))
    max_wait_seconds = max(1, min(int(max_wait_seconds), _MAX_WAIT_CAP_S))

    # stream_quotes opening bookkeeping (see docstring)
    expected: list[str] = []
    for s in quote_symbols or []:
        if s.upper() not in expected:
            expected.append(s.upper())
    expected_set = set(expected)
    opened: set[str] = set()
    unnamed_openings = 0
    quote_bytes = 0

    def all_opened() -> bool:
        # only symbols that were asked for count, so a stray symbol can't stand in for one
        return len(opened & expected_set) + unnamed_openings >= len(expected)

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
                            quote_bytes += len(frame["data"].encode())
                            if quote_bytes > MAX_RESPONSE_BYTES:
                                return {
                                    "error": f"Result too large (over {MAX_RESPONSE_BYTES // 1_000_000} MB of quote "
                                             f"frames for {len(expected)} symbols) — nothing was returned rather "
                                             "than a cut-down result",
                                    "detail": {"too_large_bytes": quote_bytes, "limit_bytes": MAX_RESPONSE_BYTES,
                                               "events_read": len(events) + 1},
                                    "next_step": "Call stream_quotes again with fewer symbols (split the list "
                                                 "across calls), fewer fields or a shorter max_wait_seconds.",
                                }
                            events.append(data)
                            if kind in ("snapshot", "error"):
                                sym = data.get("symbol") if isinstance(data, dict) else None
                                if isinstance(sym, str) and sym.strip():
                                    opened.add(sym.strip().upper())
                                elif kind == "snapshot":
                                    unnamed_openings += 1
                            # max_events never cuts the openings short: stop on it only once
                            # every symbol has opened; until then the stream close or
                            # max_wait_seconds ends the read.
                            if len(events) >= max_events and all_opened():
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
            "missing_openings": [] if all_opened() else [s for s in expected if s not in opened],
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
    """Listen for new events as they are published. Waits up to 55 seconds. Call again with the returned cursor to keep listening."""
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
@guide("""Returns {"events": [...], "closed": null | reason, "elapsed_seconds": n,
"keepalives": n, "missing_openings": [...]}. `events` holds snapshot, update and
error frames in arrival order, each tagged by `event`; quote frames carry {symbol,
price, change, change_percent, volume, timestamp, delay_status} (fields not
requested are left out). Keepalive frames are dropped and only counted.
delay_status on each event says real time, delayed or closed. UK .L prices are in
pence.

The opening snapshot (or error) for each symbol always comes through in full, even
past max_events: the read stops at max_events only once every symbol has opened.
If the stream closes or max_wait_seconds runs out first, `missing_openings` lists
the symbols still waiting; call again for them. A result too large to return is an
error, never cut short: retry with fewer symbols.

Limits: at most 100 symbols per stream and 3 open streams per user — a 429 means
the stream cap (wait for Retry-After or for another stream to close); a 503 means
the server's stream capacity is full (wait for Retry-After). Either way get_quotes
still works meanwhile.""")
async def stream_quotes(
    ctx: Context,
    symbols: Annotated[
        list[str],
        Field(description='1 to 100 tickers.',
              min_length=1, max_length=_QUOTE_MAX_SYMBOLS),
    ],
    fields: Annotated[
        Optional[list[_QuoteField]],
        Field(description='Price fields to return. Omit for all.'),
    ] = None,
    max_events: Annotated[
        Optional[int],
        Field(description='Stop after this many events once every symbol has opened (1-500). '
                          'Omit for the number of symbols + 50.'),
    ] = None,
    max_wait_seconds: _MaxWait = 30,
) -> QuoteStreamResult:
    """Watch live prices for up to 100 US or UK stocks. Call again to keep watching. For a single price check, use get_quotes."""
    syms = [s.strip() for s in symbols if s and s.strip()]
    if not syms:
        raise ToolError("`symbols` is required — 1-100 tickers, e.g. [\"AAPL\", \"VOD.L\"].")
    params: dict[str, Any] = {"symbols": ",".join(syms)}
    if fields:
        params["fields"] = ",".join(fields)
    if max_events is None:
        max_events = len(syms) + _QUOTE_DEFAULT_EXTRA_EVENTS
    return _ok(await _read_sse(
        ctx, "/quotes/stream", params,
        cursor=None, max_events=max_events, max_wait_seconds=max_wait_seconds,
        quote_stream=True, quote_symbols=syms,
    ))


@mcp.tool(annotations=ToolAnnotations(title="Register Event Subscription", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
@guide("""Returns {subscription_id, filter, cursor, created_at}. `filter` echoes the
normalised filter (topics lower-cased, symbols upper-cased, duplicates dropped);
`cursor` is the position the subscription starts from — only events published
AFTER registration are ever delivered. KEEP the subscription_id: there is no list
endpoint yet, and it is what stream_event_subscription and
delete_event_subscription take.""")
async def register_event_subscription(
    ctx: Context,
    topics: _Topics = None,
    symbols: _Symbols = None,
) -> RegisterSubscriptionResult:
    """Save an event filter so you can read it later without missing events. Returns a subscription_id. Keep it, as subscriptions cannot be listed."""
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
        Field(description='Start from this point instead of the saved one.'),
    ] = None,
    max_events: _MaxEvents = 20,
    max_wait_seconds: _MaxWait = 30,
) -> StreamReadResult:
    """Read new events from a saved subscription, picking up where the last read stopped."""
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
@guide("""Returns {"status": "DELETED", "subscription_id": ...}; any stream still open on it
ends with a `closed` frame within one read cycle (<= 8 s). 404 `unknown
subscription_id` for a missing id or another user's id. Registrations are
rate-limited (30/hour), so delete subscriptions the user is done with rather than
registering fresh ones for every session.""")
async def delete_event_subscription(ctx: Context, subscription_id: _SubscriptionId) -> DeleteSubscriptionResult:
    """Delete a saved event subscription."""
    sid = (subscription_id or "").strip()
    if not sid:
        raise ToolError("`subscription_id` is required — the id returned by register_event_subscription.")
    return _ok(await _send(ctx, "DELETE", f"/event-subscription/{sid}"))
