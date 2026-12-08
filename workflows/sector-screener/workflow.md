---
name: sector-screener
title: Sector screener: top-down ideas from the macro backdrop
appendices: sector-map.md
description: Top-down screen from the macro regime to sectors to stocks. For "which sectors should I overweight?", "what does the macro backdrop favour?", "top-down ideas", "where should I be positioned given rates and inflation?". Reads the macro regime pillar by pillar, scores the 11 sectors on macro fit, price, participation and earnings breadth, rates them Overweight / Neutral / Underweight, then screens for stocks inside the favoured sectors with the stock-screener's research loop.
---

# Sector screener

Go top-down: read the macro regime, decide which sectors it favours and whether the market agrees, then look for stocks inside those sectors. The Flexreport Finance MCP server supplies the tools (called by their bare names here; your client prefixes them, e.g. `mcp__flexreport__get_macro_derived`). This workflow supplies the order and the decision rules. **Appendix A** maps macro conditions to the sectors they tend to favour or hurt.

```
MACRO REGIME (13 pillars) -> SECTOR SCORECARD (11 sectors) -> TOP 1-3 SECTORS -> STOCKS (<=5 researched) -> OUTPUT
```

## Ground rules

- **Use only Flexreport.** Do not fill gaps with web search. Name the gap instead: "no derived signal for fiscal".
- **Date every macro number.** Each macro row carries `as_of`, the date of the reading, not today. Quote it; monthly and quarterly series can be weeks old.
- **Read the field the row tells you to.** A `get_macro_signals` row's `transform_class` says which fields are its signal: `bp_delta_z` -> `chg_*_bp` + `zscore_2y`; `growth_yoy` -> `yoy_pct`; `level_z_pct` -> `zscore_2y` + `pctile_5y`; `pct_change_z` / `smoothed_pct` -> `chg_*` + `trend`.
- **Never guess an identifier.** `list_macro_derived_signals` before passing `signal_key`; `fred_lookup` before passing `series_id`.
- **Macro is a prior, not a verdict.** Appendix A says what a regime *tends* to favour. A sector earns Overweight only when price and earnings confirm it.
- **Mind the units.** The sector-performance tools return percents (1.25 = +1.25%); `eps_yoy_change` in the earnings cohort is a fraction (0.12 = +12%).

## 1. Macro regime

1. Call `get_macro_derived` with **all 13 pillars**: `pillar=["commodities", "credit_risk", "equity", "financial_conditions", "fiscal", "growth_activity", "inflation", "labor", "money_liquidity", "other", "rates_curve", "usd_fx", "volatility_uncertainty"]`. Lead with each row's `regime` label, backed by `value`, `chg_1m` / `chg_3m` and `zscore_2y`.
2. Call `get_macro_signals(pillar=[...])` for **only the pillars the brief touches** (e.g. "rates and inflation" -> `["rates_curve", "inflation"]`), plus any pillar whose derived regime looks like it is turning (a large `chg_3m` or a `zscore_2y` beyond ±1.5). Read each row by its `transform_class`.
3. Summarise **each pillar in one line**: the regime, the one or two numbers behind it, the `as_of` date, and the direction ("rates_curve: steepening, 2s10s +38bp over 3m, z 1.4, as of 2025-06-13"). Say "no data" for a pillar with no rows rather than inferring one.
4. From those lines, name the conditions in Appendix A that hold now (e.g. "curve steepening", "credit widening"). These set each sector's macro fit in step 2.

If the user gives their own macro view ("assume cuts are coming"), take it as the regime, say so, and still show what the data says next to it.

## 2. Sector scorecard

Score all 11 sectors (Basic Materials, Communication Services, Consumer Cyclical, Consumer Defensive, Energy, Financial Services, Healthcare, Industrials, Real Estate, Technology, Utilities), or only the sectors the user named. Make the calls in one parallel batch where you can:

| Column | Source | Read |
|---|---|---|
| Macro fit | Appendix A against the conditions from step 1 | + / 0 / -, with the condition behind it |
| Price | `get_sector_price_performance()` | `median_return_1m`, `_3m`, `_6m` vs `mcap_weighted_return_*`. Leadership that shows in the median is broad; leadership only in the mcap-weighted figure is a few mega-caps |
| Participation | `get_sector_volume_performance(limit=1)` | `one_month_pct`, `three_months_pct`: rising volume behind a move confirms it; a rally on falling volume is suspect |
| Earnings breadth | `get_earnings_season_cohort(sector=<S>, limit=1000)`, one call per sector in parallel | share of `beat_flag = "beat"` vs `"miss"`, and the median `eps_yoy_change` |

Rate each sector:

- **Overweight**: macro fit + and at least two of price, participation and earnings breadth confirm it. Or macro fit 0 with all three strong.
- **Neutral**: mixed evidence, or macro fit + that the market has not confirmed yet (say what would confirm it).
- **Underweight**: macro fit - and price or earnings breadth agreeing, or all three market columns weak.

Keep the **top 1-3 Overweight sectors** (or the sectors the user named) for step 3. If nothing reaches Overweight, keep the strongest Neutral one and say so.

## 3. Stocks inside the chosen sectors

Fetch the stock-screener procedure with `get_workflow("stock-screener")` and run its ad-hoc **steps 1b to 4** inside the chosen sectors:

1. **Base pool (1b):** `get_technical_snapshot(sectors=[<chosen>], <trend flags that fit the regime>, limit≤500)`, **intersected on symbol** with the `get_earnings_season_cohort(sector=...)` rows already fetched in step 2. A name in both pools beats one in either.
2. **Per-symbol criteria (1c-1e):** rank the pool and apply the screener's per-name checks down to a shortlist, keeping the funnel count at every step.
3. **Triage (2):** cut to **at most 5 names**, using the screener's Appendix A.
4. **Research (3):** one card per name with the screener's **Appendix B** brief (one subagent per symbol where your client has them). Add the sector's rating and the macro conditions behind it to each worker's `brief:` line.
5. **Rank (4):** Pursue / Watch / Pass, by the screener's rules.

## Output

Start with the take, not with process.

1. **One-line macro take** ("Late-cycle easing: curve steepening, credit calm, inflation still above target; favours Financials and Industrials").
2. **Pillar table**: one row per pillar: regime, key number(s), `as_of`.
3. **Sector scorecard**: one row per sector scored: macro fit (with its condition), price (median vs mcap-weighted, 1m/3m/6m), participation, earnings breadth, rating. Mark the sectors carried into step 3.
4. **Stock cards** in the stock-screener's card format, ranked.
5. **Funnel**: pillars read -> sectors scored -> sectors chosen -> pool -> shortlist -> researched, then **Screened out:** one line per dropped name and reason, and the filters you used so the user can rerun or tighten the screen.
