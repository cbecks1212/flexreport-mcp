"""Macro tools: FRED series and Flexreport's derived macro signals, grouped into pillars (rates and
curve, inflation, labor, credit, ...) — where the macro backdrop stands and how it is moving."""

import json
from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import mcp, _send
from schemas.macro import (
    FedSpeechSignalsResult,
    FredLookupResult,
    FredSeriesDataResult,
    MacroSignalsResult,
)
from tools.ir_documents import _payload

Pillar = Literal[
    "commodities", "credit_risk", "equity", "financial_conditions", "fiscal", "growth_activity", "inflation",
    "labor", "money_liquidity", "other", "rates_curve", "usd_fx", "volatility_uncertainty",
]

PillarsRequired = Annotated[
    list[Pillar],
    Field(description="One or more macro pillars, e.g. [\"rates_curve\", \"inflation\"]. Pass all 13 for the "
                      "whole backdrop.", min_length=1),
]

_DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def _checked(resp: Any, path: str, hint: str) -> Any:
    """The backend's JSON; 422 / 404 raised with `hint`, 429 / 401 / other errors raised via _payload."""
    error = str(resp.get("error", "")) if isinstance(resp, dict) else ""
    status = next((code for code in ("422", "404") if f"HTTP {code}" in error), None)
    if status:
        detail = resp.get("detail")
        if detail not in (None, "") and not isinstance(detail, str):
            detail = json.dumps(detail, default=str)
        raise ToolError(
            f"{path} rejected the request (HTTP {status}): {hint}"
            + (f" Backend detail: {str(detail)[:1000]}" if detail not in (None, "") else "")
        )
    return _payload(resp, path)


def _macro_rows(resp: Any, path: str, hint: str) -> list:
    rows = _checked(resp, path, hint)
    if not isinstance(rows, list):
        raise ToolError(f"Unexpected {path} response: {str(rows)[:500]}")
    return rows


def _empty_note(what: str, filters: dict[str, Any]) -> str:
    set_filters = {k: v for k, v in filters.items() if k != "limit"}
    scope = f"the filters {json.dumps(set_filters)}" if set_filters else "the request"
    return f"No {what} matched {scope}. This is a valid answer, not an error. Drop or widen a filter to see more."


@mcp.tool(annotations=ToolAnnotations(title="Get Macro Signals", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_macro_signals(
    ctx: Context,
    pillar: PillarsRequired,
    series_id: Annotated[
        Optional[list[str]],
        Field(description="Only these FRED series IDs in non_derived, e.g. [\"DGS10\"]. Look them up with "
                          "fred_lookup first. Does not filter derived."),
    ] = None,
    signal_key: Annotated[
        Optional[list[str]],
        Field(description="Only these derived signals in derived; does not filter non_derived. The keys are: "
                          "breakeven_10y, credit_spread_baa_aaa, credit_spread_baa_ust, dollar_index, "
                          "financial_conditions, jobless_claims, policy_uncertainty, real_10y, real_fed_funds, "
                          "term_spread_10y_ff, vix_level. Never guess another key."),
    ] = None,
    limit: Annotated[
        int,
        Field(description="non_derived rows to return (1-250, default 100). Does not cap derived.", ge=1, le=250),
    ] = 100,
) -> MacroSignalsResult:
    """The one call for a 360-degree view of macro conditions in the given pillars: Flexreport's derived signals for the regime, plus the latest reading of each live FRED series as the evidence, each with its recent changes and where it sits against its own history. Use it for "what does the macro backdrop look like", "are real rates rising", "how tight is labor", "what are credit spreads doing".

    pillar is required (at least one; pass all 13 for the whole backdrop). series_id narrows
    non_derived to named FRED series: get the IDs from fred_lookup first, never guess them.
    signal_key narrows derived to named signals (the keys are listed on the parameter).
    limit caps non_derived only.

    Returns {"filters", "derived", "non_derived", "note"}.

    READ derived FIRST, for the regime: spreads, real rates, breakevens, volatility. A row is
    {signal_key, label, pillar, as_of, value, chg_1m, chg_3m, zscore_2y, regime,
    last_updated}.
    - Lead with regime, backed by value, chg_1m / chg_3m and zscore_2y. regime can be null:
      then describe the state from those numbers.
    - as_of is the date the signal was calculated; the FRED inputs behind it can be older.
    - derived has only a few signals and none for growth, housing or commodities. Do not rest
      a conclusion on derived alone: back it with non_derived.

    THEN non_derived, for the evidence: growth, jobs, inflation, housing, commodities. One row
    per LIVE FRED series, most popular first: {series_id, title, pillar, value_type,
    transform_class, units, native_freq, is_live, days_stale, as_of, level, chg_1m, chg_3m,
    chg_6m, chg_12m, chg_1m_bp, chg_3m_bp, chg_12m_bp, yoy_pct, qoq_pct, zscore_2y,
    pctile_5y, trend}.
    READ THE FIELDS THAT MATCH transform_class; the others may be filled but are not the
    signal for that series:
    - bp_delta_z -> chg_*_bp (change in basis points) + zscore_2y.
    - growth_yoy -> yoy_pct.
    - level_z_pct -> zscore_2y + pctile_5y.
    - pct_change_z / smoothed_pct -> chg_* + trend.
    - level is the latest reading in `units`; chg_* are in the same units.
    - as_of is the date of the reading, not today. Quote it ("10y at 4.21% as of
      2025-06-13"); monthly and quarterly series can be weeks old (days_stale).

    Where a derived signal and its FRED series disagree on a change, quote the FRED series.
    get_fred_series_data(series_id) gives one series' history.

    An empty result is a valid answer, not an error: `note` is set only when derived and
    non_derived are both empty. A 422 means a filter failed validation. A 401 means the
    sign-in expired (your MCP client re-runs OAuth). A 429 means the rate limit or the plan
    quota was hit. Requires auth (your MCP client attaches the OAuth bearer automatically);
    counts toward plan quota.
    """
    body: dict[str, Any] = {"pillar": list(dict.fromkeys(pillar))}
    ids = [s.strip().upper() for s in series_id or [] if s.strip()]
    if ids:
        body["series_id"] = list(dict.fromkeys(ids))
    keys = [k.strip() for k in signal_key or [] if k.strip()]
    if keys:
        body["signal_key"] = list(dict.fromkeys(keys))
    body["limit"] = limit
    path = "/fred-macro-signals"
    data = _checked(
        await _send(ctx, "POST", path, json=body),
        path,
        "check pillar (exact pillar names), series_id (IDs from fred_lookup), signal_key (the keys listed on "
        "the parameter) and limit (1-250).",
    )
    if isinstance(data, list):
        # The API before the derived merge returns only the FRED series; the derived rows
        # come from /fred-macro-derived until that change ships.
        non_derived = data
        derived_body: dict[str, Any] = {"pillar": body["pillar"]}
        if "signal_key" in body:
            derived_body["signal_key"] = body["signal_key"]
        derived = _macro_rows(
            await _send(ctx, "POST", "/fred-macro-derived", json=derived_body),
            "/fred-macro-derived",
            "check pillar (exact pillar names) and signal_key (the keys listed on the parameter).",
        )
    elif isinstance(data, dict) and ("non_derived" in data or "derived" in data):
        non_derived = data.get("non_derived") or []
        derived = data.get("derived") or []
        if not isinstance(non_derived, list) or not isinstance(derived, list):
            raise ToolError(f"Unexpected {path} response: {str(data)[:500]}")
    else:
        raise ToolError(f"Unexpected {path} response: {str(data)[:500]}")
    note = (_empty_note("live macro series or derived macro signals", body)
            if not derived and not non_derived else None)
    return MacroSignalsResult(filters=body, derived=derived, non_derived=non_derived, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Look Up FRED Series", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def fred_lookup(
    ctx: Context,
    series_name: Annotated[
        Optional[str],
        Field(description="Text to match against series titles and IDs, e.g. \"10-year treasury\". Omit to list the most popular."),
    ] = None,
    limit: Annotated[int, Field(description="Rows to return (1-250, default 50).", ge=1, le=250)] = 50,
) -> FredLookupResult:
    """Search the FRED series Flexreport carries by name. Call it before passing series_id to get_macro_signals or get_fred_series_data; never guess a FRED ID.

    Returns {"filters", "count", "rows", "note"}. A row is {series_id, title, frequency,
    units, seasonal_adjustment, popularity, observation_start, observation_end, pillar,
    is_live}. Only is_live series appear in get_macro_signals' non_derived;
    get_fred_series_data reads any of them.

    An empty result is a valid answer, not an error: `note` is set only then. A 401 means
    the sign-in expired (your MCP client re-runs OAuth). A 429 means the rate limit or the
    plan quota was hit. Requires auth (your MCP client attaches the OAuth bearer
    automatically); counts toward plan quota.
    """
    params: dict[str, Any] = {}
    if series_name and series_name.strip():
        params["series_name"] = series_name.strip()
    params["limit"] = limit
    rows = _macro_rows(
        await _send(ctx, "GET", "/fred-lookup", params=params),
        "/fred-lookup",
        "check series_name (plain text) and limit (1-250).",
    )
    note = _empty_note("FRED series", params) if not rows else None
    return FredLookupResult(filters=params, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Fed Speech Signals", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_fed_speech_signals(
    ctx: Context,
    limit: Annotated[
        int,
        Field(description="Themes per group (emerging, fading), largest change first. The stance row is always one.",
              ge=1, le=10),
    ] = 2,
) -> FedSpeechSignalsResult:
    """The latest quarterly read of Fed speeches and testimony: is the Fed turning hawkish or dovish, and which themes are officials talking about more or less. It is the narrative counterpart to get_macro_signals' data.

    Returns {"filters", "count", "rows", "note"}. A row is {run_date, kind, topic_name,
    period_before, period_after, metric, share_recent, stance_change, headline, finding,
    before_summary, after_summary, quote, sources}.
    - The first row is the hawkish/dovish stance shift across all monetary-policy and
      inflation themes (kind 'stance shift'): the mean stance on a -2 (dovish) to +2
      (hawkish) scale, period_before vs period_after, described in metric.
    - Then come the themes gaining share (kind starts 'emerging'), then those losing share
      (kind starts 'fading'), up to limit each, largest change first.
    - Each row has a headline, a finding, before/after summaries, a verbatim quote and the
      source speech URLs (sources). run_date says when it was computed (quarterly): quote it.

    An empty result is a valid answer, not an error: `note` is set only then. A 401 means
    the sign-in expired (your MCP client re-runs OAuth). A 429 means the rate limit or the
    plan quota was hit. Requires auth (your MCP client attaches the OAuth bearer
    automatically); counts toward plan quota.
    """
    params: dict[str, Any] = {"limit": limit}
    rows = _macro_rows(
        await _send(ctx, "GET", "/fed-speech-signals", params=params),
        "/fed-speech-signals",
        "check limit (1-10).",
    )
    note = _empty_note("Fed speech signals", params) if not rows else None
    return FedSpeechSignalsResult(filters=params, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get FRED Series Data", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_fred_series_data(
    ctx: Context,
    series_id: Annotated[
        str,
        Field(description="One FRED series ID from fred_lookup, e.g. \"DGS10\".", min_length=1, max_length=64),
    ],
    start_date: Annotated[
        Optional[str], Field(description="Inclusive start date, YYYY-MM-DD. Omit for the start of the series.", pattern=_DATE_PATTERN)
    ] = None,
    end_date: Annotated[
        Optional[str], Field(description="Inclusive end date, YYYY-MM-DD. Omit for the latest observation.", pattern=_DATE_PATTERN)
    ] = None,
) -> FredSeriesDataResult:
    """One FRED series' history: its metadata plus dated observations. Use it to chart a series or to see how a non_derived reading in get_macro_signals got there.

    Get series_id from fred_lookup first; never guess it. Pass start_date / end_date to keep
    the payload small: a daily series over its whole life is thousands of rows.

    Returns {"filters", "metadata", "count", "observations", "note"}.
    - metadata is {series_id, title, frequency, units, seasonal_adjustment,
      observation_start, observation_end, notes, rolling_window, rolling_average}.
    - Each observation is {series_id, date, value, rolling_average}: value is the raw
      reading in metadata.units; rolling_average is a trailing mean whose window comes from
      the series frequency (metadata.rolling_window). Say which one you are quoting.

    A range with no observations is a valid answer, not an error: observations is empty,
    `note` says so, and metadata may be null. A 404 / 422 means an unknown series_id or a bad
    date. A 401 means the sign-in expired (your MCP client re-runs OAuth). A 429 means the
    rate limit or the plan quota was hit. Requires auth (your MCP client attaches the OAuth
    bearer automatically); counts toward plan quota.
    """
    if not series_id.strip():
        raise ToolError("series_id is blank: pass a FRED series ID from fred_lookup.")
    body: dict[str, Any] = {"series_id": series_id.strip().upper()}
    if start_date:
        body["start_date"] = start_date
    if end_date:
        body["end_date"] = end_date
    if start_date and end_date and start_date > end_date:
        raise ToolError(f"start_date {start_date} is after end_date {end_date}.")
    data = _checked(
        await _send(ctx, "POST", "/fred-series-data", json=body),
        "/fred-series-data",
        "check series_id (an ID from fred_lookup) and the dates (YYYY-MM-DD).",
    )
    empty_note = (f"{body['series_id']} has no observations from {start_date or 'the start'} to "
                  f"{end_date or 'the latest'}. This is a valid answer, not an error: widen the dates, or check "
                  "the series' observation_start / observation_end with fred_lookup.")
    if isinstance(data, list) and not data:  # the backend's answer for a range with no observations
        return FredSeriesDataResult(filters=body, metadata=None, count=0, observations=[], note=empty_note)
    if not isinstance(data, dict):
        raise ToolError(f"Unexpected /fred-series-data response: {str(data)[:500]}")
    observations = data.get("observations") or []
    return FredSeriesDataResult(
        filters=body,
        metadata=data.get("metadata"),
        count=len(observations),
        observations=observations,
        note=None if observations else empty_note,
    )
