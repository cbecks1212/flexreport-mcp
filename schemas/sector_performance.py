"""Output schemas for tools/sector_performance.py.

Row fields are Optional because the SDK rejects any successful result that fails its
schema. Unlisted backend keys pass through via extra="allow".
"""

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

_MEDIAN = "Median constituent price return over {w}, in PERCENT (1.25 = +1.25%)."
_MCAP = "Market-cap-weighted price return over {w}, in PERCENT (1.25 = +1.25%)."
_VOLUME = "Share volume over the {w} window."
_VOLUME_PCT = "Change in {w} share volume vs the prior {w} window, in PERCENT (12.5 = +12.5%)."


class SectorPricePerformanceRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    sector: Optional[str] = None
    universe: Optional[str] = Field(None, description="The set of companies the row covers (follows the sp_index filter).")
    as_of: Optional[str] = Field(None, description="Date the returns are measured to.")
    n_symbols: Optional[int] = Field(None, description="Companies in the sector and universe behind the row.")
    median_return_1d: Optional[float] = Field(None, description=_MEDIAN.format(w="1 day"))
    median_return_1w: Optional[float] = Field(None, description=_MEDIAN.format(w="1 week"))
    median_return_1m: Optional[float] = Field(None, description=_MEDIAN.format(w="1 month"))
    median_return_3m: Optional[float] = Field(None, description=_MEDIAN.format(w="3 months"))
    median_return_6m: Optional[float] = Field(None, description=_MEDIAN.format(w="6 months"))
    median_return_12m: Optional[float] = Field(None, description=_MEDIAN.format(w="12 months"))
    median_return_ytd: Optional[float] = Field(None, description=_MEDIAN.format(w="the year to date"))
    mcap_weighted_return_1d: Optional[float] = Field(None, description=_MCAP.format(w="1 day"))
    mcap_weighted_return_1w: Optional[float] = Field(None, description=_MCAP.format(w="1 week"))
    mcap_weighted_return_1m: Optional[float] = Field(None, description=_MCAP.format(w="1 month"))
    mcap_weighted_return_3m: Optional[float] = Field(None, description=_MCAP.format(w="3 months"))
    mcap_weighted_return_6m: Optional[float] = Field(None, description=_MCAP.format(w="6 months"))
    mcap_weighted_return_12m: Optional[float] = Field(None, description=_MCAP.format(w="12 months"))
    mcap_weighted_return_ytd: Optional[float] = Field(None, description=_MCAP.format(w="the year to date"))


class SectorPricePerformanceResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per sector.")
    rows: list[SectorPricePerformanceRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


class SectorVolumePerformanceRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    date: Optional[str] = None
    sector: Optional[str] = None
    marketcap_type: Optional[str] = Field(None, description="Micro-cap | Small-cap | Medium-cap | Large-cap | Mega-cap.")
    one_week: Optional[float] = Field(None, description=_VOLUME.format(w="one-week"))
    one_month: Optional[float] = Field(None, description=_VOLUME.format(w="one-month"))
    three_months: Optional[float] = Field(None, description=_VOLUME.format(w="three-month"))
    six_months: Optional[float] = Field(None, description=_VOLUME.format(w="six-month"))
    one_year: Optional[float] = Field(None, description=_VOLUME.format(w="one-year"))
    one_week_pct: Optional[float] = Field(None, description=_VOLUME_PCT.format(w="one-week"))
    one_month_pct: Optional[float] = Field(None, description=_VOLUME_PCT.format(w="one-month"))
    three_months_pct: Optional[float] = Field(None, description=_VOLUME_PCT.format(w="three-month"))
    six_months_pct: Optional[float] = Field(None, description=_VOLUME_PCT.format(w="six-month"))
    one_year_pct: Optional[float] = Field(None, description=_VOLUME_PCT.format(w="one-year"))


class SectorVolumePerformanceResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per (date, sector, marketcap_type).")
    rows: list[SectorVolumePerformanceRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


_QUARTILE = ("{q} of the ratio across the sector's companies (TTM). Multiples (priceTo*, evTo*) are plain "
             "multiples (18.5 = 18.5x) over positive values only; yields are FRACTIONS (0.05 = 5%) and keep their sign.")


class SectorValuationRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    sector: Optional[str] = None
    ratio: Optional[str] = Field(None, description="The valuation ratio, e.g. priceToEarningsRatio, evToEBITDA, freeCashFlowYield.")
    n_symbols: Optional[int] = Field(None, description="Companies in the sector with a value for this ratio.")
    n_in_stats: Optional[int] = Field(None, description="Companies the quartiles cover (multiples: positive values only). "
                                                       "Low vs n_symbols means many loss-makers.")
    p25: Optional[float] = Field(None, description=_QUARTILE.format(q="25th percentile"))
    median: Optional[float] = Field(None, description=_QUARTILE.format(q="Median"))
    p75: Optional[float] = Field(None, description=_QUARTILE.format(q="75th percentile"))
    as_of_date: Optional[str] = Field(None, description="Date the valuation is measured at.")


class SectorValuationResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per (sector, ratio).")
    rows: list[SectorValuationRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


class SectorBetaRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    sector: Optional[str] = None
    sp_index: Optional[bool] = Field(None, description="True = S&P 500 members, false = companies outside the S&P 500.")
    marketcap_type: Optional[str] = Field(None, description="Micro-cap | Small-cap | Medium-cap | Large-cap | Mega-cap; can be null.")
    median_beta: Optional[float] = Field(None, description="Median beta vs the S&P 500 over the trailing 252 trading days. A plain "
                                                           "number, NOT a percent: 1.0 moves with the S&P 500, above 1 more, below 1 less.")


class SectorBetaResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per (sector, sp_index, marketcap_type).")
    rows: list[SectorBetaRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


class SectorRealizedVolatilityRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    date: Optional[str] = None
    sector: Optional[str] = None
    sp_index: Optional[bool] = Field(None, description="True = S&P 500 members, false = companies outside the S&P 500.")
    marketcap_type: Optional[str] = Field(None, description="The market-cap bucket; can be null.")
    n_symbols: Optional[int] = Field(None, description="Companies behind the medians. A low count makes the row noisy.")
    median_realized_daily_volatility: Optional[float] = Field(None, description="Median standard deviation of daily log returns over the "
                                                                                "last 30 trading days, as a DECIMAL, NOT a percent: 0.02 = 2%.")
    median_realized_volatility_30d: Optional[float] = Field(None, description="Median 30-day realized volatility, annualised (daily x sqrt(252)), "
                                                                              "as a DECIMAL, NOT a percent: 0.35 = 35%.")


class SectorRealizedVolatilityResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per (date, sector, sp_index, marketcap_type).")
    rows: list[SectorRealizedVolatilityRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


class SectorRatingActionsRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    sector: Optional[str] = None
    start_date: Optional[str] = Field(None, description="First day of the window (the window ends today).")
    upgrades: Optional[int] = Field(None, description="Firm upgrade actions in the window (a company upgraded by three firms counts 3).")
    downgrades: Optional[int] = Field(None, description="Firm downgrade actions in the window.")
    maintains: Optional[int] = Field(None, description="Firm actions that kept the rating unchanged.")
    net_upgrades: Optional[int] = Field(None, description="upgrades - downgrades.")
    upgrade_share_pct: Optional[float] = Field(None, description="upgrades / (upgrades + downgrades), in PERCENT (43.8 = 43.8%); "
                                                                 "null when there were none. Compare sectors with each other, not with 50%.")
    companies: Optional[int] = Field(None, description="Companies with at least one action in the window.")
    companies_upgraded: Optional[int] = Field(None, description="Companies upgraded by at least one firm.")
    companies_downgraded: Optional[int] = Field(None, description="Companies downgraded by at least one firm.")
    latest_action_date: Optional[str] = Field(None, description="Date of the most recent action in the window.")


class SectorRatingActionsResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per sector with at least one action.")
    rows: list[SectorRatingActionsRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


class EarningsCallThemeRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    sector: Optional[str] = None
    run_date: Optional[str] = Field(None, description="When the read was computed (quarterly).")
    marketcap_type: Optional[str] = Field(None, description="The market-cap group.")
    kind: Optional[str] = Field(None, description="The row kind (see the tool description).")
    topic_name: Optional[str] = Field(None, description="The theme.")
    period_before: Optional[str] = Field(None, description="The two quarters before the latest one.")
    period_after: Optional[str] = Field(None, description="The latest quarter.")
    metric: Optional[str] = None
    share_prior: Optional[float] = Field(None, description="Share of the group's calls that raised the theme in period_before.")
    share_recent: Optional[float] = Field(None, description="Share of the group's calls that raised the theme in period_after.")
    share_change: Optional[float] = Field(None, description="Change in share from period_before to period_after.")
    headline: Optional[str] = None
    finding: Optional[str] = None
    before_summary: Optional[str] = Field(None, description="What the calls said about the theme in period_before.")
    after_summary: Optional[str] = Field(None, description="What the calls said about the theme in period_after.")
    quote: Optional[str] = Field(None, description="A verbatim quote from one of the calls.")
    sources: Optional[list[str]] = Field(None, description="The calls quoted, as \"<symbol> <call date>\".")


class EarningsCallThemesResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request params sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned.")
    rows: list[EarningsCallThemeRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


_NTM_EPS = ("{q} of company growth in next-four-quarter consensus EPS vs the four just ended, in PERCENT (12.5 = 12.5%); "
            "over companies with a positive base only. Can be null.")


class SectorEstimateGrowthRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    sector: Optional[str] = None
    as_of_date: Optional[str] = Field(None, description="Date the consensus is measured at.")
    n_symbols: Optional[int] = Field(None, description="Companies in the sector behind the row.")
    next_quarter_eps_growth_pct: Optional[float] = Field(None, description="Median company's next-quarter consensus EPS vs the same quarter a year "
                                                                           "earlier, in PERCENT. A low base can make it extreme; prefer the ntm figures.")
    next_quarter_revenue_growth_pct: Optional[float] = Field(None, description="Median company's next-quarter consensus revenue vs the same quarter "
                                                                               "a year earlier, in PERCENT.")
    n_ntm_eps_growth: Optional[int] = Field(None, description="Companies with a positive EPS base that the ntm EPS growth figures cover, "
                                                              "out of n_symbols.")
    ntm_eps_growth_p25_pct: Optional[float] = Field(None, description=_NTM_EPS.format(q="25th percentile"))
    ntm_eps_growth_pct: Optional[float] = Field(None, description=_NTM_EPS.format(q="Median"))
    ntm_eps_growth_p75_pct: Optional[float] = Field(None, description=_NTM_EPS.format(q="75th percentile"))
    ntm_revenue_growth_pct: Optional[float] = Field(None, description="Median company growth in next-four-quarter consensus revenue vs the four "
                                                                      "just ended, in PERCENT.")
    pct_ntm_eps_above_ltm: Optional[float] = Field(None, description="Share of companies whose next-four-quarter EPS consensus exceeds the last "
                                                                     "four, in PERCENT.")


class SectorEstimateGrowthResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per sector.")
    rows: list[SectorEstimateGrowthRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")


_USD_TOTAL = ("Summed next-quarter {item} consensus {when}, in USD, over US companies reporting in USD (n_usd_symbols). "
              "Dominated by the largest names: read with breadth_pct and top_contributors.")
_USD_YOY = ("Expected YoY growth of the summed next-quarter {item} consensus {when}, in PERCENT (12.5 = 12.5%), "
            "over the n_usd_symbols companies.")


class SectorEstimateRevisionsRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    sector: Optional[str] = None
    industry: Optional[str] = Field(None, description="Set only with group_by=industry.")
    window_start: Optional[str] = Field(None, description="The weekly capture the revision is measured from (about a week before as_of).")
    as_of: Optional[str] = Field(None, description="The weekly capture the revision is measured to.")
    n_symbols: Optional[int] = Field(None, description="Companies behind the row (suspect companies excluded).")
    n_up: Optional[int] = Field(None, description="Companies whose next-quarter EPS consensus was revised up over the week.")
    n_down: Optional[int] = Field(None, description="Companies whose next-quarter EPS consensus was revised down over the week.")
    n_unchanged: Optional[int] = Field(None, description="Companies whose next-quarter EPS consensus did not change.")
    breadth_pct: Optional[float] = Field(None, description="(n_up - n_down) / n_symbols, in PERCENT (25 = 25%).")
    median_eps_revision_pct: Optional[float] = Field(None, description="Median company's week-over-week change in next-quarter EPS consensus, "
                                                                       "in PERCENT.")
    median_eps_yoy_growth_1w_ago_pct: Optional[float] = Field(None, description="Median company's expected next-quarter EPS growth vs the "
                                                                                "same quarter a year earlier, a week ago, in PERCENT.")
    median_eps_yoy_growth_now_pct: Optional[float] = Field(None, description="Median company's expected next-quarter EPS growth vs the same "
                                                                             "quarter a year earlier, now, in PERCENT.")
    n_usd_symbols: Optional[int] = Field(None, description="US companies reporting in USD that the *_usd totals and their growth figures cover.")
    net_income_1w_ago_usd: Optional[float] = Field(None, description=_USD_TOTAL.format(item="net income", when="a week ago"))
    net_income_now_usd: Optional[float] = Field(None, description=_USD_TOTAL.format(item="net income", when="now"))
    net_income_change_pct: Optional[float] = Field(None, description="Change in the net income total over the week, in PERCENT.")
    revenue_1w_ago_usd: Optional[float] = Field(None, description=_USD_TOTAL.format(item="revenue", when="a week ago"))
    revenue_now_usd: Optional[float] = Field(None, description=_USD_TOTAL.format(item="revenue", when="now"))
    revenue_change_pct: Optional[float] = Field(None, description="Change in the revenue total over the week, in PERCENT.")
    net_income_yoy_growth_1w_ago_pct: Optional[float] = Field(None, description=_USD_YOY.format(item="net income", when="a week ago"))
    net_income_yoy_growth_now_pct: Optional[float] = Field(None, description=_USD_YOY.format(item="net income", when="now"))
    net_income_yoy_growth_change_pp: Optional[float] = Field(None, description="Change in expected net income YoY growth over the week, in "
                                                                               "PERCENTAGE POINTS.")
    revenue_yoy_growth_1w_ago_pct: Optional[float] = Field(None, description=_USD_YOY.format(item="revenue", when="a week ago"))
    revenue_yoy_growth_now_pct: Optional[float] = Field(None, description=_USD_YOY.format(item="revenue", when="now"))
    revenue_yoy_growth_change_pp: Optional[float] = Field(None, description="Change in expected revenue YoY growth over the week, in "
                                                                            "PERCENTAGE POINTS.")
    top_contributors: Optional[list[dict[str, Any]]] = Field(None, description="Companies with the largest net income estimate change: "
                                                                               "{symbol, industry, fiscal_date, net_income_1w_ago, net_income_now, "
                                                                               "net_income_change, eps_1w_ago, eps_now, eps_revision_pct}.")
    n_suspect: Optional[int] = Field(None, description="Companies left out of every figure because of an apparent data basis change.")
    suspect: Optional[list[dict[str, Any]]] = Field(None, description="The left-out companies: {symbol, fiscal_date, eps_1w_ago, eps_now, "
                                                                      "revenue_1w_ago, revenue_now}.")


class SectorEstimateRevisionsResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset filters omitted).")
    count: int = Field(description="Rows returned, one per sector (or per sector and industry with group_by=industry).")
    rows: list[SectorEstimateRevisionsRow]
    note: Optional[str] = Field(None, description="Set only when no rows came back: an empty result is a valid answer.")
