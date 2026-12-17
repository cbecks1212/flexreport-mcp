"""Sector performance tools: price returns, share volume, valuation, beta, analyst rating actions and
forward consensus growth rolled up by sector — how each of the 11 sectors has moved, whether trading
activity in it is rising or falling, how richly it trades, and which way analysts and estimates lean."""

import json
from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import mcp, _send
from schemas.sector_performance import (
    EarningsCallThemesResult,
    SectorBetaResult,
    SectorEstimateGrowthResult,
    SectorEstimateRevisionsResult,
    SectorPricePerformanceResult,
    SectorRatingActionsResult,
    SectorRealizedVolatilityResult,
    SectorValuationResult,
    SectorVolumePerformanceResult,
)
from tools.earnings_season import _COUNTRY_PATTERN, MarketCapType, Sector, SpIndexFilter
from tools.ir_documents import _rows

SectorsFilter = Annotated[
    Optional[list[Sector]],
    Field(description="Only these sectors, e.g. [\"Technology\", \"Energy\"]. Omit for all 11."),
]

ValuationRatio = Literal[
    "priceToEarningsRatio", "priceToBookRatio", "priceToSalesRatio", "priceToFreeCashFlowRatio",
    "priceToOperatingCashFlowRatio", "evToEBITDA", "evToSales", "evToFreeCashFlow", "evToOperatingCashFlow",
    "earningsYield", "freeCashFlowYield", "dividendYield",
]


def _sector_rows(resp: Any, path: str, hint: str) -> list:
    """The backend's list; 422 raised with `hint`, 429 / 401 / other errors raised via _rows."""
    if isinstance(resp, dict) and "HTTP 422" in str(resp.get("error", "")):
        detail = resp.get("detail")
        if detail not in (None, "") and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        raise ToolError(
            f"{path} rejected the filters (HTTP 422): {hint}"
            + (f" Backend detail: {str(detail)[:1000]}" if detail not in (None, "") else "")
        )
    return _rows(resp, path)


def _empty_note(what: str, body: dict[str, Any]) -> str:
    set_filters = {k: v for k, v in body.items() if k != "limit"}
    scope = f"the filters {json.dumps(set_filters)}" if set_filters else "the request"
    return (f"No {what} matched {scope}. This is a valid answer, not an error. Drop a filter to widen it; "
            "if no filters are set, the sector data may not have been built yet.")


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Price Performance", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_price_performance(
    ctx: Context,
    sectors: SectorsFilter = None,
    sp_index: SpIndexFilter = None,
) -> SectorPricePerformanceResult:
    """Price returns by sector over 1 day, 1 week, 1 month, 3 months, 6 months, 12 months and the year to date. Each row gives both the median company's return and the market-cap-weighted return. Use it for questions like "which sectors are leading this month" or "how has Energy done YTD, S&P 500 vs the rest".

    Both filters are optional. sp_index=true covers only S&P 500 members, false covers only
    companies outside the S&P 500, and leaving it out covers all of them. Unset filters are
    left out of the request.

    Returns {"filters", "count", "rows", "note"}, one row per sector. A row is {sector,
    universe, as_of, n_symbols, median_return_1d … _ytd, mcap_weighted_return_1d … _ytd}
    (windows 1d, 1w, 1m, 3m, 6m, 12m, ytd).
    - Returns are in PERCENT, NOT fractions: 1.25 = +1.25%, -3.4 = -3.4%. Show them as they
      are; do not multiply by 100.
    - The median shows the typical company. The market-cap-weighted figure is driven by the
      largest names. When the two differ a lot, a few mega-caps are carrying (or dragging)
      the sector.
    - as_of is the date the returns are measured to. n_symbols is the number of companies
      behind the row.

    FLOW: pair with get_sector_volume_performance to see whether a move came on rising volume.
    Use get_earnings_season_cohort(sector=...) to find the companies behind a move.

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body: dict[str, Any] = {}
    if sectors:
        body["sectors"] = list(dict.fromkeys(sectors))
    if sp_index is not None:  # False is a real filter (outside the S&P 500), so test for None
        body["sp_index"] = sp_index
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-price-performance", json=body),
        "/sector-price-performance",
        "check sectors (exact sector names) and sp_index (a boolean).",
    )
    note = _empty_note("sector price performance", body) if not rows else None
    return SectorPricePerformanceResult(filters=body, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Volume Performance", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_volume_performance(
    ctx: Context,
    sectors: SectorsFilter = None,
    marketcap_types: Annotated[
        Optional[list[MarketCapType]],
        Field(description="Only these market-cap buckets, e.g. [\"Small-cap\", \"Micro-cap\"]. Omit for all five."),
    ] = None,
    limit: Annotated[
        int,
        Field(description="How many of the most recent dates to return (1-252, default 1 = latest only).", ge=1, le=252),
    ] = 1,
) -> SectorVolumePerformanceResult:
    """Share volume (shares traded) for US listings, by sector and market-cap bucket, over one-week, one-month, three-month, six-month and one-year windows. Each window also shows the change against the window before it. Use it for questions like "is trading in small-cap Tech picking up" or "where is volume drying up".

    Every filter is optional. Filters given together are ANDed (e.g. sectors=["Technology"] +
    marketcap_types=["Small-cap"]). Unset filters are left out of the request. limit counts
    dates, not rows: each date has one row per sector and market-cap bucket matched.

    Returns {"filters", "count", "rows", "note"}, one row per (date, sector,
    marketcap_type). A row is {date, sector, marketcap_type, one_week, one_month,
    three_months, six_months, one_year, one_week_pct, one_month_pct, three_months_pct,
    six_months_pct, one_year_pct}.
    - one_week … one_year are share volume over that window.
    - *_pct is the PERCENT change against the window just before it of the same length (e.g.
      the last month vs the month before): 12.5 = +12.5%. Show it as it is; do not multiply
      by 100.

    FLOW: pair with get_sector_price_performance to see whether price moves came on rising
    or falling volume.

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body: dict[str, Any] = {}
    if sectors:
        body["sectors"] = list(dict.fromkeys(sectors))
    if marketcap_types:
        body["marketcap_types"] = list(dict.fromkeys(marketcap_types))
    body["limit"] = limit
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-volume-performance", json=body),
        "/sector-volume-performance",
        "check sectors and marketcap_types (exact enum values) and limit (1-252).",
    )
    note = _empty_note("sector volume rows", body) if not rows else None
    return SectorVolumePerformanceResult(filters=body, count=len(rows), rows=rows, note=note)


def _valuation_body(
    sectors: Optional[list[str]] = None,
    sp_index: Optional[bool] = None,
    marketcap_types: Optional[list[str]] = None,
    countries: Optional[list[str]] = None,
    ratios: Optional[list[str]] = None,
) -> dict[str, Any]:
    """The /sector-valuation request body: only the filters that were set, duplicates removed."""
    body: dict[str, Any] = {}
    if sectors:
        body["sectors"] = list(dict.fromkeys(sectors))
    if sp_index is not None:  # False is a real filter (outside the S&P 500), so test for None
        body["sp_index"] = sp_index
    if marketcap_types:
        body["marketcap_types"] = list(dict.fromkeys(marketcap_types))
    if countries:
        body["countries"] = list(dict.fromkeys(c.strip().upper() for c in countries))
    if ratios:
        body["ratios"] = list(dict.fromkeys(ratios))
    return body


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Valuation", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_valuation(
    ctx: Context,
    sectors: SectorsFilter = None,
    sp_index: SpIndexFilter = None,
    marketcap_types: Annotated[
        Optional[list[MarketCapType]],
        Field(description="Only these market-cap buckets, e.g. [\"Large-cap\", \"Mega-cap\"]. Omit for all five."),
    ] = None,
    countries: Annotated[
        Optional[list[Annotated[str, Field(pattern=_COUNTRY_PATTERN)]]],
        Field(description="Only companies in these countries, as 2-letter ISO codes, e.g. [\"US\"]. Omit for all."),
    ] = None,
    ratios: Annotated[
        Optional[list[ValuationRatio]],
        Field(description="Only these ratios, e.g. [\"priceToEarningsRatio\", \"evToEBITDA\", \"freeCashFlowYield\"]. "
                          "Omit for all 12."),
    ] = None,
) -> SectorValuationResult:
    """Valuation by sector: the p25 / median / p75 of each valuation ratio across the sector's companies, one row per (sector, ratio). Use it for questions like "is Tech expensive?", "which sectors are cheap?" or "do S&P 500 Energy names trade at a premium to the rest?".

    Every filter is optional; filters given together are ANDed. sp_index=true covers only
    S&P 500 members, false only companies outside the S&P 500, and leaving it out covers
    both. Unset filters are left out of the request. ratios defaults to all 12:
    priceToEarningsRatio, priceToBookRatio, priceToSalesRatio, priceToFreeCashFlowRatio,
    priceToOperatingCashFlowRatio, evToEBITDA, evToSales, evToFreeCashFlow,
    evToOperatingCashFlow, earningsYield, freeCashFlowYield, dividendYield.

    Returns {"filters", "count", "rows", "note"}. A row is {sector, ratio, n_symbols,
    n_in_stats, p25, median, p75, as_of_date}.
    - Values are trailing-twelve-month (TTM).
    - Multiples (priceTo*, evTo*) are plain multiples: 18.5 = 18.5x. They are summarised
      over companies with a POSITIVE value only, so loss-makers are left out.
    - n_symbols counts every company with a value for the ratio; n_in_stats counts the ones
      the quartiles cover. A low n_in_stats / n_symbols means many loss-makers: the multiple
      describes only the profitable part of the sector.
    - Yields (earningsYield, freeCashFlowYield, dividendYield) are FRACTIONS, NOT percents:
      0.05 = 5%. Multiply by 100 before showing a %. They keep their sign (negative
      yields are included).
    - ETFs, funds and inactive names are excluded.

    FLOW: pair with get_sector_price_performance (is a leader also expensive?).

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body = _valuation_body(sectors, sp_index, marketcap_types, countries, ratios)
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-valuation", json=body),
        "/sector-valuation",
        "check sectors, marketcap_types and ratios (exact enum values), countries (2-letter ISO codes) "
        "and sp_index (a boolean).",
    )
    note = _empty_note("sector valuation rows", body) if not rows else None
    return SectorValuationResult(filters=body, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Beta", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_beta(
    ctx: Context,
    sectors: SectorsFilter = None,
    sp_index: SpIndexFilter = None,
    marketcap_types: Annotated[
        Optional[list[MarketCapType]],
        Field(description="Only these market-cap buckets, e.g. [\"Small-cap\", \"Large-cap\"]. Omit for all five."),
    ] = None,
) -> SectorBetaResult:
    """Median beta vs the S&P 500 by sector, S&P 500 membership and market-cap bucket. Use it for questions like "which sectors are most sensitive to the market?" or "is small-cap Tech higher beta than large-cap?".

    Every filter is optional; filters given together are ANDed. sp_index=true covers only
    S&P 500 members, false only companies outside the S&P 500, and leaving it out covers
    both. Unset filters are left out of the request.

    Returns {"filters", "count", "rows", "note"}, one row per (sector, sp_index,
    marketcap_type). A row is {sector, sp_index, marketcap_type, median_beta}.
    - Beta is a plain number, NOT a percent: 1.0 moves with the S&P 500, above 1 moves more
      than the market, below 1 moves less. Do not multiply by 100.
    - Beta is measured over the trailing 252 trading days.

    Limits:
    - US common stocks only. Companies with under 252 days of returns are not covered.
    - Rows carry no company count, and some combinations hold only 1-4 companies (e.g. S&P
      500 Medium-cap), so do not draw conclusions from a single odd row.
    - Do not average the medians into one sector figure; a median of medians is not the
      sector's median. Compare rows as they are, or filter to the slice you need.
    - marketcap_type can be null.

    FLOW: pair with get_sector_price_performance to see whether a sector's move is more than
    its beta explains.

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body: dict[str, Any] = {}
    if sectors:
        body["sectors"] = list(dict.fromkeys(sectors))
    if sp_index is not None:  # False is a real filter (outside the S&P 500), so test for None
        body["sp_index"] = sp_index
    if marketcap_types:
        body["marketcap_types"] = list(dict.fromkeys(marketcap_types))
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-beta", json=body),
        "/sector-beta",
        "check sectors and marketcap_types (exact enum values) and sp_index (a boolean).",
    )
    note = _empty_note("sector beta rows", body) if not rows else None
    return SectorBetaResult(filters=body, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Realized Volatility", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_realized_volatility(
    ctx: Context,
    sectors: SectorsFilter = None,
    sp_index: SpIndexFilter = None,
    marketcap_types: Annotated[
        Optional[list[MarketCapType]],
        Field(description="Only these market-cap buckets (the allowed values). Omit for all."),
    ] = None,
    days: Annotated[
        int,
        Field(description="Look-back window in calendar days, ending today (1-365, default 30). One row per combination "
                          "per trading day, so narrow the filters for long windows.", ge=1, le=365),
    ] = 30,
) -> SectorRealizedVolatilityResult:
    """The daily series of median 30-day realized volatility (the standard deviation of a company's last 30 daily log returns, annualised) by sector, S&P 500 membership and market-cap bucket. Use it for "which sectors are most volatile right now?", "is Tech volatility rising?" or "how volatile are small caps vs large caps?".

    Every filter is optional; filters given together are ANDed. sp_index=true covers only
    S&P 500 members, false only companies outside the S&P 500, and leaving it out covers
    both. Unset filters are left out of the request; `days` is always sent.

    Returns {"filters", "count", "rows", "note"}, one row per (date, sector, sp_index,
    marketcap_type) per trading day, ordered by date. A row is {date, sector, sp_index,
    marketcap_type, n_symbols, median_realized_daily_volatility,
    median_realized_volatility_30d}.
    - Both volatilities are DECIMALS, NOT percents: 0.35 = 35%. Multiply by 100 before
      showing a %.
    - median_realized_volatility_30d is annualised (daily x sqrt(252));
      median_realized_daily_volatility is the un-annualised daily figure.
    - n_symbols is the number of companies behind the medians. A thin group (low
      n_symbols, e.g. the largest-cap bucket) is noisy; do not read much into its moves.
    - Do not average the medians into one sector figure; a median of medians is not the
      sector's median.
    - Every sector over 30 days is ~1,700 rows, so narrow the filters for long windows.

    Limits: US common stocks only (the same universe as get_sector_beta). Any field can be
    null.

    FLOW: it is the realized-risk counterpart to get_sector_beta (market sensitivity).

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body: dict[str, Any] = {}
    if sectors:
        body["sectors"] = list(dict.fromkeys(sectors))
    if sp_index is not None:  # False is a real filter (outside the S&P 500), so test for None
        body["sp_index"] = sp_index
    if marketcap_types:
        body["marketcap_types"] = list(dict.fromkeys(marketcap_types))
    body["days"] = days
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-realized-volatility", json=body),
        "/sector-realized-volatility",
        "check sectors and marketcap_types (exact enum values), sp_index (a boolean) and days (1-365).",
    )
    note = _empty_note("sector realized volatility rows", body) if not rows else None
    return SectorRealizedVolatilityResult(filters=body, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Rating Actions", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_rating_actions(
    ctx: Context,
    sectors: SectorsFilter = None,
    sp_index: SpIndexFilter = None,
    marketcap_types: Annotated[
        Optional[list[MarketCapType]],
        Field(description="Only these market-cap buckets, e.g. [\"Large-cap\", \"Mega-cap\"]. Omit for all five."),
    ] = None,
    countries: Annotated[
        Optional[list[Annotated[str, Field(pattern=_COUNTRY_PATTERN)]]],
        Field(description="Only companies in these countries, as 2-letter ISO codes, e.g. [\"US\"]. Omit for all."),
    ] = None,
    days: Annotated[
        int,
        Field(description="Look-back window in days, ending today (1-365, default 30).", ge=1, le=365),
    ] = 30,
) -> SectorRatingActionsResult:
    """Analyst upgrades and downgrades counted per sector over the last `days` days ending today. Use it for questions like "which sectors are analysts upgrading?" or "where are downgrades piling up?".

    Every filter is optional; filters given together are ANDed. sp_index=true covers only
    S&P 500 members, false only companies outside the S&P 500, and leaving it out covers
    both. Unset filters are left out of the request; `days` is always sent.

    Returns {"filters", "count", "rows", "note"}, one row per sector. A row is {sector,
    start_date, upgrades, downgrades, maintains, net_upgrades, upgrade_share_pct, companies,
    companies_upgraded, companies_downgraded, latest_action_date}.
    - upgrades / downgrades / maintains count FIRM ACTIONS, not companies: a company upgraded
      by three firms adds 3 to upgrades and 1 to companies_upgraded.
    - net_upgrades = upgrades - downgrades.
    - upgrade_share_pct is a PERCENT (43.8 = 43.8%) of upgrades over upgrades + downgrades;
      null when there were none. Do not multiply by 100.
    - A sector with no actions in the window has no row.
    - Downgrades usually outnumber upgrades market-wide, so compare sectors with each other
      rather than with 50%.
    - With under 10 upgrades + downgrades, call the read thin.

    FLOW: pair with get_sector_estimate_growth to see whether estimates move the same way.

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body = _valuation_body(sectors, sp_index, marketcap_types, countries)
    body["days"] = days
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-rating-actions", json=body),
        "/sector-rating-actions",
        "check sectors and marketcap_types (exact enum values), countries (2-letter ISO codes), "
        "sp_index (a boolean) and days (1-365).",
    )
    note = _empty_note("sector rating actions", body) if not rows else None
    return SectorRatingActionsResult(filters=body, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Earnings Call Themes", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_earnings_call_themes(
    ctx: Context,
    sector: Annotated[
        Optional[Sector],
        Field(description="Omit for every sector."),
    ] = None,
    marketcap_type: Annotated[
        Optional[MarketCapType],
        Field(description="Omit for the whole sector. A market-cap group with too few calls in a quarter has no rows."),
    ] = None,
    limit: Annotated[
        int,
        Field(description="Rows per kind (top of mind, emerging, fading) per sector, largest first.", ge=1, le=10),
    ] = 3,
) -> EarningsCallThemesResult:
    """The latest quarterly read of earnings-call transcripts by sector and market cap. Use it for "what are companies talking about?", "what themes are emerging in Industrials?" and "how do small caps' concerns differ from large caps'?".

    For each sector, rows come in three kinds: 'top of mind' (the themes raised on the most
    calls), then 'emerging' and 'fading' (the themes whose share of calls rose or fell most).
    Shares are the share of the group's calls that raised the theme, period_before (the two
    quarters before) vs period_after (the latest quarter). marketcap_type 'all' means the
    whole sector.

    Returns {"filters", "count", "rows", "note"}. A row is {sector, run_date, marketcap_type,
    kind, topic_name, period_before, period_after, metric, share_prior, share_recent,
    share_change, headline, finding, before_summary, after_summary, quote, sources}.
    - Each row has a headline, a finding, before/after summaries, a verbatim quote and the
      source calls (sources, as "<symbol> <call date>").
    - run_date says when it was computed (quarterly).

    FLOW: it is the bottom-up, corporate counterpart to get_fed_speech_signals.

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    params: dict[str, Any] = {}
    if sector:
        params["sector"] = sector
    if marketcap_type:
        params["marketcap_type"] = marketcap_type
    params["limit"] = limit
    rows = _sector_rows(
        await _send(ctx, "GET", "/earnings-call-themes", params=params),
        "/earnings-call-themes",
        "check sector and marketcap_type (exact enum values) and limit (1-10).",
    )
    note = _empty_note("earnings-call themes", params) if not rows else None
    return EarningsCallThemesResult(filters=params, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Estimate Growth", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_estimate_growth(
    ctx: Context,
    sectors: SectorsFilter = None,
    sp_index: SpIndexFilter = None,
    marketcap_types: Annotated[
        Optional[list[MarketCapType]],
        Field(description="Only these market-cap buckets, e.g. [\"Large-cap\", \"Mega-cap\"]. Omit for all five."),
    ] = None,
    countries: Annotated[
        Optional[list[Annotated[str, Field(pattern=_COUNTRY_PATTERN)]]],
        Field(description="Only companies in these countries, as 2-letter ISO codes, e.g. [\"US\"]. Omit for all."),
    ] = None,
) -> SectorEstimateGrowthResult:
    """Forward consensus EPS and revenue growth by sector. Use it for questions like "which sectors have the strongest forward earnings growth?" or "are analysts expecting Energy earnings to grow?".

    Every filter is optional; filters given together are ANDed. sp_index=true covers only
    S&P 500 members, false only companies outside the S&P 500, and leaving it out covers
    both. Unset filters are left out of the request.

    Returns {"filters", "count", "rows", "note"}, one row per sector. A row is {sector,
    as_of_date, n_symbols, next_quarter_eps_growth_pct, next_quarter_revenue_growth_pct,
    n_ntm_eps_growth, ntm_eps_growth_p25_pct, ntm_eps_growth_pct, ntm_eps_growth_p75_pct,
    ntm_revenue_growth_pct, pct_ntm_eps_above_ltm}.
    - Every *_pct field is a PERCENT (12.5 = 12.5%). Do not multiply by 100.
    - next_quarter_*: the median company's consensus for its next quarter vs the same quarter
      a year earlier.
    - ntm_*: the next four quarters' consensus vs the four just ended (EPS p25 / median /
      p75, revenue median). EPS growth is measured only where the base is positive;
      n_ntm_eps_growth counts those companies out of n_symbols. The percentiles can be null.
    - pct_ntm_eps_above_ltm: share of companies whose next-four-quarter EPS consensus
      exceeds the last four.
    - All figures compare consensus with consensus, never reported results.
    - A low base can make next-quarter growth extreme (e.g. Energy +78%), so prefer the ntm
      figures for comparisons.

    FLOW: pair with get_sector_rating_actions (are analysts upgrading where growth is
    expected?), get_sector_valuation (is the growth already priced in?) and
    get_sector_estimate_revisions (is that growth being revised up or down this week?).

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body = _valuation_body(sectors, sp_index, marketcap_types, countries)
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-estimate-growth", json=body),
        "/sector-estimate-growth",
        "check sectors and marketcap_types (exact enum values), countries (2-letter ISO codes) "
        "and sp_index (a boolean).",
    )
    note = _empty_note("sector estimate growth rows", body) if not rows else None
    return SectorEstimateGrowthResult(filters=body, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Sector Estimate Revisions", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_sector_estimate_revisions(
    ctx: Context,
    sectors: SectorsFilter = None,
    sp_index: SpIndexFilter = None,
    marketcap_types: Annotated[
        Optional[list[MarketCapType]],
        Field(description="Only these market-cap buckets, e.g. [\"Large-cap\", \"Mega-cap\"]. Omit for all five."),
    ] = None,
    countries: Annotated[
        Optional[list[Annotated[str, Field(pattern=_COUNTRY_PATTERN)]]],
        Field(description="Only companies in these countries, as 2-letter ISO codes, e.g. [\"US\"]. Omit for all."),
    ] = None,
    group_by: Annotated[
        str,
        Field(description="sector = one row per sector; industry = one row per sector and industry"),
    ] = "sector",
    top_contributors: Annotated[
        int,
        Field(description="Companies per row with the largest net income estimate change", ge=0, le=10),
    ] = 3,
) -> SectorEstimateRevisionsResult:
    """How analysts revised each sector's next-quarter consensus over the past week. Use it for questions like "which sectors are analysts revising up?", "are Energy estimates being cut?" or "how did Tech's expected earnings change this week?".

    Every filter is optional; filters given together are ANDed. sp_index=true covers only
    S&P 500 members, false only companies outside the S&P 500, and leaving it out covers
    both. Unset filters are left out of the request; group_by and top_contributors are
    always sent.

    Returns {"filters", "count", "rows", "note"}, one row per sector (per sector and
    industry with group_by="industry"), ordered by sector[, industry]. A row is {sector,
    industry, window_start, as_of, n_symbols, n_up, n_down, n_unchanged, breadth_pct,
    median_eps_revision_pct, median_eps_yoy_growth_1w_ago_pct, median_eps_yoy_growth_now_pct,
    n_usd_symbols, net_income_1w_ago_usd, net_income_now_usd, net_income_change_pct,
    revenue_1w_ago_usd, revenue_now_usd, revenue_change_pct, net_income_yoy_growth_1w_ago_pct,
    net_income_yoy_growth_now_pct, net_income_yoy_growth_change_pp,
    revenue_yoy_growth_1w_ago_pct, revenue_yoy_growth_now_pct, revenue_yoy_growth_change_pp,
    top_contributors, n_suspect, suspect}. Any field can be null.
    - Every *_pct field is a PERCENT (12.5 = 12.5%); every *_pp field is in PERCENTAGE
      POINTS. Do not multiply by 100.
    - breadth_pct = (n_up - n_down) / n_symbols: how many companies were revised up vs down.
    - The *_usd totals are summed USD consensus for US companies reporting in USD
      (n_usd_symbols) and are dominated by the largest names. Read them WITH breadth_pct and
      top_contributors: a big total move with flat breadth is one company.
    - top_contributors lists the companies with the largest net income estimate change
      {symbol, industry, fiscal_date, net_income_1w_ago, net_income_now, net_income_change,
      eps_1w_ago, eps_now, eps_revision_pct}.
    - Companies in suspect had an apparent data basis change and are left out of every
      figure (n_suspect counts them).
    - Data is captured weekly on Sundays, so the result is empty until a week of history
      exists (first data after 2026-12-20), and a revision shows up the Sunday after it
      happens.

    FLOW: get_sector_estimate_growth for the growth level itself;
    get_analyst_estimate_revisions to drill into a top contributor; get_sector_rating_actions
    for the rating changes behind it.

    An empty result is a valid answer, not an error: `note` is set only then. A 422 means a
    filter failed validation. A 401 means the sign-in expired (your MCP client re-runs
    OAuth). A 429 means the rate limit or the plan quota was hit. Requires auth (your MCP
    client attaches the OAuth bearer automatically); counts toward plan quota.
    """
    body = _valuation_body(sectors, sp_index, marketcap_types, countries)
    body["group_by"] = group_by
    body["top_contributors"] = top_contributors
    rows = _sector_rows(
        await _send(ctx, "POST", "/sector-estimate-revisions", json=body),
        "/sector-estimate-revisions",
        "check sectors and marketcap_types (exact enum values), countries (2-letter ISO codes), "
        "sp_index (a boolean), group_by (\"sector\" or \"industry\") and top_contributors (0-10).",
    )
    note = _empty_note("sector estimate revision rows", body) if not rows else None
    return SectorEstimateRevisionsResult(filters=body, count=len(rows), rows=rows, note=note)
