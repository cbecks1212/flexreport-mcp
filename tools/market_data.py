"""Market data tools: technical indicators, intraday outliers, after-hours bars, earnings calendar, market status."""

import json
from datetime import datetime
from typing import Annotated, Any, Literal, Optional
from zoneinfo import ZoneInfo

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import MAX_RESPONSE_BYTES, _ok, _send, _too_large, guide, mcp
from schemas.api_options import MarketCap, Sector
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

# Loaded from the API at startup (FR-049), like Sector / MarketCapType in tools/earnings_season.py.
_Sector = Sector
_MarketCapType = MarketCap
SnapshotIndicator = Literal[
    "sma", "ema", "rsi", "macd", "bollinger_bands", "adx", "atr", "obv",
    "stoch", "mfi", "cci", "mom", "roc", "willr", "sar", "aroon",
]
QuoteField = Literal["price", "change", "change_percent", "volume", "timestamp"]
_SignalFlag = Annotated[Optional[bool], Field(description="Filter on this stored signal flag. Omit to not filter on it.")]


@mcp.tool(annotations=ToolAnnotations(title="Get Technical Indicator Data", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns `rows`, one record per trading day ordered by date (columns beyond
date/symbol/close vary by indicator), or an empty list when there's no data in the range.""")
async def get_technical_indicator_data(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AAPL\" (see list_options(\"tickers\")).")],
    indicator: Annotated[str, Field(description="Indicator name from list_options(\"technical_indicators\"), e.g. \"rsi\".")],
    start_date: Annotated[str, Field(description="Inclusive start date, YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")],
    end_date: Annotated[str, Field(description="Inclusive end date, YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")],
) -> TechnicalIndicatorResult:
    """Daily history of one technical indicator for one stock."""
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
@guide("""Returns the endpoint's response as is: {"rows", "not_covered"}. A row is {symbol,
sector, industry, marketcap_type, as_of_date, close} plus the requested indicator
columns.
- is_50_sma_higher / is_200_sma_higher are TRUE when that SMA is ABOVE the close, i.e.
  the price is BELOW its average. Do not read them as "price above SMA".
- not_covered lists requested symbols with no snapshot row.""")
async def get_technical_snapshot(
    ctx: Context,
    symbols: Annotated[
        Optional[list[str]],
        Field(description="Only these tickers, e.g. [\"AAPL\", \"MSFT\"] (max 200). Omit to screen the universe.",
              max_length=200),
    ] = None,
    sectors: Annotated[
        Optional[list[_Sector]],
        Field(description='Sectors to include. Omit for all.'),
    ] = None,
    marketcap_types: Annotated[
        Optional[list[_MarketCapType]],
        Field(description='Company size groups. Omit for all.'),
    ] = None,
    sp_index: Annotated[
        Optional[bool],
        Field(description='true: S&P 500 only. false: all others. Omit for both.'),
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
    """Latest technical indicators for many stocks at once, or screen for stocks by sector, size or signal."""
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
@guide("""Returns {as_of, delay_status, quotes, errors}. A quote is {event, symbol, price,
change, change_percent, volume, timestamp, delay_status}; fields not requested are
left out. Up to 100 symbols per call. A result too large to return comes back as
an error, never cut off: call again with fewer symbols.""")
async def get_quotes(
    ctx: Context,
    symbols: Annotated[
        list[str],
        Field(description="Tickers to quote, e.g. [\"AAPL\", \"VOD.L\", \"^GSPC\"] (1-100).",
              min_length=1, max_length=100),
    ],
    fields: Annotated[
        Optional[list[QuoteField]],
        Field(description="Quote fields to return: price, change, change_percent, volume, timestamp. Omit for all."),
    ] = None,
) -> QuotesResult:
    """Current price and daily change for up to 100 US or UK stocks."""
    body: dict[str, Any] = {"symbols": symbols}
    if fields:
        body["fields"] = fields

    resp = await _send(ctx, "POST", "/quotes", json=body)
    if _too_large(resp):
        raise ToolError(
            f"The /quotes result for {len(symbols)} symbols is over {MAX_RESPONSE_BYTES // 1_000_000} MB — too "
            "large to return, so nothing was returned rather than a cut-off list. Call get_quotes again with "
            "fewer symbols (split the list into smaller batches)."
        )
    if isinstance(resp, dict) and "HTTP 422" in str(resp.get("error", "")):
        detail = resp.get("detail")
        if detail not in (None, "") and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        raise ToolError(
            "/quotes rejected the arguments (HTTP 422): check symbols (1-100 tickers) and fields "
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
    """Find unusually large price moves in a stock today."""
    return _ok(await _send(
        ctx, "GET", "/detect-intraday-outlier-jumps",
        params={"symbol": symbol, "frequency": frequency, "zscore_threshold": zscore_threshold},
    ))


@mcp.tool(annotations=ToolAnnotations(title="Get Aftermarket Data", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns the extended-hours bars the backend has captured for `symbols` — one row per
symbol per 15-minute bar, 16:00-20:00 ET, ordered by symbol then bar time DESC (so the
first row per symbol is the latest bar). This is the recorded aftermarket tape, NOT a
live feed; it is polled every 15 minutes from 16:30 ET through the evening, so a bar
can lag the wall clock by up to ~15 minutes. For a live intraday read of the regular
session use `detect_intraday_outlier_jumps` instead.""")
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
    """After-hours price bars for US stocks, updated every 15 minutes."""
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
    """Estimate how far a stock may move at its next earnings report. Size only, not direction."""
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
@guide("""Returns `announcements` (empty list when nothing matches); values are strings and
"nan" means not available yet.""")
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
    sector: Annotated[Optional[list[str]], Field(description='Sector to include.')] = None,
    market_cap: Annotated[
        Optional[list[str]],
        Field(description="Market-cap buckets: \"Small-cap\", \"Medium-cap\", \"Large-cap\", \"Mega-cap\"."),
    ] = None,
) -> EarningsAnnouncementsResult:
    """List companies scheduled to report earnings in a date range."""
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
@guide("""Returns `is_open`, a single boolean. An unknown exchange code is an error.""")
async def is_market_open(
    ctx: Context,
    exchange: Annotated[
        str,
        Field(description="Exchange code, e.g. \"NYSE\", \"NASDAQ\", \"LSE\" or an ISO MIC like \"XNYS\" "
                          "(not full names; case does not matter). NYSE is right for US equities."),
    ] = "NYSE",
) -> MarketOpenResult:
    """Check whether a stock exchange is open now."""
    is_open = _ok(await _send(
        ctx, "GET", "/is-market-open", params={"exchange" : exchange}, require_auth=False
    ))
    return MarketOpenResult(is_open=is_open)
