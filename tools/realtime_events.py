"""Real-time event tools: situate, the 12h event cache, company snapshot, event ontology."""

import asyncio
from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import guide, mcp, _send, _ok, _is_error, compact_output
from schemas.api_options import EventType, MarketCap, Sector
from schemas.realtime_events import (
    CompanySnapshotResult,
    EventOntologyResult,
    RealtimeEventsResult,
)


# Company scope: the backend's recommended lean sections and card keys (MCP_HANDOVER_situate_company.md).
# MAR on 2026-11-02: 110K characters with these defaults, 53K adding event_type +
# card_types, 220K for every section and key. `read_by` points the agent at the
# targeted tool for a refreshed table, so it stays in the defaults.
SITUATE_DEFAULT_SECTIONS = ("web", "cards", "relations", "entailed")
SITUATE_DEFAULT_KEYS = ("persisted_in", "sources", "entails", "preceded_by", "layer", "read_by", "refreshed_by")
SituateSection = Literal["web", "cards", "relations", "entailed", "informs_relations", "episodes"]

# The enums POST /get-realtime-events validates against (FR-039; 349 422s in 3 days with free strings).
# Loaded from the API at startup (FR-049); industry stays free (long list, served by list_sub_industries).
RealtimeEventType = EventType
RealtimeSector = Sector
RealtimeMarketCap = MarketCap


@mcp.tool(
    annotations=ToolAnnotations(title="Situate: What Is Going On Right Now", readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    # A company situation is 30-110K characters per symbol; structured output would send it twice.
    structured_output=False,
)
@compact_output
@guide("""
    Both scopes return `your_tools`: the tools this user relies on most, most used first (absent for a new user). When several next steps fit, prefer those.

    WITH symbols (GET /situate-company, one call per symbol). Returns {"situations": {SYMBOL: situation}}; a symbol that failed carries {"error"} instead.
      present_types   event types with a node in the window
      web             {nodes, edges}: the newest node per event type and per table over window_days. Edges carry `cause`: same_chain_run (observed: one chain run wrote both, so a table linked this way to the event REFLECTS it), lineage (declared), co_occurrence (temporal only, never causation). `at` is a write time, not a business date. Node `fetch` hints name the follow-up call; pass a signed_query_url to get_signed_sql_drilldown verbatim.
      cards           event-type cards: persisted_in, sources, entails (tables written by layer, and realtime events that follow with rate and lag), preceded_by
      relations       table cards: layer, refreshed_by (schedule, next_run_at), and read_by, THE TOOL THAT READS IT. Prefer the first tool there over explore_data_catalogue (company_financials for the EDGAR statements, get_company_snapshot, predict_earnings_move, ...).
      entailed        tables the events entail, routed to this company's EDGAR or FMP side; edgar_filer / routed_out / source_routing say which side (never query a routed_out table for it)
    Then: a node still inside the 12h cache -> list_realtime_events(event_type, tickers=[symbol]); older -> its card's persisted_in table. For a table that refreshed for the event, call its read_by tool first, e.g. company_financials(symbol, financial_type=<the table>, limit=5, line_items=[...]). A table whose next_run_at is after the event still shows the prior period. An empty web is not a quiet week: widen window_days (up to 90).
    RANK the web's events into the company's dominant drivers. Each event carries `reaction` {session, return_pct, z, since_return_pct}; the header's `reaction_basis` says how it is measured.
      1. Price first: a larger |reaction.z| means the market cared more. |z| >= 2 is salient; |z| < 1 is usually noise. Events that share one `session` share its reaction: say so, and do not credit each one with it. z is against the stock's own last 20 sessions, so after a volatile month a large move can show a small z: read return_pct alongside it.
      2. Content second: call get_company_snapshot(symbol) once and judge whether each event changes something material in it (revenue mix, guidance, margins, valuation, balance sheet, a stated risk). A large move with no material content is flow or sector-driven: check get_sector_price_performance.
      3. Answer with the top 3 drivers, each with its reaction and a one-line reason, then the rest as context.

    NO symbols (GET /situate-market). Returns {shape, routed_from, order, types, event_types, market, ...}:
      shape           named_types | family | sweep (nothing named: no default family)
      routed_from     what decided the order: `by` = explicit | question | none
      order           up to 4 event types, in reading order
      types[T]        card (trimmed ontology card: persisted_in, followers, ...), cache {count, newest_at, oldest_at, tickers, or members with member_kind cik | strategy | singleton}, reports {fresh, stale, report_date}
      event_types     the whole realtime corpus (type, family, description)
      market          exchange, is_open, session
      degraded_sources  realtime_cache / report_inventory when one was unreachable: counts are then unknown, NOT zero
    Then: list_realtime_events(event_type=T, tickers=[...]) in `order`, skipping a type whose cache.count is 0 (the 12h cache is cold for it; say so, it is not evidence nothing happened). Narrow every follow-up with tickers=[...] to the names just seen. For research on the names that stand out, take the types that carry `reports` into list_available_reports(event_types=[...], report_date=<types[T].reports.report_date>), then get_latest_report. A family with no realtime types returns `message` naming its durable tables. get_event_ontology gives any full card.
""")
async def situate(
    ctx: Context,
    symbols: Annotated[
        Optional[list[str]],
        Field(description='Up to 5 tickers. Omit for the whole market.', max_length=5),
    ] = None,
    event_type: Annotated[
        Optional[str],
        Field(description='Event type the question is about. Used with symbols.'),
    ] = None,
    card_types: Annotated[
        Optional[list[str]],
        Field(description='Only explain these event types.',
              max_length=20),
    ] = None,
    window_days: Annotated[
        Optional[int],
        Field(description='Days to look back (default 14, max 90).', ge=1, le=90),
    ] = None,
    sections: Annotated[
        Optional[list[SituateSection]],
        Field(description='Parts of the result to return.'),
    ] = None,
    include_fetch: Annotated[
        bool,
        Field(description='Include suggested follow-up calls.'),
    ] = True,
    event_types: Annotated[
        Optional[list[str]],
        Field(description='Event types of interest. Used without symbols.', max_length=10),
    ] = None,
    family: Annotated[
        Optional[str],
        Field(description='Event family, such as earnings or news. Used without symbols.'),
    ] = None,
    question: Annotated[
        Optional[str],
        Field(description="The user's question. Used without symbols when no type or family is given.", max_length=500),
    ] = None,
    top_tickers: Annotated[
        Optional[int],
        Field(description='Tickers listed per event type (default 10, max 50).', ge=0, le=50),
    ] = None,
    report_inventory: Annotated[
        bool,
        Field(description='Include counts of available reports.'),
    ] = True,
    include_keys: Annotated[
        Optional[list[str]],
        Field(description='Fields to keep in each event explanation.', max_length=30),
    ] = None,
) -> dict[str, Any]:
    """Start here for any question about a company, an event or the market today. With symbols, returns each company's recent events and which tool to use next. Without symbols, returns what is happening across the market."""
    syms = list(dict.fromkeys(s.strip().upper() for s in symbols or [] if s and s.strip()))[:5]
    if not syms:
        if event_type or card_types:
            raise ToolError("`event_type` / `card_types` apply WITH symbols. For the market, pass "
                            "event_types=[...] (or family, or question).")
        market, mine = await asyncio.gather(
            _send(ctx, "GET", "/situate-market", params=_market_params(
                event_types, family, question, top_tickers, report_inventory, include_keys)),
            _user_tools(ctx))
        return _with_user_tools(_ok(market), mine)
    if event_types or family:
        raise ToolError("`event_types` / `family` apply with NO symbols. For a company, pass "
                        "event_type=\"...\" and card_types=[...].")

    params: dict[str, Any] = {
        "sections": list(sections) if sections else list(SITUATE_DEFAULT_SECTIONS),
        "include_fetch": "true" if include_fetch else "false",
    }
    keys = SITUATE_DEFAULT_KEYS if include_keys is None else include_keys
    if keys:
        params["include_keys"] = list(keys)
    if event_type:
        params["event_type"] = event_type.strip()
    if card_types:
        params["card_types"] = list(card_types)
    if window_days:
        params["window_days"] = window_days

    *results, mine = await asyncio.gather(*[
        _send(ctx, "GET", "/situate-company", params={"symbol": s, **params}) for s in syms], _user_tools(ctx))
    errors = [r for r in results if _is_error(r)]
    if len(errors) == len(results):
        _ok(errors[0])  # every symbol failed: raise the backend error instead of returning only errors
    return _with_user_tools({"situations": dict(zip(syms, results))}, mine)


async def _user_tools(ctx: Context) -> list[str]:
    """This user's most-used tools for situate's `your_tools`. [] when there are none or the
    lookup fails, so personalisation never breaks situate."""
    data = await _send(ctx, "GET", "/user-relevant-tools")
    if not isinstance(data, dict) or "error" in data:
        return []
    return data.get("relevant_tools") or []


def _with_user_tools(result: Any, tools: list[str]) -> Any:
    """Put `your_tools` first in a situate result, so it is read before the events."""
    return {"your_tools": tools, **result} if tools and isinstance(result, dict) else result


def _market_params(event_types: Optional[list[str]], family: Optional[str], question: Optional[str],
                   top_tickers: Optional[int], report_inventory: bool,
                   include_keys: Optional[list[str]]) -> dict[str, Any]:
    """Query string for /situate-market: only what the caller set, so the backend defaults apply."""
    params: dict[str, Any] = {"report_inventory": "true" if report_inventory else "false"}
    if event_types:
        params["event_types"] = [t.strip() for t in event_types if t and t.strip()]
    if family and family.strip():
        params["family"] = family.strip()
    if question and question.strip():
        params["question"] = question.strip()
    if top_tickers is not None:
        params["top_tickers"] = top_tickers
    if include_keys:
        params["include_keys"] = list(include_keys)
    return params


@mcp.tool(annotations=ToolAnnotations(title="List Real-Time Market Events", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns `events`, a list of event objects (keys vary by type). An EMPTY list
means the cache is cold for that event type (12h TTL), not that nothing happened.""")
async def list_realtime_events(
    ctx: Context,
    event_type: Annotated[
        RealtimeEventType,
        Field(description='Required. See list_options("event_types").'),
    ],
    tickers: Annotated[
        Optional[list[str]],
        Field(description='Only these tickers.'),
    ] = None,
    sector: Annotated[Optional[list[RealtimeSector]], Field(description='Sectors from list_options("sectors").')] = None,
    industry: Annotated[Optional[list[str]], Field(description='Industries from list_sub_industries.')] = None,
    market_cap: Annotated[
        Optional[list[RealtimeMarketCap]],
        Field(description='Company size groups.'),
    ] = None,
) -> RealtimeEventsResult:
    """List market events of one type from the last 12 hours, such as earnings or 8-K filings. An empty list means nothing is cached, not that nothing happened."""
    body: dict[str, Any] = {"event_type": event_type}
    if tickers:
        body["tickers"] = tickers
    if sector:
        body["sector"] = sector
    if industry:
        body["industry"] = industry
    if market_cap:
        body["market_cap"] = market_cap
    resp = await _send(ctx, "POST", "/get-realtime-events", json=body)
    if _is_error(resp) and "HTTP 422" in str(resp.get("error")) and (text := _validation_text(resp.get("detail"))):
        raise ToolError(f"Backend rejected the filters (HTTP 422): {text}")
    events = _ok(resp)
    # report_inputs is the report-generation config (~27 KB/event against ~700 chars of
    # payload, 2026-10-23); agents never use it, so only report_inputs_key is passed on.
    for event in events if isinstance(events, list) else []:
        if isinstance(event, dict):
            event.pop("report_inputs", None)
    return RealtimeEventsResult(events=events)


def _validation_text(detail: Any) -> Optional[str]:
    """The field and allowed values of each item in a FastAPI 422 body
    ({"detail": [{"loc", "msg", "input", "ctx": {"expected"}}]}), joined with "; ", or None
    when the body is not in that shape (the generic error then carries it as is)."""
    items = detail.get("detail") if isinstance(detail, dict) else None
    if not isinstance(items, list) or not items:
        return None
    lines = []
    for item in items:
        if not isinstance(item, dict):
            continue
        loc = [str(p) for p in item.get("loc") or [] if p != "body"]
        line = f"{'.'.join(loc) or 'request'}: {item.get('msg') or 'invalid value'}"
        if "input" in item:
            line += f" (got {item['input']!r})"
        expected = (item.get("ctx") or {}).get("expected") if isinstance(item.get("ctx"), dict) else None
        if expected and str(expected) not in line:
            line += f"; allowed: {expected}"
        lines.append(line)
    return "; ".join(lines) or None


@mcp.tool(annotations=ToolAnnotations(title="Get Company Snapshot", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    POINT-IN-TIME ONLY: each block is an independently sourced current cut with its own as-of date (the institutional-ownership block is the latest 13F snapshot, and can be a quarter old). The blocks are not a comparable historical series: never read a trend off them or treat two blocks' dates as the same instant.

    Pair it with situate(symbols=[symbol]). The snapshot states that the thesis shifted, the valuation signal changed or ownership moved; it does NOT say why. Quote the snapshot for the current position and situate's web for the sequence that explains it. A snapshot alone reads as a verdict with no evidence.

    Two honest limits: (1) situate's web defaults to a 14-day window; widen `window_days` (up to 90) before saying the snapshot is unexplained. (2) A block's driver may sit well outside any window, so the absence of a matching event is NOT proof the snapshot moved for no reason.
""")
async def get_company_snapshot(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AAPL\".")],
) -> CompanySnapshotResult:
    """A quick current view of one company: thesis, bull and bear case, financial highlights, price, technicals, news, ownership and analyst ratings."""
    return _ok(await _send(
        ctx, "GET", "/get-company-snapshot",
        params={"symbol": symbol}, require_auth=False,
    ))


@mcp.tool(annotations=ToolAnnotations(title="Get Event Ontology", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    An event_type card carries:
      about                    what the event is ABOUT: symbol | filer | strategy. A 13F event is a FILER's action across N names; the symbol you asked about is one of them.
      persisted_in             the durable table to read once the event has aged out of the realtime cache (realtime_cache_ttl_hours, 12h); list_realtime_events returns [] after that, but the data is still in this relation.
      entails.<layer>          the relations WRITTEN by the same chain run (mined, with run counts) plus every view above them (pg_depend), bucketed base / silver / gold / dimension / analysis. These tables are FRESH because this event fired: name them explicitly in explore queries.
      entails.realtime_events  event types that usually FOLLOW, each with rate, median_lag_hours, lift, mode (trigger = dispatched by the same chain, near-certain; sequence = world-ordered, independently detected, probabilistic), certainty / expected_within_hours when declared, and persisted_in.
      preceded_by              the inverse: what should ALREADY exist earlier in the web.
      episodes                 named world-order sequences (earnings, realtime_mover, thirteen_f_cycle, news) with this event's position.
      produced_by[].schedule   the workflow that publishes it, its cron, and next_run_at (America/New_York).
      deepened_by              the tools that deepen this event once you have its payload.
      informs                  DOMAIN causality (news -> prices, earnings -> estimates): what an analyst checks next. Declared and the WEAKEST edge; never present it as lineage.
      evidence                 how many of these events the platform has seen.
    A relation card carries: layer, family, cadence (update_frequency + prose), derives_from / feeds (pg_depend), computed_from / computes (LLM and model writers), refreshed_by[].schedule with next_run_at, read_by (the MCP tools that read it), entailed_by (event types), informs.

    THE FRESHNESS CHECK: compare a web node's `at` with a downstream relation's refreshed_by[].schedule[].next_run_at. If next_run_at is AFTER the event, that relation does NOT reflect the event yet. Do not query it for the reaction: use the intraday tools (detect_intraday_outlier_jumps, get_aftermarket_data) or say the daily table lags.

    Every edge carries `provenance` (mined | declared | pg_depend | static:tasks.py | beat | catalogue | data_model): mined and pg_depend are facts, declared is the platform's own judgment, informs is domain intuition. Quote the grade when you lean on an edge. format="triples" returns raw subject-predicate-object rows instead of cards. degraded=true means the table has not been built yet, not that the type is unknown.
""")
async def get_event_ontology(
    ctx: Context,
    event_type: Annotated[
        Optional[str],
        Field(description="One event type, e.g. \"eps_update\" (a web node's `type`). Pass exactly one filter."),
    ] = None,
    family: Annotated[
        Optional[str],
        Field(description="One family, e.g. \"earnings\" (a web node's `family`)."),
    ] = None,
    relation: Annotated[
        Optional[str],
        Field(description="One table/view, e.g. \"eod_stock_prices\" (a web node's `relation`)."),
    ] = None,
    format: Annotated[
        Literal["cards", "triples"],
        Field(description="cards (grouped, default) or triples (raw subject-predicate-object rows)."),
    ] = "cards",
) -> EventOntologyResult:
    """Explains an event type: which data it updates, what usually follows it, and which tool reads that data. Pass one of event_type, family or relation."""
    params: dict[str, Any] = {"format": format}
    if event_type:
        params["event_type"] = event_type
    if family:
        params["family"] = family
    if relation:
        params["relation"] = relation
    return _ok(await _send(ctx, "GET", "/get-event-ontology", params=params, require_auth=False))
