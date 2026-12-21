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
        Field(description="Tickers to situate, e.g. [\"MAR\"] (max 5; one backend call each, in parallel). "
                          "Omit for the whole market.", max_length=5),
    ] = None,
    event_type: Annotated[
        Optional[str],
        Field(description="WITH symbols: the realtime event type the question is about, e.g. \"financials_release\" "
                          "for a 10-Q/10-K, \"ir_publication\" for a deck, \"8k_release\". Its card is returned even "
                          "when it has no node in the window. Valid values: list_options(\"event_types\")."),
    ] = None,
    card_types: Annotated[
        Optional[list[str]],
        Field(description="WITH symbols: return cards only for these event types instead of every type present; "
                          "entailed and relations shrink with them. E.g. [\"financials_release\"] with event_type. "
                          "Same values as event_type (list_options(\"event_types\")); 13F cards are "
                          "13f_new, 13f_exited, 13f_significant_position_change.",
              max_length=20),
    ] = None,
    window_days: Annotated[
        Optional[int],
        Field(description="WITH symbols: event-web look-back in days (default 14, max 90).", ge=1, le=90),
    ] = None,
    sections: Annotated[
        Optional[list[SituateSection]],
        Field(description="WITH symbols: sections to return (default web, cards, relations, entailed). Add episodes "
                          "for the episode definitions; informs_relations is the largest and least targeted."),
    ] = None,
    include_fetch: Annotated[
        bool,
        Field(description="WITH symbols: keep each web node's `fetch` hint (the follow-up call and, on data updates, "
                          "a signed_query_url for get_signed_sql_drilldown). false shrinks the web 2-4x."),
    ] = True,
    event_types: Annotated[
        Optional[list[str]],
        Field(description="NO symbols: the realtime event types the question is about, in the order named, e.g. "
                          "[\"ir_publication\"] for decks, [\"13f_exited\"] for hedge-fund exits. Step 1 of the "
                          "order is the first. Valid values: list_options(\"event_types\").", max_length=10),
    ] = None,
    family: Annotated[
        Optional[str],
        Field(description="NO symbols, no type named: one family whose episode is walked in order — earnings, news, "
                          "market_movement, institutional_ownership, analyst_activity, strategy, prediction, insider."),
    ] = None,
    question: Annotated[
        Optional[str],
        Field(description="NO symbols: the user's words verbatim, keyword-routed to event types / a family only when "
                          "neither event_types nor family is passed. Naming nothing is a market-wide sweep. "
                          "Ignored with symbols.", max_length=500),
    ] = None,
    top_tickers: Annotated[
        Optional[int],
        Field(description="NO symbols: members listed per event type from the realtime cache, newest first "
                          "(default 10, max 50).", ge=0, le=50),
    ] = None,
    report_inventory: Annotated[
        bool,
        Field(description="NO symbols: include fresh/stale report-plan counts per plan-earning type."),
    ] = True,
    include_keys: Annotated[
        Optional[list[str]],
        Field(description="Fields kept inside each card. With symbols the default is persisted_in, sources, "
                          "entails, preceded_by, layer, read_by, refreshed_by ([] = whole cards; keep read_by: it "
                          "names the tool that reads each table). With no symbols the default is the trimmed "
                          "market card.", max_length=30),
    ] = None,
) -> dict[str, Any]:
    """Orient before answering anything about a company, an event or the market right now. With `symbols`: each company's recent events in order (its event web), what each event type entails, and the tool that reads each refreshed table (`read_by`). Without `symbols`: the market, as up to 4 event types in reading order, with what the 12-hour realtime cache holds and how many reports are ready.

    Call it first for company catch-ups ("what happened at X?", "how did X's quarter look?") and before aiming explore_data_catalogue, list_realtime_events or a report tool at a company. For one event, pass it as both `event_type` and `card_types` (half the payload). With `symbols`, rank the web's events into the company's dominant drivers: price first (larger |reaction.z| = the market cared more; |z| >= 2 salient, |z| < 1 usually noise; events sharing a session share its reaction, so do not credit each; z is against the stock's last 20 sessions, so read return_pct alongside it), then content (one get_company_snapshot(symbol): does the event change revenue mix, guidance, margins, valuation, balance sheet or a stated risk? A large move with no material content is flow or sector-driven: check get_sector_price_performance). Answer with the top 3 drivers, each with its reaction and a one-line reason, then the rest as context. For market questions, name `event_types` or `family` when you can, otherwise pass the user's words as `question`. Screening for new ideas: call get_workflow("stock-screener") first.

    Skip it only for pure enumeration (list_options), fetching an existing report (get_latest_report) or a metric history with no event in it (company_financials; explore_data_catalogue across companies).

    The result carries a `guide`: how to read it and which call comes next. Requires sign-in.
    """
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
async def list_realtime_events(
    ctx: Context,
    event_type: Annotated[
        RealtimeEventType,
        Field(description="REQUIRED realtime event type from list_options(\"event_types\"), e.g. \"eps_update\", "
                          "\"8k_release\", \"ir_publication\"."),
    ],
    tickers: Annotated[
        Optional[list[str]],
        Field(description="Narrow to these tickers; always set on follow-up calls (an unfiltered call re-pulls the whole cache)."),
    ] = None,
    sector: Annotated[Optional[list[RealtimeSector]], Field(description="Sector values from list_options(\"sectors\").")] = None,
    industry: Annotated[Optional[list[str]], Field(description="Industry values from list_sub_industries([...]).")] = None,
    market_cap: Annotated[
        Optional[list[RealtimeMarketCap]],
        Field(description="Market-cap buckets, e.g. [\"Large-cap\", \"Mega-cap\"]."),
    ] = None,
) -> RealtimeEventsResult:
    """Pull live market events from the backend's Redis-backed cache (12h TTL).

    ===> Call `situate(...)` FIRST. With symbols, its web says which event types fired
    for the company and when — a node older than the 12h cache returns [] here; its
    payload lives in the card's `persisted_in` table instead. With no symbols, its
    `order` says which types to read and its `cache.count` per type says which are
    empty before you call (0 = cold cache, not "nothing happened").
    `list_options("event_types")` enumerates the valid type strings. `event_type` is REQUIRED and
    has no default on purpose: the type is the whole question, and a default
    would answer a different one (eps_update is one slice of the earnings
    family, not the family).

    Then CONNECT THE DOTS: fetch the type asked about and follow the situation
    across its related_events with follow-up calls narrowed by `tickers=[...]`
    to the symbols just seen — e.g. eps_update -> check the intraday tape
    (detect_intraday_outlier_jumps) -> 8k_release -> ir_publication. One hop
    answers most questions; two covers a full earnings cycle. An unfiltered
    follow-up call re-pulls the whole cache.

    Returns `events`, a list of event objects (keys vary by type). An EMPTY list
    means the cache is cold for that event type (12h TTL), not that nothing happened.

    A material event here (eps_update, eps_release, 8k_release, financials_release,
    ir_publication, transcript_update) means the symbol's report is being written from
    it (within minutes; the `report_plan` topic announces each one):
    `list_available_reports(event_types=[<this type>])` says which are already current,
    and get_latest_report returns them in seconds.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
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
    """A point-in-time company snapshot, synchronous and cheap: a company summary (thesis, bull and bear case), a financial overview (variant-perception notes with citations, Piotroski score, valuation signal), price performance and the latest daily technical indicators, the top recent news, institutional ownership by investor type, and analyst ratings with the consensus. The `price_targets` block is decommissioned (always null): never quote a price target from it.

    Use it for a quick current read instead of generating a PDF report, after situate(symbols=[symbol]): the snapshot is the WHAT, situate's event web the WHY. It is not a time series: for trends or "how did this change", use company_financials (one company's statements) or explore_data_catalogue. It holds a fixed set of blocks, so a domain missing here is not a coverage gap (use list_options or explore_data_coverage). The thesis is general research, not personal investment advice.
    """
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
    """The event ontology: what an event type means for everything else. For each type: the tables written when it fires, the events that usually follow (rate, lag), where its payload lives once the 12-hour realtime cache expires (`persisted_in`), which schedule refreshes each table and its `next_run_at`, and which tool reads each table. Synchronous, public, symbol-independent and cacheable: fetch once per event type and reuse it for the conversation.

    For a named company, situate(symbols=[...]) already returns the cards for its events. Call this for a full card, a relation card, a whole family, or the unfiltered graph (~230 KB). Pass exactly one filter for a small card (~5-10 KB): `event_type`, `relation` or `family`; a situate web node's `type`, `relation` and `family` are the join keys.

    Its main use is the freshness check before querying a table for an event's reaction. The result carries a `guide` to the card fields and the check.
    """
    params: dict[str, Any] = {"format": format}
    if event_type:
        params["event_type"] = event_type
    if family:
        params["family"] = family
    if relation:
        params["relation"] = relation
    return _ok(await _send(ctx, "GET", "/get-event-ontology", params=params, require_auth=False))
