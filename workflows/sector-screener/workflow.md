---
name: sector-screener
title: Sector screener: top-down ideas from the macro backdrop
appendices: sector-map.md
description: Top-down screen from the macro regime to sectors to stocks. For "which sectors should I overweight?", "what does the macro backdrop favour?", "top-down ideas", "where should I be positioned given rates and inflation?". Reads the macro regime pillar by pillar, scores the 11 sectors on macro fit, price, participation, earnings breadth and valuation, rates them Overweight / Neutral / Underweight (with beta, realized volatility, hedge fund positioning, analyst upgrades / downgrades, forward consensus growth, earnings-call themes and Fed tone as context), then screens for stocks inside the favoured sectors with the stock-screener's research loop. The rankings are general information, not investment advice.
---

# Sector screener

Go top-down: read the macro regime, decide which sectors it favours and whether the market agrees, then look for stocks inside those sectors. The Flexreport Finance MCP server supplies the tools (called by their bare names here; your client prefixes them, e.g. `mcp__flexreport__get_macro_signals`). This workflow supplies the order and the decision rules. **Appendix A** maps macro conditions to the sectors they tend to favour or hurt.

```
MACRO REGIME (13 pillars) -> SECTOR SCORECARD (11 sectors) -> TOP 1-3 SECTORS -> STOCKS (<=5 researched) -> OUTPUT
```

## Ground rules

- **Use only Flexreport.** Do not fill gaps with web search. Name the gap instead: "no derived signal for fiscal".
- **Date every macro number.** Each macro row carries `as_of`, the date of the reading, not today. Quote it; monthly and quarterly series can be weeks old. For a `derived` row, `as_of` is the date the signal was calculated, and its inputs can be older.
- **Read the field the row tells you to.** A `non_derived` row's `transform_class` says which fields are its signal: `bp_delta_z` -> `chg_*_bp` + `zscore_2y`; `growth_yoy` -> `yoy_pct`; `level_z_pct` -> `zscore_2y` + `pctile_5y`; `pct_change_z` / `smoothed_pct` -> `chg_*` + `trend`.
- **Never guess an identifier.** Take `signal_key` only from the keys listed in `get_macro_signals`' `signal_key` description; `fred_lookup` before passing `series_id`.
- **Macro is a prior, not a verdict.** Appendix A says what a regime *tends* to favour. A sector earns Overweight only when price and earnings confirm it.
- **Mind the units.** The sector-performance tools return percents (1.25 = +1.25%); in the earnings tools `beat_rate`, `miss_rate`, `median_eps_yoy_change` and `eps_yoy_change` are fractions (0.12 = 12%): multiply by 100 before showing a %. In `get_sector_valuation`, the multiples (`priceTo*`, `evTo*`) are x (18.5 = 18.5x) and the yields (`earningsYield`, `freeCashFlowYield`, `dividendYield`) are fractions (0.05 = 5%): multiply by 100 for a %. In `get_sector_beta`, `median_beta` is a plain number (1.15), not a %. In `get_13f_sector_weights`, `weight_pct` is a percent (27.88 = 27.88%) and `weight_chg_pts` is percentage points: show them as they are. In `get_sector_rating_actions`, `upgrades`, `downgrades` and `net_upgrades` are counts of firm actions and `upgrade_share_pct` is a percent (43.8 = 43.8%). In `get_sector_estimate_growth`, every `*_pct` field (`ntm_eps_growth_pct`, `ntm_revenue_growth_pct`, `next_quarter_eps_growth_pct`, ...) is a percent (12.5 = 12.5%) and `n_ntm_eps_growth` / `n_symbols` are company counts: show them as they are. In `get_sector_realized_volatility`, `median_realized_volatility_30d` and `median_realized_daily_volatility` are decimals (0.35 = 35%): multiply by 100 for a %, and show a change as vol points. In `get_earnings_call_themes`, `share_prior` and `share_recent` are fractions of the group's calls (0.49 = 49% of calls) and `share_change` is a fraction: multiply by 100 for a % and for pts. In `get_fed_speech_signals`, `share_recent` is a fraction (multiply by 100 for a %) and `stance_change` is on a -2 (dovish) to +2 (hawkish) scale, not a %: show it as it is.
- **Read the `*_pct` price fields.** `get_sector_price_performance` returns its values in the `*_pct` fields (`median_return_1m_pct`, `median_return_3m_pct`, `mcap_weighted_return_3m_pct`, ...). The same fields without `_pct` come back null; a null there is not missing data.

## 1. Macro regime

1. Call `get_macro_signals` **once** with **all 13 pillars** and the default `limit`: `pillar=["commodities", "credit_risk", "equity", "financial_conditions", "fiscal", "growth_activity", "inflation", "labor", "money_liquidity", "other", "rates_curve", "usd_fx", "volatility_uncertainty"]`. Read `derived` first for the regime (spreads, real rates, breakevens, volatility): lead with each row's `regime` label, backed by `value`, `chg_1m` / `chg_3m` and `zscore_2y` (`regime` can be null; then describe the state from those numbers). Then read `non_derived` for the evidence (growth, jobs, inflation, housing, commodities), each row by its `transform_class`. `derived` has no signals for growth, housing or commodities, so do not rest a conclusion on it alone. Where a derived signal and its FRED series disagree on a change, quote the FRED series.
2. Then make a narrower `get_macro_signals(pillar=[...])` call **only for the pillars the brief touches** (e.g. "rates and inflation" -> `["rates_curve", "inflation"]`). With fewer pillars, `limit` leaves room for more of their series. Skip this call when the brief names no pillar.
3. After the `get_macro_signals` calls, call `get_fed_speech_signals()` **once**. Read its first row, the stance shift (`kind` 'stance shift'): the direction (`stance_change` above 0 is a hawkish shift, below 0 dovish, on the -2 to +2 scale), its `metric` with `period_before` -> `period_after`, and its `headline`. It is computed quarterly, so date it with `run_date`: it can be months old.
4. Summarise **each pillar in one line**: the regime, the one or two numbers behind it, the `as_of` date, and the direction ("rates_curve: steepening, 2s10s +38bp over 3m, z 1.4, as of 2025-06-13"). Say "no data" for a pillar with no rows rather than inferring one. Add one **Fed tone** line: the stance-shift direction and metric (`period_before` -> `period_after`), its headline, and `run_date` (e.g. "Fed tone: hawkish shift, mean stance -0.3 -> +0.4 (2024Q4-2025Q1 -> 2025Q2): 'Officials push back on cuts', run 2025-07-01"). The Fed tone frames rates_curve and inflation; it is not a pillar and does not set a condition on its own. Where it disagrees with those pillars' data, quote the data.
5. From those lines, name the conditions in Appendix A that hold now (e.g. "curve steepening", "credit widening"). These set each sector's macro fit in step 2.

If the user gives their own macro view ("assume cuts are coming"), take it as the regime, say so, and still show what the data says next to it.

## 2. Sector scorecard

Score all 11 sectors (Basic Materials, Communication Services, Consumer Cyclical, Consumer Defensive, Energy, Financial Services, Healthcare, Industrials, Real Estate, Technology, Utilities), or only the sectors the user named. Make the calls in one parallel batch where you can:

| Column | Source | Read |
|---|---|---|
| Macro fit | Appendix A against the conditions from step 1 | + / 0 / -, with the condition behind it |
| Price | `get_sector_price_performance()` | `median_return_1m_pct`, `_3m_pct`, `_6m_pct` vs `mcap_weighted_return_*_pct` (the fields without `_pct` are null). Leadership that shows in the median is broad; leadership only in the mcap-weighted figure is a few mega-caps |
| Participation | `get_sector_volume_performance(limit=1)` | `one_month_pct`, `three_months_pct`: rising volume behind a move confirms it; a rally on falling volume is suspect |
| Earnings breadth | `get_earnings_season_cohort_summary(group_by=["sector", "sp_index"], country="US")`, **one call** for all sectors | per sector and per leg: n (`company_count`), beat % (`beat_rate`), median EPS growth (`median_eps_yoy_change`), plus the combined figures (see below) |
| Valuation | `get_sector_valuation(countries=["US"], ratios=["priceToEarningsRatio", "evToEBITDA", "freeCashFlowYield"])`, **one call** for all sectors (33 rows) | per sector: `median` P/E (x), `median` EV/EBITDA (x), `median` FCF yield (x100 for %), and `n_in_stats` / `n_symbols` for P/E (see below) |
| Beta | `get_sector_beta(sp_index=true, marketcap_types=["Large-cap"])`, **one call**, one row per sector | per sector: `median_beta`, high / low beta (see below) |
| Volatility | `get_sector_realized_volatility(sp_index=true, marketcap_types=["Large-cap"], days=30)`, **one call**, one row per sector per trading day | per sector: latest `median_realized_volatility_30d` (x100 for %) and its change vs the first date, high / low vol, rising / falling (see below) |
| Positioning | `get_13f_sector_weights(manager_type=["Hedge Fund", "Mutual Fund Manager"], limit=1)`, **one call** (22 rows) | per sector: hedge fund `weight_pct` and `weight_chg_pts`, mutual fund `weight_pct`, the quarter-end `date`, overweight / underweight (see below) |
| Analyst actions | `get_sector_rating_actions(countries=["US"], days=90)`, **one call**, one row per sector | per sector: `upgrades` / `downgrades`, `net_upgrades`, `upgrade_share_pct`, upgrades leading / downgrades leading (see below) |
| Forward growth | `get_sector_estimate_growth(countries=["US"])`, **one call**, one row per sector | per sector: `ntm_eps_growth_pct` (with `n_ntm_eps_growth` / `n_symbols`), `ntm_revenue_growth_pct`, `next_quarter_eps_growth_pct`, above / below median growth (see below) |
| Call themes | `get_earnings_call_themes(limit=1)`, **one call**, the marketcap_type 'all' rows | per sector: top-of-mind headline with `share_recent`, emerging and fading headlines with `share_prior` -> `share_recent` (x100 for %), `period_after` (see below) |

**Earnings breadth.** Reading only S&P 500 members misses the breadth beyond the index, so each sector has two legs, and one call returns both for every sector:

`get_earnings_season_cohort_summary(group_by=["sector", "sp_index"], country="US")`

It returns 22 rows: for each of the 11 sectors, an S&P 500 leg (`sp_index = true`) and a beyond-S&P leg (`sp_index = false`). `country="US"` keeps out foreign listings and ADR duplicates of names already counted. Ignore any row with a null `sector`. For each sector:

1. **Per leg**, read **n** = `company_count`, **beat %** = `beat_rate` x100 and **median EPS growth** = `median_eps_yoy_change` x100 (both are fractions). The median covers only the `eps_yoy_count` companies with a prior-year EPS.
2. **Combined:** **n** = the sum of the two legs' `company_count`; **beat %** = the sum of the two legs' `beat_count` / combined n. Do not average the two `beat_rate`s.
3. **Median EPS growth for the rating:** medians cannot be combined, so use the **larger leg's** median: the beyond-S&P leg's when its n is larger, otherwise the S&P leg's. Show both legs' medians in the scorecard.
4. If a sector has only one leg (the other returned no row), use that leg's figures and say so in **Data gaps**.

The rating uses the combined beat % and the larger leg's median EPS growth.

**Optional drill-down, only for a sector you carry into step 3 or rate Overweight:** `get_earnings_season_cohort_summary(group_by=["marketcap_type"], sector=<S>, country="US")` shows whether breadth holds across small, mid and large caps. Do not run it for every sector.

`get_earnings_season_cohort` (one row per company) is for name-level work in step 3, not for breadth. **Never print cohort rows** in the scorecard; only the summary figures (n, beat %, median EPS growth) go into the answer.

**Fallback, only if `get_earnings_season_cohort_summary` errors:** compute breadth by hand from `get_earnings_season_cohort`. For each sector, call it with `sp_index=true` and with `sp_index=false`, both with `country="US"` and `limit=1000`, batched by `marketcap_type` (one call per bucket: Micro-cap, Small-cap, Medium-cap, Large-cap, Mega-cap). Pace the calls to stay under 100 requests a minute. In each leg, drop rows that repeat another row's `date` and `eps_actual` (share classes and alternate listings), then compute n (rows left), beat % (share of rows with `beat_flag = "beat"`) and median EPS growth (median of the non-null `eps_yoy_change` x100), and combine the legs as above. A call that returns exactly 1000 rows was truncated to the latest reporters: keep its figures but name it in Data gaps. Say in **Data gaps** that earnings breadth was computed by hand from the per-company cohort because the summary tool failed.

**Valuation.** One call returns all sectors:

`get_sector_valuation(countries=["US"], ratios=["priceToEarningsRatio", "evToEBITDA", "freeCashFlowYield"])`

It returns 33 rows, one per (sector, ratio). Values are trailing-twelve-month. For each sector, show the `median` P/E and `median` EV/EBITDA as multiples (18.5x), the `median` FCF yield x100 as a % (it is a fraction), and `n_in_stats` / `n_symbols` for P/E. The multiples cover only companies with a positive value, so a low `n_in_stats` / `n_symbols` means many loss-makers: when P/E `n_in_stats` is under half of `n_symbols`, P/E is not a useful read for that sector; lean on EV/EBITDA, or on FCF yield if EV/EBITDA is also thin, and name the sector in **Data gaps**.

Compare each sector with the **median sector** (the median of that column across the sectors scored):

- **Rich**: median P/E **and** median EV/EBITDA both above the median sector's.
- **Cheap**: both below.
- Otherwise leave it unmarked.

Cross-sector gaps are partly structural (Technology usually trades above Energy), so say so when you call a sector rich or cheap: it is a relative read, not a mispricing.

**Optional drill-down, only for a sector you carry into step 3:** `get_sector_valuation(sectors=[<S>], countries=["US"], sp_index=true)` and `get_sector_valuation(sectors=[<S>], countries=["US"], sp_index=false)` show whether the S&P 500 members trade at a premium to the rest of the sector. Do not run it for every sector.

**Beta, Volatility and Positioning add context only: they never change a rating.**

**Beta.** One call returns one row per sector:

`get_sector_beta(sp_index=true, marketcap_types=["Large-cap"])`

Show each sector's `median_beta` as a plain number (1.15, not a %), labelled **S&P 500 large caps**. Compare it with the **median sector** (the median of `median_beta` across the sectors scored): mark a sector **high beta** above it and **low beta** below it. For an Overweight sector that is also high beta, say the call adds market risk.

**Volatility.** One call returns one row per sector per trading day over the last 30 days:

`get_sector_realized_volatility(sp_index=true, marketcap_types=["Large-cap"], days=30)`

For each sector, take the **latest date's** `median_realized_volatility_30d` x100 as a % (it is a decimal: 0.24 = 24%), labelled **S&P 500 large caps**, and its change vs the **first date** in the window, in vol points. Do not average the daily rows. Compare the latest figure with the **median sector** (the median of the latest `median_realized_volatility_30d` across the sectors scored): mark **high vol** above it and **low vol** below it, and mark **rising** or **falling** by the sign of the change. When the latest row's `n_symbols` is under 5, show the figure, leave it unmarked and say **thin**. If a sector has no row, show "no data" and name it in **Data gaps**.

For an Overweight sector that is **high beta and high vol with vol rising**, say the call adds market risk.

**Positioning.** One call returns 22 rows, a Hedge Fund row and a Mutual Fund Manager row for each sector:

`get_13f_sector_weights(manager_type=["Hedge Fund", "Mutual Fund Manager"], limit=1)`

For each sector, show the hedge fund `weight_pct`, its `weight_chg_pts`, the mutual fund `weight_pct`, and the quarter-end `date` (13Fs are filed up to 45 days after it). Weights are percents (27.88 = 27.88%) and `weight_chg_pts` is percentage points; a null `weight_chg_pts` is shown as n/a. Mark hedge funds **overweight** when their `weight_pct` is above the mutual funds' `weight_pct`, otherwise **underweight**. Weights move with prices as well as trades, so **do not call a weight change buying or selling**: say the weight rose or fell. If a sector has no row (or only one of the two), show what came back, leave it unmarked, and name it in **Data gaps**.

**Analyst actions and Forward growth add context only: they never change a rating.**

**Analyst actions.** One call returns one row per sector that had at least one action:

`get_sector_rating_actions(countries=["US"], days=90)`

For each sector, show `upgrades` / `downgrades`, `net_upgrades` and `upgrade_share_pct` (a percent: 43.8 = 43.8%), labelled **last 90 days**. The counts are firm actions, not companies. Compare `upgrade_share_pct` with the **median sector** (the median of `upgrade_share_pct` across the sectors scored that have one): mark **upgrades leading** above it and **downgrades leading** below it. Downgrades usually outnumber upgrades market-wide, so do not compare with 50%. When a sector has under 10 upgrades + downgrades, show the counts, leave it unmarked and say **thin**. A sector with no row had no actions in the window: show "no actions", leave it unmarked, and name it in **Data gaps**.

**Forward growth.** One call returns one row per sector:

`get_sector_estimate_growth(countries=["US"])`

For each sector, show `ntm_eps_growth_pct` with `n_ntm_eps_growth` / `n_symbols` (growth is measured only where the base is positive), `ntm_revenue_growth_pct` and `next_quarter_eps_growth_pct`, all percents (12.5 = 12.5%). These compare consensus with consensus, never reported results. Compare `ntm_eps_growth_pct` with the **median sector** (the median of `ntm_eps_growth_pct` across the sectors scored): mark growth **above median** or **below median**. Do not mark on `next_quarter_eps_growth_pct`: a low base can make it extreme (e.g. Energy +78%). If a sector has no row or a null `ntm_eps_growth_pct`, show what came back, leave it unmarked, and name it in **Data gaps**.

For an Overweight sector with below-median forward growth **and** downgrades leading, say **estimates are not confirming the call**.

**Call themes add context only: they never change a rating.**

**Call themes.** One call returns, for each sector and market-cap group, one top-of-mind, one emerging and one fading theme:

`get_earnings_call_themes(limit=1)`

Use only the rows with `marketcap_type` 'all' (the whole sector). For each sector, show the **top of mind** theme's `headline` with `share_recent`, and the **emerging** and **fading** themes' `headline`s with `share_prior` -> `share_recent`, all x100 as a % of the sector's calls (they are fractions: 0.49 = 49% of calls), dated with `period_after` (the read is quarterly). Use the themes to explain the price and earnings reads (e.g. tariffs fading in Industrials), **never to rate**. If a sector has no 'all' rows, show "no themes" and name it in **Data gaps**.

**Optional drill-down, only for a sector you carry into step 3:** `get_earnings_call_themes(sector=<S>, marketcap_type=<bucket of the step 3 pool>)` shows what that cap group's calls discuss. Do not run it for every sector.

**Rate each sector.** Market evidence decides the rating; macro fit only adjusts it. Compare each sector with the **median sector** (the median of that column across the sectors scored):

- **Price leader**: `median_return_3m_pct` **and** `mcap_weighted_return_3m_pct` both above the median sector. **Price laggard**: both below.
- **Earnings leader**: combined beat % **and** the larger leg's median EPS growth both above the median sector. **Earnings laggard**: both below.

Then:

- **Overweight**: price leader **and** earnings leader, with macro fit not -.
- **Underweight**: price laggard **and** earnings laggard; or price laggard with macro fit -.
- **Neutral**: everything else.

A - macro fit can never mark a price leader Underweight. Participation does not change the rating; use it to qualify the price read in the scorecard. Valuation does not change the rating either; use it to qualify it: flag an Overweight sector that is also **rich** as **crowded / priced in**.

In the scorecard, mark each macro prior (+ or -) **confirmed** or **not confirmed** by the market columns: a + is confirmed when the sector is a price leader and an earnings leader, a - when it is a price laggard and an earnings laggard. A 0 fit has no prior to confirm.

Keep the **top 1-3 Overweight sectors** (or the sectors the user named) for step 3. If no sector is Overweight, carry forward the **Neutral sector with the best macro fit among the price leaders or earnings leaders**, and say so.

## 3. Stocks inside the chosen sectors

Fetch the stock-screener procedure with `get_workflow("stock-screener")` and run its ad-hoc **steps 1b to 4** inside the chosen sectors:

1. **Base pool (1b):** `get_technical_snapshot(sectors=[<chosen>], <trend flags that fit the regime>, limit≤500)`, **intersected on symbol** with `get_earnings_season_cohort(sector=<chosen>, country="US", limit=1000)` (one row per company; reuse the rows if the step 2 fallback already fetched them). A name in both pools beats one in either.
2. **Per-symbol criteria (1c-1e):** rank the pool and apply the screener's per-name checks down to a shortlist, keeping the funnel count at every step.
3. **Triage (2):** cut to **at most 5 names**, using the screener's Appendix A.
4. **Research (3):** one card per name with the screener's **Appendix B** brief (one subagent per symbol where your client has them). Add the sector's rating and the macro conditions behind it to each worker's `brief:` line. Keep the screener's per-name valuation check (price vs consensus forward EPS from `get_analyst_estimates`) and name it in each card. Next to it, show the sector's median TTM P/E and its p25-p75 range from step 2, labelled so the user can tell them apart: the name's figure is **forward**, the sector's is **trailing**.
5. **Rank (4):** Pursue / Watch / Pass, by the screener's rules.

## Output

Start with the take, not with process.

1. **One-line macro take** ("Late-cycle easing: curve steepening, credit calm, inflation still above target; favours Financials and Industrials").
2. **Pillar table**: one row per pillar: regime, key number(s), `as_of`. Under it, the **Fed tone** line: stance-shift direction and metric (`period_before` -> `period_after`), headline, `run_date`; where it disagrees with the rates_curve or inflation data, quote the data.
3. **Sector scorecard**: one row per sector scored: macro fit (with its condition, and the prior marked confirmed / not confirmed), price (median vs mcap-weighted, 1m/3m/6m), participation, earnings breadth, valuation, beta, volatility, positioning, analyst actions, forward growth, call themes, rating. Show both legs in the earnings column, each as beat % / median EPS growth with its n (e.g. "S&P 100% / +29% (n 68); beyond 90% / +29% (n 282)"), plus the combined beat % the rating used, so the user can see when earnings strength is confined to the S&P 500 (e.g. Consumer Defensive: S&P 93% beat, beyond 72%). Add the market-cap drill-down for a carried sector if you ran it. In the valuation column show median P/E, median EV/EBITDA and median FCF yield %, the P/E `n_in_stats` / `n_symbols` (e.g. "P/E 24.1x (n 410/520); EV/EBITDA 16.3x; FCF yield 3.1%"), and the rich / cheap mark; flag an Overweight sector that is also rich as **crowded / priced in**. Add the S&P vs rest valuation drill-down for a carried sector if you ran it. In the beta column show `median_beta` labelled S&P 500 large caps and the high / low beta mark (e.g. "1.21 (S&P 500 large caps), high beta"); say when an Overweight sector's call adds market risk. In the volatility column show the latest 30-day realized vol % labelled S&P 500 large caps, its change in vol pts since the first date, and the high / low vol and rising / falling marks or **thin** (e.g. "24.3% (S&P 500 large caps), +3.1 pts over 30 days, high vol, rising"); for an Overweight sector that is high beta and high vol with vol rising, say the call adds market risk. In the positioning column show the hedge fund weight with its change in pts, the mutual fund weight, the over / underweight mark and the quarter-end date (e.g. "HF 27.9% (+1.2 pts) vs MF 24.5%, overweight, as of 2025-06-30"). In the analyst actions column show upgrades / downgrades, net upgrades and the upgrade share, labelled last 90 days, with the upgrades / downgrades leading mark or **thin** (e.g. "14 up / 18 down, net -4, 43.8% upgrades (last 90 days), upgrades leading"). In the forward growth column show NTM EPS growth with its n, NTM revenue growth and next-quarter EPS growth, with the above / below median mark (e.g. "NTM EPS +12.5% (n 380/450); NTM revenue +6.2%; next qtr EPS +9.8%, above median"); for an Overweight sector with below-median forward growth and downgrades leading, say estimates are not confirming the call. In the call themes column show the top-of-mind headline with its share of calls, then the emerging and fading headlines with share before -> after, dated with `period_after` (e.g. "Top: 'AI capex lifts orders' 49% of calls; emerging: 'Data-center power demand' 12% -> 27%; fading: 'Tariff costs' 38% -> 19% (2025Q2)"); add the cap-group drill-down for a carried sector if you ran it. Beta, volatility, positioning, analyst actions, forward growth and call themes never change the rating. Mark the sectors carried into step 3.
4. **Stock cards** in the stock-screener's card format, ranked, each naming its valuation check (price vs consensus forward EPS) next to the sector's median TTM P/E and its p25-p75 range, labelled forward (the name) vs trailing (the sector).
5. **Funnel**: pillars read -> sectors scored -> sectors chosen -> pool -> shortlist -> researched, then **Screened out:** one line per dropped name and reason, and the filters you used so the user can rerun or tighten the screen.
6. **Data gaps**: any gap you hit (e.g. a pillar with no data, a sector with only one earnings leg, a sector with no positioning row, a sector with no analyst actions row or a thin actions read (under 10 upgrades + downgrades), a sector with no forward growth row or a null `ntm_eps_growth_pct`, a sector with no volatility row or a thin vol read (latest `n_symbols` under 5), a sector with no earnings-call themes rows, a sector whose P/E `n_in_stats` is under half of `n_symbols`, so P/E is not a useful read there and the valuation leans on EV/EBITDA, or on FCF yield if EV/EBITDA is also thin, or, if the fallback ran, that breadth was computed by hand and any cohort call that returned exactly its `limit` rows and was truncated: name the sector and the leg).
7. **Not-advice line**, word for word: *Not investment advice: these sector ratings and stock rankings are general information from public data, not a recommendation for your own money. Flexreport is not paid to promote any company it covers and holds no positions in them.*
