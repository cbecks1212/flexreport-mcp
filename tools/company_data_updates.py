"""Per-company data-update tools: earnings history, analyst estimates, analyst rating actions and
summary, insider transactions and insider activity. Until these endpoints, the same rows were
reachable only through explore_data_catalogue or a signed drilldown link."""

import json
from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import MAX_RESPONSE_BYTES, _error_text, _is_error, _is_quota, _ok, _send, _too_large, guide, mcp
from schemas.company_data_updates import (
    AnalystEstimateRevisionsResult,
    AnalystEstimatesResult,
    EarningsHistoryResult,
    FlexreportRatingChangesResult,
    InsiderActivitySummaryItem,
    InsiderActivitySummaryResult,
    InsiderTransactionsResult,
    RatingActionsResult,
    RatingSummaryItem,
    RatingSummaryResult,
)
from tools.ir_documents import _TICKER_PATTERN

InsiderSide = Literal["BUY", "SELL", "GRANT", "EXERCISE", "TAX_WITHHOLD", "GIFT_IN", "GIFT_OUT", "OTHER"]
InsiderRole = Literal["ceo", "director", "founder", "ten_pct_owner"]

Symbol = Annotated[str, Field(description="Ticker, e.g. \"CSCO\".", pattern=_TICKER_PATTERN)]

# The four tools that also take `symbols` (the backend accepts up to 200 in one call).
MAX_BATCH_SYMBOLS = 200

OneOfSymbol = Annotated[
    Optional[str],
    Field(description="Ticker, e.g. \"CSCO\". Send symbol OR symbols, not both.", pattern=_TICKER_PATTERN),
]
Symbols = Annotated[
    Optional[list[Annotated[str, Field(pattern=_TICKER_PATTERN)]]],
    Field(description=f"Up to {MAX_BATCH_SYMBOLS} tickers in one call, e.g. [\"CSCO\", \"AAPL\"], instead of "
                      "symbol. Send symbol OR symbols, not both. limit applies to EACH symbol, so use a small limit "
                      "for a long list.",
          min_length=1, max_length=MAX_BATCH_SYMBOLS),
]

# Shared tail for the per-symbol `limit` descriptions of those four tools.
_PER_SYMBOL_LIMIT = (" With symbols, limit applies to EACH symbol: use a small limit for a long list (200 symbols at "
                     "the default limit returns up to 1 MB).")


def _size_text(n: int) -> str:
    """A byte count for a message: "16 MB", "1.5 MB", "500 KB", never "0 MB"."""
    for unit, size in (("MB", 1_000_000), ("KB", 1_000)):
        if n >= size:
            return f"{n / size:.1f}".rstrip("0").rstrip(".") + f" {unit}"
    return f"{n} bytes"


def _payload(resp: Any, path: str, hint: str, symbols: Optional[list[str]] = None) -> Any:
    """The backend's JSON, with 422 and a per-minute 429 raised with a hint (a quota 429, 401 and
    the rest via _ok). For a `symbols` call, a result too large to return is raised with what to
    narrow; it is never cut short."""
    if symbols is not None and _is_error(resp) and _too_large(resp) is not None:
        # _too_large only answers for a dict detail, but stay safe if that ever changes
        detail = resp.get("detail")
        cap = detail.get("limit_bytes") if isinstance(detail, dict) else None
        raise ToolError(
            f"{path} result for {len(symbols)} symbols is over {_size_text(cap or MAX_RESPONSE_BYTES)}, too large to "
            "return, so nothing was returned (results are never cut short). Call again with fewer symbols (split "
            "the list across several calls) or a smaller limit (it applies to each symbol)."
        )
    if _is_error(resp) and not _is_quota(resp):
        err = str(resp.get("error", ""))
        detail = resp.get("detail")
        if detail not in (None, "") and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        suffix = f" Backend detail: {str(detail)[:1000]}" if detail not in (None, "") else ""
        if "HTTP 422" in err:
            raise ToolError(f"{path} rejected the request (HTTP 422): {hint}{suffix}")
        if "HTTP 429" in err:
            raise ToolError(f"{path} is rate-limited to 100 requests/minute per user. " + _error_text(resp))
    return _ok(resp)


def _list(resp: Any, path: str, hint: str, symbols: Optional[list[str]] = None) -> list:
    rows = _payload(resp, path, hint, symbols)
    if not isinstance(rows, list):
        raise ToolError(f"Unexpected {path} response: {str(rows)[:500]}")
    return rows


def _dict(resp: Any, path: str, hint: str) -> dict:
    data = _payload(resp, path, hint)
    if not isinstance(data, dict):
        raise ToolError(f"Unexpected {path} response: {str(data)[:500]}")
    return data


_SYMBOL_HINT = "check symbol (letters and digits, \".\" or \"-\" for share classes) and limit."
_SYMBOLS_HINT = (f"check symbols (1-{MAX_BATCH_SYMBOLS} tickers: letters and digits, \".\" or \"-\" for share "
                 "classes), send symbol or symbols but not both, and limit.")


def _not_covered(symbol: str) -> str:
    return (f"An unknown or uncovered symbol also returns nothing (never a 404), so confirm {symbol} with "
            "list_options(\"tickers\") before reading this as an absence.")


def _symbol_or_symbols(path: str, symbol: Optional[str], symbols: Optional[list[str]]) -> tuple[Optional[str], Optional[list[str]]]:
    """(symbol, None) or (None, symbols), upper-cased; exactly one must be sent (the backend 422s otherwise)."""
    if symbol and symbols:
        raise ToolError(f"{path}: send symbol (one ticker) OR symbols (a list), not both.")
    if symbols:
        return None, [s.strip().upper() for s in symbols]
    if symbol and symbol.strip():
        return symbol.strip().upper(), None
    raise ToolError(f"{path}: send symbol (one ticker) or symbols (a list of 1-{MAX_BATCH_SYMBOLS} tickers).")


def _rows_note(rows: list, symbols: list[str], what: str) -> Optional[str]:
    """The note for a `symbols` call's flat row list: symbols with no rows, and rows with no symbol."""
    seen = {str(r.get("symbol") or "").strip().upper() for r in rows if isinstance(r, dict)}
    unlabelled = sum(1 for r in rows if not (isinstance(r, dict) and str(r.get("symbol") or "").strip()))
    parts = []
    if unlabelled:
        parts.append(f"{unlabelled} rows came back without a symbol, so they cannot be told apart: call again with "
                     "symbol for the companies you need them for.")
    missing = [s for s in symbols if s not in seen]
    if missing and not unlabelled:
        parts.append(f"No {what} on file for {', '.join(missing)}: they may have no analyst coverage. "
                     f"{_not_covered('them')}")
    return " ".join(parts) or None


def _summary_list(resp: Any, path: str, symbols: list[str]) -> list[dict]:
    """A `symbols` call's summaries, one dict per symbol in request order."""
    data = _payload(resp, path, _SYMBOLS_HINT, symbols)
    if not isinstance(data, list) or not all(isinstance(d, dict) for d in data):
        raise ToolError(f"Unexpected {path} response: {str(data)[:500]}")
    if len(data) == len(symbols):
        # the backend answers in request order: label any entry that came back without its symbol
        data = [{**d, "symbol": d.get("symbol") or s} for d, s in zip(data, symbols)]
    return data


def _summaries_note(symbols: list[str], results: list, empty: list[str], what: str) -> Optional[str]:
    """The top-level note for a `symbols` summary call: a count mismatch, and symbols with nothing on file."""
    parts = []
    if len(results) != len(symbols):
        parts.append(f"Asked for {len(symbols)} symbols but {len(results)} summaries came back: match them by "
                     "each result's symbol, not by position.")
    if empty:
        parts.append(f"No {what} on file for {', '.join(empty)}. {_not_covered('them')}")
    return " ".join(parts) or None


@mcp.tool(annotations=ToolAnnotations(title="Get Earnings History", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "limit", "count", "rows", "note"}, newest first. A row is {symbol,
date, status, timing, fiscal_year, fiscal_period, period_ending, eps_actual,
eps_estimated, eps_surprise, revenue_actual, revenue_estimated, revenue_surprise,
beat_flag, eps_yoy_change}.
- status is "upcoming" (the next scheduled report: actuals and surprises are null) or
  "reported". timing is "before_open", "after_close" or null.
- eps_surprise, revenue_surprise and eps_yoy_change are FRACTIONS (0.05 = +5%), not
  percents: multiply by 100 before showing a %.
- beat_flag is "beat", "miss" or "in_line".
- EPS is the adjusted (street) figure the estimate is made on, NOT the GAAP EPS in
  company_financials. Never compare eps_actual with company_financials' EPS.""")
async def get_earnings_history(
    ctx: Context,
    symbol: Symbol,
    limit: Annotated[
        int,
        Field(description="REPORTED quarters to return (1-20, default 8). The next scheduled report, when known, is "
                          "added on top, so up to limit + 1 rows come back.", ge=1, le=20),
    ] = 8,
) -> EarningsHistoryResult:
    """Past earnings results against estimates for one company, and its next report date."""
    symbol = symbol.strip().upper()
    rows = _list(
        await _send(ctx, "POST", "/earnings-history", json={"symbol": symbol, "limit": limit}),
        "/earnings-history", _SYMBOL_HINT,
    )
    note = None
    if not rows:
        note = f"No earnings reports on file for {symbol}. {_not_covered(symbol)}"
    return EarningsHistoryResult(symbol=symbol, limit=limit, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Analyst Estimates", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "symbols", "limit", "count", "rows", "note"}, newest period first. A
row is {symbol, period_end, period_ended, eps_avg, eps_low, eps_high, revenue_avg,
revenue_low, revenue_high, ebitda_avg, net_income_avg, num_analysts_eps,
num_analysts_revenue, eps_yoy_growth, revenue_yoy_growth, est_range_is_modeled}.
- A `symbols` call returns every ticker's rows in one flat list (symbol is null, symbols
  echoes the request): group rows by each row's symbol. limit applies to each symbol.

READING THE NUMBERS:
- Actual vs estimate is worked out by the agent: line an ended quarter up with
  company_financials by period_end to the NEAREST date (they can differ by a day, e.g.
  2025-10-24 vs 2025-10-25), or use get_earnings_history for EPS/revenue surprise.
- EPS here is adjusted; EDGAR EPS in company_financials is GAAP, so comparing the two
  directly misreads a beat as a miss (CSCO: 0.85 GAAP vs 1.03 consensus).
- Growth columns are consensus vs the year-ago quarter's consensus, as FRACTIONS
  (0.05 = +5%).
- eps/revenue low and high are null when est_range_is_modeled: the vendor's band there
  is synthetic.
- For how the consensus has been revised over time, use get_analyst_estimate_revisions.
- A just-ended quarter can be period_ended=true before it is reported.""")
async def get_analyst_estimates(
    ctx: Context,
    symbol: OneOfSymbol = None,
    symbols: Symbols = None,
    limit: Annotated[
        int,
        Field(description='Number of quarters per symbol (default 8).' + _PER_SYMBOL_LIMIT, ge=1, le=20),
    ] = 8,
) -> AnalystEstimatesResult:
    """Analyst forecasts for one company's earnings and revenue, or for up to 200 companies in one call (limit is per company)."""
    path = "/analyst-estimates"
    symbol, symbols = _symbol_or_symbols(path, symbol, symbols)
    if symbols:
        rows = _list(await _send(ctx, "POST", path, json={"symbols": symbols, "limit": limit}),
                     path, _SYMBOLS_HINT, symbols)
        return AnalystEstimatesResult(symbols=symbols, limit=limit, count=len(rows), rows=rows,
                                      note=_rows_note(rows, symbols, "analyst estimates"))
    rows = _list(
        await _send(ctx, "POST", "/analyst-estimates", json={"symbol": symbol, "limit": limit}),
        "/analyst-estimates", _SYMBOL_HINT,
    )
    note = None
    if not rows:
        note = f"No analyst estimates on file for {symbol}: it may have no analyst coverage. {_not_covered(symbol)}"
    return AnalystEstimatesResult(symbol=symbol, limit=limit, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Analyst Estimate Revisions", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "period", "periods", "count", "rows", "note"}, ordered by period_end,
then line_item. A row is {symbol, period_end, line_item, current_value, value_4w_ago,
change_4w_pct, value_13w_ago, change_13w_pct, revisions, last_changed_at, history}; any
field may be null.
- change_4w_pct and change_13w_pct are PERCENTS (2.04 = +2.04%), not fractions.
- revisions counts the changes seen; history is [{as_of, value}], oldest first.
- History starts 2026-12-13 and is captured weekly (Sundays), so 4- and 13-week values
  are null until that much history exists, and a change shows up the week after it
  happens.""")
async def get_analyst_estimate_revisions(
    ctx: Context,
    symbol: Symbol,
    period: Annotated[str, Field(description="quarter = fiscal quarters, annual = fiscal years.")] = "quarter",
    periods: Annotated[int, Field(description="Upcoming fiscal periods, nearest first (1-8, default 4).", ge=1, le=8)] = 4,
    line_items: Annotated[
        Optional[list[str]],
        Field(description="Consensus figures to return, as the API names them, e.g. epsAvg, revenueAvg, "
                          "numAnalystsEps (the default when omitted). A 422 lists the valid names."),
    ] = None,
) -> AnalystEstimateRevisionsResult:
    """How analyst forecasts for one company have changed."""
    symbol = symbol.strip().upper()
    body: dict[str, Any] = {"symbol": symbol}
    if period is not None:
        body["period"] = period
    if periods is not None:
        body["periods"] = periods
    if line_items:
        body["line_items"] = line_items
    rows = _list(
        await _send(ctx, "POST", "/analyst-estimate-revisions", json=body),
        "/analyst-estimate-revisions", _SYMBOL_HINT,
    )
    note = None
    if not rows:
        note = (f"No analyst estimate revisions on file for {symbol}: it may have no analyst coverage. "
                f"{_not_covered(symbol)}")
    return AnalystEstimateRevisionsResult(symbol=symbol, period=period, periods=periods, count=len(rows),
                                          rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Analyst Rating Actions", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "symbols", "count", "rows", "note"}, newest first. A row is {symbol,
date, rating_company, prev_rating, new_rating, action, news_title, publisher, news_url}.
- A `symbols` call returns every ticker's actions in one flat list (symbol is null,
  symbols echoes the request): group rows by each row's symbol. limit applies to each
  symbol.
- action is "upgrade", "downgrade" or "maintain".
- Ratings are in each firm's own words (Overweight, Buy, Outperform...): do not map them
  onto one scale without saying so.
- news_* are null for most actions: only each firm's latest sourced article is on file.""")
async def get_analyst_rating_actions(
    ctx: Context,
    symbol: OneOfSymbol = None,
    symbols: Symbols = None,
    limit: Annotated[
        int,
        Field(description="Actions to return per symbol (1-200, default 25)." + _PER_SYMBOL_LIMIT, ge=1, le=200),
    ] = 25,
) -> RatingActionsResult:
    """Recent analyst upgrades and downgrades for one company, or for up to 200 companies in one call (limit is per company)."""
    path = "/analyst-rating-actions"
    symbol, symbols = _symbol_or_symbols(path, symbol, symbols)
    if symbols:
        rows = _list(await _send(ctx, "POST", path, json={"symbols": symbols, "limit": limit}),
                     path, _SYMBOLS_HINT, symbols)
        return RatingActionsResult(symbols=symbols, count=len(rows), rows=rows,
                                   note=_rows_note(rows, symbols, "analyst rating actions"))
    rows = _list(
        await _send(ctx, "POST", "/analyst-rating-actions", json={"symbol": symbol, "limit": limit}),
        "/analyst-rating-actions", _SYMBOL_HINT,
    )
    note = None
    if not rows:
        note = f"No analyst rating actions on file for {symbol}: it may have no analyst coverage. {_not_covered(symbol)}"
    return RatingActionsResult(symbol=symbol, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Flexreport Rating Changes", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "change", "days", "limit", "count", "rows", "note"}, newest first. A
row is {symbol, flexreport_change, prev_rec, current_rec, conviction_level,
opinionated_view, prev_snapshot, current_snapshot}.
- flexreport_change is "UPGRADE" or "DOWNGRADE".
- Only each symbol's LATEST change in the window is returned, not its full history.

An empty result means no Flexreport rating changes in the window (or an unknown symbol,
never a 404): `note` is set only then.""")
async def get_flexreport_rating_changes(
    ctx: Context,
    symbol: Annotated[
        Optional[str],
        Field(description="Ticker, e.g. \"CSCO\". Omit for every covered symbol.", pattern=_TICKER_PATTERN),
    ] = None,
    change: Annotated[
        Optional[Literal["UPGRADE", "DOWNGRADE"]],
        Field(description="Only upgrades or only downgrades. Omit for both."),
    ] = None,
    days: Annotated[int, Field(description="Look-back window in days (1-365, default 30).", ge=1, le=365)] = 30,
    limit: Annotated[int, Field(description="Rows to return (1-200, default 50).", ge=1, le=200)] = 50,
) -> FlexreportRatingChangesResult:
    """Recent changes to Flexreport's own Buy, Hold and Sell ratings. For Wall Street ratings, use get_analyst_rating_actions."""
    body: dict[str, Any] = {"days": days, "limit": limit}
    if symbol:
        symbol = symbol.strip().upper()
        body["symbol"] = symbol
    else:
        symbol = None
    if change:
        body["change"] = change
    rows = _list(
        await _send(ctx, "POST", "/flexreport-rating-changes", json=body),
        "/flexreport-rating-changes",
        "check symbol (letters and digits, \".\" or \"-\" for share classes), change (UPGRADE or DOWNGRADE), "
        "days (1-365) and limit (1-200).",
    )
    note = None
    if not rows:
        what = {"UPGRADE": "upgrades", "DOWNGRADE": "downgrades"}.get(change or "", "rating changes")
        note = f"No Flexreport {what}{f' for {symbol}' if symbol else ''} in the last {days} days. Widen days (up to 365)"
        note += f" or drop change. {_not_covered(symbol)}" if symbol else " or drop change."
    return FlexreportRatingChangesResult(symbol=symbol, change=change, days=days, limit=limit, count=len(rows),
                                         rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Analyst Rating Summary", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""A `symbol` call returns {"symbol", "consensus_rating", "firm_count", "analysis",
"firms", "note"}. A `symbols` call returns {"symbols", "results", "note"}: results holds one
such summary per symbol, in request order, each with its own symbol (the top-level
single-summary fields are null). limit applies to each symbol.
- firms is [{rating_company, rating, prev_rating, action, date}], most recently active
  first; ratings are in each firm's own words.
- firm_count covers every firm that acted in the year up to the latest action, even when
  limit cuts the list.
- analysis is {date, consensus_rating, summary} or null. It can be months old (CSCO's is
  dated 2025-11-12): report its date, never present it as current.""")
async def get_analyst_rating_summary(
    ctx: Context,
    symbol: OneOfSymbol = None,
    symbols: Symbols = None,
    limit: Annotated[
        int,
        Field(description="Firms to list per symbol (1-100, default 25), most recently active first."
                          + _PER_SYMBOL_LIMIT, ge=1, le=100),
    ] = 25,
) -> RatingSummaryResult:
    """Current analyst ratings and consensus for one company, or for up to 200 companies in one call (limit is per company)."""
    path = "/analyst-rating-summary"
    symbol, symbols = _symbol_or_symbols(path, symbol, symbols)
    if symbols:
        results, empty = [], []
        for item in _summary_list(await _send(ctx, "POST", path, json={"symbols": symbols, "limit": limit}),
                                  path, symbols):
            item = {**item, "firms": item.get("firms") or []}
            if not item["firms"] and not item.get("analysis") and not item.get("consensus_rating"):
                label = item.get("symbol") or "this symbol"
                item["note"] = f"No analyst ratings on file for {label}: it may have no analyst coverage."
                empty.append(str(label))
            results.append(RatingSummaryItem(**item))
        return RatingSummaryResult(symbols=symbols, results=results,
                                   note=_summaries_note(symbols, results, empty, "analyst ratings"))
    data = _dict(
        await _send(ctx, "POST", "/analyst-rating-summary", json={"symbol": symbol, "limit": limit}),
        "/analyst-rating-summary", _SYMBOL_HINT,
    )
    data = {**data, "symbol": data.get("symbol") or symbol, "firms": data.get("firms") or []}
    if not data["firms"] and not data.get("analysis") and not data.get("consensus_rating"):
        data["note"] = f"No analyst ratings on file for {symbol}: it may have no analyst coverage. {_not_covered(symbol)}"
    return RatingSummaryResult(**data)


@mcp.tool(annotations=ToolAnnotations(title="Get Insider Transactions", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "side", "role", "count", "rows", "note"}, newest first. A row is
{transaction_date, filing_date, insider_name, position, is_ceo, is_director, is_founder,
is_ten_pct_owner, side, transaction_code, shares, filing_price, close_price, mkt_value,
shares_owned_after, is_10b5_1, direct_indirect, security, accession, sec_url, footnotes}.

READING THE NUMBERS:
- mkt_value is shares x that day's close for every side: for GRANT/EXERCISE/TAX_WITHHOLD
  it is market value, not money paid.
- footnotes carry weighted-average price ranges and 10b5-1 plan adoption dates; they are
  ~1 KB a row, so keep limit modest (CSCO default = 49 rows, 53 KB).

An empty result means no matching trades by senior insiders in 6 months, or an unknown
symbol (never a 404): `note` is set only then.""")
async def get_insider_transactions(
    ctx: Context,
    symbol: Symbol,
    side: Annotated[
        list[InsiderSide],
        Field(description='Trade types. Default is buys and sells.', min_length=1),
    ] = ["BUY", "SELL"],
    role: Annotated[
        Optional[list[InsiderRole]],
        Field(description="Only insiders with ANY of these roles, e.g. [\"ceo\"]. Omit for every senior insider.",
              min_length=1),
    ] = None,
    limit: Annotated[
        int,
        Field(description="Transactions to return (1-500, default 50). Rows are ~1 KB each: keep it modest.",
              ge=1, le=500),
    ] = 50,
) -> InsiderTransactionsResult:
    """Individual share purchases and sales by company insiders over the last 6 months."""
    symbol = symbol.strip().upper()
    body: dict[str, Any] = {"symbol": symbol, "side": side, "limit": limit}
    if role:
        body["role"] = role
    rows = _list(
        await _send(ctx, "POST", "/insider-transactions", json=body),
        "/insider-transactions",
        "check symbol, side (BUY, SELL, GRANT, EXERCISE, TAX_WITHHOLD, GIFT_IN, GIFT_OUT, OTHER), role (ceo, "
        "director, founder, ten_pct_owner) and limit.",
    )
    note = None
    if not rows:
        who = f" by a {'/'.join(role)}" if role else ""
        note = (f"No {'/'.join(side)} transactions{who} at {symbol} by senior insiders in the last 6 months. Widen "
                "`side` (grants, exercises and tax withholding are left out by default) or drop `role`. "
                f"{_not_covered(symbol)}")
    return InsiderTransactionsResult(symbol=symbol, side=side, role=role, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Insider Activity Summary", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""A `symbol` call returns {"symbol", "quarters", "insiders", "note"}. A `symbols` call
returns {"symbols", "results", "note"}: results holds one such summary per symbol, in
request order, each with its own symbol (the top-level single-summary fields are null).
limit applies to each symbol.
- quarters: [{quarter, buy_count, sell_count, buy_shares, sell_shares, buy_value,
  sell_value, net_value, net_buy_ratio, n_insiders, n_buyers, n_sellers, ceo_bought,
  ceo_sold, dir_buy_count, dir_sell_count, grant_shares, grant_count, first_txn_date,
  last_txn_date}], newest quarter first.
- insiders: [{insider_name, position, is_ceo, is_director, is_founder, is_ten_pct_owner,
  activity, buy_count, sell_count, buy_shares, sell_shares, buy_value, sell_value,
  net_value, net_buy_ratio, grant_shares, first_txn_date, last_txn_date}].
  insiders covers the last 6 months, largest net dollar value first.

READING THE NUMBERS: Buy/sell/net are open-market trades only, valued at market close;
net_buy_ratio runs -1 (all selling) to +1 (all buying). Grants are counted separately
(grant_shares, grant_count) and are not in buy/sell/net.""")
async def get_insider_activity_summary(
    ctx: Context,
    symbol: OneOfSymbol = None,
    symbols: Symbols = None,
    limit: Annotated[
        int,
        Field(description="Quarters to return per symbol (1-36, default 8)." + _PER_SYMBOL_LIMIT, ge=1, le=36),
    ] = 8,
) -> InsiderActivitySummaryResult:
    """Insider buying and selling for one company, summarized by quarter and person, or for up to 200 companies in one call (limit is per company)."""
    path = "/insider-activity-summary"
    symbol, symbols = _symbol_or_symbols(path, symbol, symbols)
    if symbols:
        results, empty = [], []
        for item in _summary_list(await _send(ctx, "POST", path, json={"symbols": symbols, "limit": limit}),
                                  path, symbols):
            item = {**item, "quarters": item.get("quarters") or [], "insiders": item.get("insiders") or []}
            label = item.get("symbol") or "this symbol"
            if not item["quarters"] and not item["insiders"]:
                item["note"] = f"No insider activity on file for {label}."
                empty.append(str(label))
            elif not item["insiders"]:
                item["note"] = (f"No senior-insider activity at {label} in the last 6 months, so `insiders` is empty; "
                                "`quarters` reaches further back.")
            results.append(InsiderActivitySummaryItem(**item))
        return InsiderActivitySummaryResult(symbols=symbols, results=results,
                                            note=_summaries_note(symbols, results, empty, "insider activity"))
    data = _dict(
        await _send(ctx, "POST", "/insider-activity-summary", json={"symbol": symbol, "limit": limit}),
        "/insider-activity-summary", _SYMBOL_HINT,
    )
    data = {**data, "symbol": data.get("symbol") or symbol,
            "quarters": data.get("quarters") or [], "insiders": data.get("insiders") or []}
    if not data["quarters"] and not data["insiders"]:
        data["note"] = f"No insider activity on file for {symbol}. {_not_covered(symbol)}"
    elif not data["insiders"]:
        data["note"] = (f"No senior-insider activity at {symbol} in the last 6 months, so `insiders` is empty; "
                        "`quarters` reaches further back.")
    return InsiderActivitySummaryResult(**data)
