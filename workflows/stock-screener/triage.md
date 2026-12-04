# Triage rules by event type

Use these rules in step 2 (Triage) of the stock-screener workflow. Apply them to what is already in hand (the event payload or the pool rows) before making any per-symbol call. The thresholds are defaults: tighten or loosen them to fit the user's brief, and say so.

## market_movement (biggest_mover, biggest_gainer, biggest_loser)

Payload: `intraday_return` (a fraction), `summary` / `emerging` / `fading` / `strengthened` / `weakened` (technical narrative), and `latest_eod_data[0]`, which holds `rvol`, `adv_dollar_30d`, `dollar_volume_pctile`, `return_1m` through `return_12m`, `sector` and `industry`.

Payload notes:
- **`biggest_mover` means biggest gainer:** `intraday_return` is always positive. For down moves, read `biggest_loser`. A long screen reads movers; a short or "what broke" screen reads losers.
- **`latest_eod_data` is the PRIOR session.** Its `rvol`, close and technicals describe yesterday, not today's move. A high prior-day `rvol` means the move started yesterday.

- **Keep** a mover when |intraday_return| ≥ 5% on a liquid name. Confirm with the intraday tape that the move is an outlier for this stock (`zscore` ≥ 3) rather than ordinary volatility.
- **Keep** a mover whose move goes against its sector (check `get_sector_price_performance` once per batch, not once per name). A name that moves with its sector is sector beta: drop it unless it is the leader.
- **Drop** names with `adv_dollar_30d` < $5M or `dollar_volume_pctile` < 20 unless the user asked for small or micro caps.
- **Flag** a move with no news: no earnings, 8-K or analyst event in situate's web. It is either the start of something or noise, and the research step decides which.
- A big move on the day after earnings belongs to the earnings event. Triage it as earnings.

## earnings (eps_update, eps_release, financials_release, transcript_update, ir_publication, 8k_release)

- **Keep** a beat or miss that comes **with a guidance change**, or a large surprise in either direction (≥ 10% versus consensus EPS or ≥ 3% on revenue).
- **Keep** an in-line print with a sharp price reaction. The market is reading something the headline misses.
- **Drop** in-line prints with unchanged guidance and a muted reaction.
- Report plans land a few minutes after the event (the `report_plan` topic). In a stream, don't research the name until it lands unless the user is waiting.

## Filings and news (8k_release, ir_publication, company_update)

- **Keep** 8-Ks with a transaction or capital event: M&A, a buyback or dividend change, guidance, leadership change, an impairment, or a debt raise.
- **Keep** investor decks that introduce new targets or segments (the analysis says "new" or "raised").
- **Drop** routine 8-Ks: votes at the annual meeting, exhibit-only refilings, and compensation plan housekeeping.

## analyst_activity (realtime_ratings_update, financial_estimate_update)

- **Keep** upgrades and downgrades, above all a change in rating *direction* or a firm initiating with a non-neutral rating.
- **Drop** "maintain" actions with price-target tweaks only. Price targets are not evidence on their own.
- Two or more firms moving the same way within about 10 days is convergence: rank it up.
- `financial_estimate_update`: upward revisions to consensus for the next one or two periods are among the best corroborating signals. Keep them when they agree with the price move.

## institutional_ownership (13f_new, 13f_exited, 13f_significant_position_change)

- A 13F event is about the **filer**: the symbol is one of N positions in the filing. Keep it only when the position is meaningful to the filer (share of portfolio) or the filer is a concentrated fundamental manager.
- 13F data is 45+ days old by the time it is filed. It corroborates a thesis but is never a timely trigger on its own.
- Known data noise: phantom filings and CIK changes can show up as fake adds or closes. Check `sec_urls` if a position looks implausible.

## insider (no realtime type; read it with get_insider_activity_summary)

- **Keep** open-market buys by the CEO, CFO or directors, especially clusters (several insiders within a quarter). `net_buy_ratio` > 0 is unusual and worth noting.
- Selling is weak evidence (diversification, 10b5-1 plans). Note it but don't trigger on it.

## strategy and prediction (strategy_update, llm_basket_update, stock_return_prediction_update)

- These are idea sources, not catalysts: a name entering a Flexreport strategy book or ranking high on predicted return is a candidate to research, not a reason to own it.
- Keep them when they agree with a separate event on the same name.
- `news_evolution` is one market-wide snapshot, not a per-symbol event. Use it to frame the batch, not as a candidate.

## Ad-hoc pools (cohort, snapshot, picks)

- **Cohort rows:** `beat_flag` can say "beat" when `eps_actual` is null (HUBG, 2026-12-04) or equals the estimate (EZJ.L). Recompute the surprise from actual vs estimate and don't count a beat you can't see. `eps_yoy_change` is a fraction. A huge `eps_yoy_change` off a tiny base is noise.
- **Snapshot rows:** drop rows whose `as_of_date` is more than ~5 trading days old. They are stale or delisted names (GTLS's row was dated 2026-07-16 on 2026-12-04). `is_50_sma_higher` / `is_200_sma_higher` TRUE means price is BELOW that average.
- **Strategy picks** are a candidate source, not a verdict. Research them like any other name.
- **Rank the pool before shortlisting:** names that pass more criteria come first, then the size of the hit (surprise, distance above trend, YoY growth). Say how many names the pool had and how many survived each step ("cohort 86 → beats 41 → above 200-day 17 → shortlist 15 → researched 5").
