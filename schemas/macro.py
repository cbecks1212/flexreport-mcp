"""Output schemas for tools/macro.py.

Row fields are Optional because the SDK rejects any successful result that fails its
schema. Unlisted backend keys pass through via extra="allow".
"""

from typing import Any, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

_CHG = "Change in the level over {w}, in the series' own units."
_CHG_BP = "Change over {w} in BASIS POINTS (25 = +0.25 percentage points)."
_AS_OF = "Date of the observation behind the row (not today): quote it."
_NOTE = "Set only when nothing came back: an empty result is a valid answer."


class MacroSignalRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    series_id: Optional[str] = Field(None, description="FRED series ID, e.g. \"DGS10\".")
    title: Optional[str] = None
    pillar: Optional[str] = Field(None, description="The macro pillar the series belongs to.")
    value_type: Optional[str] = None
    transform_class: Optional[str] = Field(
        None,
        description="Which fields carry the signal: bp_delta_z -> chg_*_bp + zscore_2y; growth_yoy -> yoy_pct; "
                    "level_z_pct -> zscore_2y + pctile_5y; pct_change_z / smoothed_pct -> chg_* + trend.",
    )
    units: Optional[str] = Field(None, description="Units of level and chg_*.")
    native_freq: Optional[str] = Field(None, description="How often FRED publishes the series (daily, weekly, monthly, ...).")
    is_live: Optional[bool] = None
    days_stale: Optional[int] = Field(None, description="How many days old the reading is.")
    as_of: Optional[str] = Field(None, description=_AS_OF)
    level: Optional[float] = Field(None, description="The latest reading, in `units`.")
    chg_1m: Optional[float] = Field(None, description=_CHG.format(w="1 month"))
    chg_3m: Optional[float] = Field(None, description=_CHG.format(w="3 months"))
    chg_6m: Optional[float] = Field(None, description=_CHG.format(w="6 months"))
    chg_12m: Optional[float] = Field(None, description=_CHG.format(w="12 months"))
    chg_1m_bp: Optional[float] = Field(None, description=_CHG_BP.format(w="1 month"))
    chg_3m_bp: Optional[float] = Field(None, description=_CHG_BP.format(w="3 months"))
    chg_12m_bp: Optional[float] = Field(None, description=_CHG_BP.format(w="12 months"))
    yoy_pct: Optional[float] = Field(None, description="Year-over-year percent change.")
    qoq_pct: Optional[float] = Field(None, description="Quarter-over-quarter percent change.")
    zscore_2y: Optional[float] = Field(None, description="Z-score of the latest reading against the last 2 years.")
    pctile_5y: Optional[float] = Field(None, description="Percentile rank of the latest reading within the last 5 years.")
    trend: Optional[Any] = Field(None, description="Direction of the recent move, as the backend labels it.")


_DERIVED_CHG = ("Change in value over {w}. Where it disagrees with the change on the signal's FRED series "
                "(in non_derived), quote the FRED series.")


class MacroDerivedRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    signal_key: Optional[str] = Field(None, description="Key accepted by get_macro_signals(signal_key=[...]).")
    label: Optional[str] = Field(None, description="Human-readable name of the signal.")
    pillar: Optional[str] = None
    as_of: Optional[str] = Field(
        None,
        description="Date the signal was calculated (not today): quote it. The FRED inputs behind it can be older; "
                    "their own as_of is on the non_derived rows.",
    )
    value: Optional[float] = Field(None, description="The signal's latest value.")
    chg_1m: Optional[float] = Field(None, description=_DERIVED_CHG.format(w="1 month"))
    chg_3m: Optional[float] = Field(None, description=_DERIVED_CHG.format(w="3 months"))
    zscore_2y: Optional[float] = Field(None, description="Z-score of the latest value against the last 2 years.")
    regime: Optional[str] = Field(
        None,
        description="Human-readable label for the signal's current state. Can be null: then describe the state "
                    "from value, chg_1m / chg_3m and zscore_2y.",
    )
    last_updated: Optional[str] = Field(None, description="When Flexreport last computed the signal.")


class MacroSignalsResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to /fred-macro-signals (unset filters omitted).")
    derived: list[MacroDerivedRow] = Field(
        description="Read first, for the regime: one row per derived signal (spreads, real rates, breakevens, "
                    "volatility). Filtered by signal_key only; not capped by limit. Never the whole picture on its own.",
    )
    non_derived: list[MacroSignalRow] = Field(
        description="Then the evidence: one row per live FRED series (growth, jobs, inflation, housing, "
                    "commodities, ...), most popular first. Filtered by series_id only; capped by limit.",
    )
    note: Optional[str] = Field(None, description="Set only when derived and non_derived are both empty: an empty "
                                                  "result is a valid answer.")


class FredLookupRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    series_id: Optional[str] = Field(None, description="FRED series ID: the value get_macro_signals(series_id=[...]) / get_fred_series_data take.")
    title: Optional[str] = None
    frequency: Optional[str] = None
    units: Optional[str] = None
    seasonal_adjustment: Optional[str] = None
    popularity: Optional[float] = Field(None, description="FRED's popularity score (higher = more widely followed).")
    observation_start: Optional[str] = None
    observation_end: Optional[str] = None
    pillar: Optional[str] = None
    is_live: Optional[bool] = Field(None, description="Only live series appear in get_macro_signals' non_derived.")


class FredLookupResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The query parameters sent to the backend (unset ones omitted).")
    count: int
    rows: list[FredLookupRow]
    note: Optional[str] = Field(None, description=_NOTE)


class FedSpeechSignalRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    run_date: Optional[str] = Field(None, description="When the read was computed (quarterly): quote it.")
    kind: Optional[str] = Field(
        None,
        description="Row type, from the data: 'stance shift' for the first row; then kinds starting 'emerging' "
                    "(themes gaining share) or 'fading' (themes losing share).",
    )
    topic_name: Optional[str] = Field(None, description="The theme, as the data names it.")
    period_before: Optional[str] = Field(None, description="The earlier period compared.")
    period_after: Optional[str] = Field(None, description="The later period compared.")
    metric: Optional[str] = Field(
        None,
        description="What was measured. On the stance row: mean stance on a -2 (dovish) to +2 (hawkish) scale, "
                    "period_before vs period_after.",
    )
    share_recent: Optional[float] = Field(None, description="The theme's recent share of Fed speech.")
    stance_change: Optional[float] = Field(
        None, description="Change in mean stance on the -2 (dovish) to +2 (hawkish) scale; positive = more hawkish."
    )
    headline: Optional[str] = None
    finding: Optional[str] = None
    before_summary: Optional[str] = Field(None, description="What officials said in period_before.")
    after_summary: Optional[str] = Field(None, description="What officials said in period_after.")
    quote: Optional[str] = Field(None, description="A verbatim quote from a source speech.")
    sources: Optional[list[str]] = Field(None, description="URLs of the source speeches and testimony.")


class FedSpeechSignalsResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The query parameters sent to the backend.")
    count: int
    rows: list[FedSpeechSignalRow]
    note: Optional[str] = Field(None, description=_NOTE)


class FredSeriesMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")

    series_id: Optional[str] = None
    title: Optional[str] = None
    frequency: Optional[str] = None
    units: Optional[str] = None
    seasonal_adjustment: Optional[str] = None
    observation_start: Optional[str] = None
    observation_end: Optional[str] = None
    notes: Optional[str] = Field(None, description="FRED's notes on the series.")
    rolling_window: Optional[Union[int, str]] = Field(
        None, description="Window of each observation's rolling_average, set by the series frequency."
    )
    rolling_average: Optional[Any] = Field(None, description="The backend's description of the rolling average.")


class FredObservation(BaseModel):
    model_config = ConfigDict(extra="allow")

    series_id: Optional[str] = None
    date: Optional[str] = None
    value: Optional[float] = Field(None, description="The raw observation, in metadata.units.")
    rolling_average: Optional[float] = Field(
        None, description="Trailing mean over metadata.rolling_window, ending at this date."
    )


class FredSeriesDataResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    filters: dict[str, Any] = Field(description="The request body sent to the backend (unset dates omitted).")
    metadata: Optional[FredSeriesMetadata] = Field(None, description="Null only when the range had no observations.")
    count: int = Field(description="Observations returned.")
    observations: list[FredObservation]
    note: Optional[str] = Field(None, description="Set only when the range had no observations.")
