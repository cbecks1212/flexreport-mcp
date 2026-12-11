"""Market data tools: technical indicators, intraday outliers, after-hours bars, earnings calendar, market status."""

import json
from datetime import datetime
from typing import Annotated, Any, Literal, Optional
from zoneinfo import ZoneInfo

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import mcp, _send, _ok
from schemas.market_data import (
    AftermarketResult,
    EarningsAnnouncementsResult,
    EarningsMoveResult,
    IntradayOutlierResult,
    MarketOpenResult,
    QuotesResult,
    TechnicalIndicatorResult,
    TechnicalSnapshotResult,
)

# Same values as Sector / MarketCapType in tools/earnings_season.py. Not imported from there:
# importing that module here would register its tools ahead of their place in tools/__init__.
_Sector = Literal[
    "Basic Materials", "Communication Services", "Consumer Cyclical", "Consumer Defensive", "Energy",
    "Financial Services", "Healthcare", "Industrials", "Real Estate", "Technology", "Utilities",
]
_MarketCapType = Literal["Micro-cap", "Small-cap", "Medium-cap", "Large-cap", "Mega-cap"]
SnapshotIndicator = Literal[
    "sma", "ema", "rsi", "macd", "bollinger_bands", "adx", "atr", "obv",
    "stoch", "mfi", "cci", "mom", "roc", "willr", "sar", "aroon",
]
QuoteField = Literal["price", "change", "change_percent", "volume", "timestamp"]
_SignalFlag = Annotated[Optional[bool], Field(description="Filter on this stored signal flag. Omit to not filter on it.")]


@mcp.tool(annotations=ToolAnnotations(title="Get Technical Indicator Data", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_technical_indicator_data(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AAPL\" (see list_options(\"tickers\")).")],
    indicator: Annotated[str, Field(description="Indicator name from list_options(\"technical_indicators\"), e.g. \"rsi\".")],
    start_date: Annotated[str, Field(description="Inclusive start date, YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")],
    end_date: Annotated[str, Field(description="Inclusive end date, YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")],
) -> TechnicalIndicatorResult:
    """Fetch a historical technical-indicator series for a symbol over a date range.

    Call `list_options("technical_indicators")` first for valid indicator names. An
    unknown symbol returns 404 and an unknown indicator returns 400 listing valid values.

    Returns `rows`, one record per trading day ordered by date (columns beyond
    date/symbol/close vary by indicator), or an empty list when there's no data in the range.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    rows = _ok(await _send(
        ctx, "GET", "/technical-indicator-endpoint",
        params={
            "symbol": symbol,
            "indicator": indicator,
            "start_date": start_date,
            "end_date": end_date,
        },
    ))
    return TechnicalIndicatorResult(rows=rows)


@mcp.tool(annotations=ToolAnnotations(title="Get Technical Snapshot", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_technical_snapshot(
    ctx: Context,
    symbols: Annotated[
        Optional[list[str]],
        Field(description="Only these tickers, e.g. [\"AAPL\", \"MSFT\"] (max 200). Omit to screen the universe.",
              max_length=200),
    ] = None,
    sectors: Annotated[
        Optional[list[_Sector]],
        Field(description="Only these sectors, e.g. [\"Technology\", \"Energy\"]. Omit for all 11."),
    ] = None,
    marketcap_types: Annotated[
        Optional[list[_MarketCapType]],
        Field(description="Only these market-cap buckets, e.g. [\"Large-cap\", \"Mega-cap\"]. Omit for all five."),
    ] = None,
    sp_index: Annotated[
        Optional[bool],
        Field(description="true = only S&P 500 members; false = only non-members. Omit for both."),
    ] = None,
    indicators: Annotated[
        Optional[list[SnapshotIndicator]],
        Field(description="Indicator columns to return. Omit for the server default: sma, rsi, macd, atr, obv."),
    ] = None,
    price_above_50_sma: _SignalFlag = None,
    price_above_200_sma: _SignalFlag = None,
    sma_50_above_200: _SignalFlag = None,
    rsi_overbought: _SignalFlag = None,
    rsi_oversold: _SignalFlag = None,
    macd_buy: _SignalFlag = None,
    limit: Annotated[
        Optional[int],
        Field(description="Max rows (1-500; server default 50). Set it to at least the number of symbols passed.",
              ge=1, le=500),
    ] = None,
) -> TechnicalSnapshotResult:
    """Latest daily technical indicators for many symbols in one call, or a screen of the universe by sector, market cap, S&P 500 membership and stored signal flags.

    Use this for the latest values across several symbols, or to screen. Use
    get_technical_indicator_data only for one symbol's history over a date range, or for
    symbols listed in `not_covered`. Do not loop get_technical_indicator_data over symbols
    or indicators to get latest values.

    Every argument is optional; unset ones are left out of the request. Filters given
    together are ANDed. The signal flags (price_above_50_sma, price_above_200_sma,
    sma_50_above_200, rsi_overbought, rsi_oversold, macd_buy) filter on flags stored with
    the snapshot, e.g. rsi_oversold=true for oversold names.

    `indicators` picks the columns: sma, ema, rsi, macd, bollinger_bands, adx, atr, obv,
    stoch, mfi, cci, mom, roc, willr, sar, aroon. Omitted, the server returns sma, rsi,
    macd, atr, obv.

    Rows are largest market cap first, up to `limit` (server default 50, max 500). When
    passing `symbols`, set `limit` to at least the number of symbols passed, or the
    smallest names are cut.

    Returns the endpoint's response as is: {"rows", "not_covered"}. A row is {symbol,
    sector, industry, marketcap_type, as_of_date, close} plus the requested indicator
    columns.
    - is_50_sma_higher / is_200_sma_higher are TRUE when that SMA is ABOVE the close, i.e.
      the price is BELOW its average. Do not read them as "price above SMA".
    - not_covered lists requested symbols with no snapshot row.

    A 422 means an argument failed validation. A 401 means the sign-in expired (your MCP
    client re-runs OAuth). A 429 means the rate limit or the plan quota was hit. Requires
    auth (your MCP client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body: dict[str, Any] = {}
    if symbols:
        body["symbols"] = symbols
    if sectors:
        body["sectors"] = sectors
    if marketcap_types:
        body["marketcap_types"] = marketcap_types
    if indicators:
        body["indicators"] = indicators
    # False is a real filter for every bool below, so test for None
    flags = {
        "sp_index": sp_index,
        "price_above_50_sma": price_above_50_sma,
        "price_above_200_sma": price_above_200_sma,
        "sma_50_above_200": sma_50_above_200,
        "rsi_overbought": rsi_overbought,
        "rsi_oversold": rsi_oversold,
        "macd_buy": macd_buy,
    }
    body.update({k: v for k, v in flags.items() if v is not None})
    if limit is not None:
        body["limit"] = limit

    resp = await _send(ctx, "POST", "/technical-snapshot", json=body)
    if isinstance(resp, dict) and "HTTP 422" in str(resp.get("error", "")):
        detail = resp.get("detail")
        if detail not in (None, "") and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        raise ToolError(
            "/technical-snapshot rejected the arguments (HTTP 422): check symbols (max 200), sectors and "
            "marketcap_types (exact enum values), indicators (listed in the tool description) and limit (1-500)."
            + (f" Backend detail: {str(detail)[:1000]}" if detail not in (None, "") else "")
        )
    data = _ok(resp)
    if not isinstance(data, dict):
        raise ToolError(f"Unexpected /technical-snapshot response: {str(data)[:500]}")
    return TechnicalSnapshotResult.model_validate(data)


@mcp.tool(annotations=ToolAnnotations(title="Get Quotes", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_quotes(
    ctx: Context,
    symbols: Annotated[
        list[str],
        Field(description="Tickers to quote, e.g. [\"AAPL\", \"VOD.L\", \"^GSPC\"] (1-25).",
              min_length=1, max_length=25),
    ],
    fields: Annotated[
        Optional[list[QuoteField]],
        Field(description="Quote fields to return: price, change, change_percent, volume, timestamp. Omit for all."),
    ] = None,
) -> QuotesResult:
    """Current price and change vs the prior close for up to 25 US/UK tickers in one call.

    Use this for "quote X", "price of X" or "how is X trading". `delay_status` says
    whether the quotes are real time, delayed or closed (closed = the last session's
    final quote). Every requested symbol comes back in either `quotes` or `errors`, the
    latter with a reason. UK .L prices are in pence.

    To keep watching prices live ("stream / watch / live quotes"), use stream_quotes
    instead. For history use
    get_technical_indicator_data (daily) or detect_intraday_outlier_jumps (today's tape).

    Returns {as_of, delay_status, quotes, errors}. A quote is {event, symbol, price,
    change, change_percent, volume, timestamp, delay_status}; fields not requested are
    left out.

    A 422 means an argument failed validation. A 401 means the sign-in expired (your MCP
    client re-runs OAuth). A 429 means the rate limit or the plan quota was hit. Requires
    auth (your MCP client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body: dict[str, Any] = {"symbols": symbols}
    if fields:
        body["fields"] = fields

    resp = await _send(ctx, "POST", "/quotes", json=body)
    if isinstance(resp, dict) and "HTTP 422" in str(resp.get("error", "")):
        detail = resp.get("detail")
        if detail not in (None, "") and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        raise ToolError(
            "/quotes rejected the arguments (HTTP 422): check symbols (1-25 tickers) and fields "
            "(price, change, change_percent, volume, timestamp)."
            + (f" Backend detail: {str(detail)[:1000]}" if detail not in (None, "") else "")
        )
    data = _ok(resp)
    if not isinstance(data, dict):
        raise ToolError(f"Unexpected /quotes response: {str(data)[:500]}")
    return QuotesResult.model_validate(data)


@mcp.tool(annotations=ToolAnnotations(title="Detect Intraday Outlier Jumps", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def detect_intraday_outlier_jumps(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AAPL\".")],
    frequency: Annotated[
        Literal["one_minute", "five_minute", "thirty_minute", "one_hour", "four_hour"],
        Field(description="Intraday bar size; list_options(kind=\"intraday_frequency\") lists the supported values."),
    ] = "one_minute",
    zscore_threshold: Annotated[
        float,
        Field(description="Daily-sigma cutoff for flagging a bar: higher = stricter (fewer, more extreme flags), "
                          "lower = more sensitive.", gt=0),
    ] = 2.0,
) -> IntradayOutlierResult:
    """Live look at TODAY's intraday tape, flagging outlier price jumps.

    Pulls today's intraday bars for `symbol` (US/Eastern trading day) live at the given
    `frequency` and flags each bar whose move is a statistical outlier versus the stock's
    own daily-return volatility — i.e. bars where |z-score| of the move exceeds
    `zscore_threshold`. Use it for a quick "is the stock making an abnormal intraday move
    right now?" read.

    Synchronous — returns the flagged bars directly (no task id to poll). Returns a
    404-style error if no intraday data is available yet (e.g. before the market opens or
    for an uncovered symbol).

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    return _ok(await _send(
        ctx, "GET", "/detect-intraday-outlier-jumps",
        params={"symbol": symbol, "frequency": frequency, "zscore_threshold": zscore_threshold},
    ))


@mcp.tool(annotations=ToolAnnotations(title="Get Aftermarket Data", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_aftermarket_data(
    ctx: Context,
    symbols: Annotated[
        list[str],
        Field(description="Covered tickers, e.g. [\"AAPL\", \"MSFT\"].", min_length=1),
    ],
    start_datetime: Annotated[
        Optional[str],
        Field(description="Inclusive lower bound on bar time, ET wall-clock ISO-8601 "
                          "(\"2026-06-24T16:00:00\"). Omit for 00:00:00 today ET."),
    ] = None,
    end_datetime: Annotated[
        Optional[str],
        Field(description="Inclusive upper bound on bar time, ET wall-clock ISO-8601. "
                          "Omit for 23:59:59 today ET."),
    ] = None,
) -> AftermarketResult:
    """Query STORED after-hours 15-minute bars (open/high/low/close/volume) for symbols.

    Returns the extended-hours bars the backend has captured for `symbols` — one row per
    symbol per 15-minute bar, 16:00-20:00 ET, ordered by symbol then bar time DESC (so the
    first row per symbol is the latest bar). This is the recorded aftermarket tape, NOT a
    live feed; it is polled every 15 minutes from 16:30 ET through the evening, so a bar
    can lag the wall clock by up to ~15 minutes. For a live intraday read of the regular
    session use `detect_intraday_outlier_jumps` instead.

    Leave both datetimes off for "today's aftermarket tape". An empty `bars` list means no
    bars were captured in the window (e.g. before 16:30 ET, or on a non-trading day) — not
    an error.

    Requires auth (your MCP client attaches the OAuth bearer automatically). Rate-limited
    to 300/minute per user server-side.
    """
    body: dict[str, Any] = {"symbols": symbols}
    if start_datetime:
        body["start_datetime"] = start_datetime
    if end_datetime:
        body["end_datetime"] = end_datetime
    bars = _ok(await _send(ctx, "POST", "/get-aftermarket-data", json=body))
    return AftermarketResult(bars=bars)


@mcp.tool(annotations=ToolAnnotations(title="Predict Post-Earnings Move", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def predict_earnings_move(
    ctx: Context,
    symbols: Annotated[list[str], Field(description="Tickers to score, e.g. [\"AAPL\", \"NVDA\"].", min_length=1)],
) -> EarningsMoveResult:
    """
    Predict how big a stock's move will be when it next reports earnings. For each symbol, returns
    its next earnings date (today or later) and `expected_move`: the expected absolute move of the
    reaction session as a log return (0.05 is about 5%; size only, no direction). For context,
    `hist_move_mean` / `hist_move_n` give the stock's own average reaction over its past reports and
    how many reports that covers. Symbols with no scheduled report come back in
    `no_upcoming_earnings_symbols`; uncovered tickers in `not_supported_symbols`.
    """
    rows = _ok(await _send(
        ctx, "POST", "/predict-earnings-announcement-move", json={"symbols" : symbols }
    ))
    # The backend returns each symbol's latest scored report, plus a trailing
    # {"not_supported_symbols": [...]} row when some tickers are uncovered.
    not_supported = next((r["not_supported_symbols"] for r in rows if "not_supported_symbols" in r), [])
    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    # A latest report dated before today is a past one: no upcoming report is scored yet.
    predictions = [r for r in rows if "symbol" in r and (r.get("earnings_date") or "") >= today]
    scored = {r["symbol"].upper() for r in predictions}
    unsupported = {s.upper() for s in not_supported}
    return EarningsMoveResult(
        predictions=predictions,
        not_supported_symbols=not_supported,
        no_upcoming_earnings_symbols=[s for s in symbols if s.upper() not in scored | unsupported],
    )


@mcp.tool(annotations=ToolAnnotations(title="List Earnings Announcements", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def list_earnings_announcements(
    ctx: Context,
    start_date: Annotated[
        Optional[str],
        Field(description="Window start, YYYY-MM-DD; defaults to today. Other formats return 422.",
              pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ] = None,
    end_date: Annotated[
        Optional[str],
        Field(description="Window end, YYYY-MM-DD; defaults to today. Other formats return 422.",
              pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ] = None,
    symbols: Annotated[Optional[list[str]], Field(description="Limit to these tickers, e.g. [\"AAPL\",\"MSFT\"].")] = None,
    industry: Annotated[Optional[list[str]], Field(description="Industry values from list_sub_industries([...]).")] = None,
    sector: Annotated[Optional[list[str]], Field(description="Sector values from list_options(\"sectors\").")] = None,
    market_cap: Annotated[
        Optional[list[str]],
        Field(description="Market-cap buckets: \"Small-cap\", \"Medium-cap\", \"Large-cap\", \"Mega-cap\"."),
    ] = None,
) -> EarningsAnnouncementsResult:
    """List scheduled earnings announcements within a date window, Flexreport names only.

    Omit both dates for "who reports today". Results are restricted to Flexreport's
    covered universe, so symbols outside coverage are dropped silently.

    The optional filters are AND-ed together. `sector`, `industry`, and `market_cap` are
    validated against fixed enums server-side; invalid values return a 422, so source them
    from the tools named in their descriptions rather than guessing.

    Returns `announcements` (empty list when nothing matches); values are strings and
    "nan" means not available yet.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    body: dict[str, Any] = {}
    if start_date:
        body["start_date"] = start_date
    if end_date:
        body["end_date"] = end_date
    if symbols:
        body["symbols"] = symbols
    if industry:
        body["industry"] = industry
    if sector:
        body["sector"] = sector
    if market_cap:
        body["market_cap"] = market_cap
    announcements = _ok(await _send(
        ctx, "POST", "/list-upcoming-earnings-announcements", json=body
    ))
    return EarningsAnnouncementsResult(announcements=announcements)

@mcp.tool(annotations=ToolAnnotations(title="Check Market Open Status", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def is_market_open(
    ctx: Context,
    exchange: Annotated[
        str,
        Field(description="Exchange code, e.g. \"NYSE\", \"NASDAQ\", \"LSE\" or an ISO MIC like \"XNYS\" "
                          "(not full names; case does not matter). NYSE is right for US equities."),
    ] = "NYSE",
) -> MarketOpenResult:
    """Check whether an exchange is currently open — a cheap routing helper.

    Returns `is_open`, a single boolean. An unknown exchange code is an error.

    Use it to route between the market-hours tools: when the market is CLOSED,
    extended-hours data lives in `get_aftermarket_data`;
    when OPEN, `detect_intraday_outlier_jumps` gives the live intraday read.
    No auth required.

    Unsure which exchange a ticker trades on? `get_company_snapshot` returns an
    `exchange` field whose value can be passed here as-is.
    """
    is_open = _ok(await _send(
        ctx, "GET", "/is-market-open", params={"exchange" : exchange}, require_auth=False
    ))
    return MarketOpenResult(is_open=is_open)
