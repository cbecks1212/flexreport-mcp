---
name: stock-screener
title: Stock screener: find new opportunities
appendices: triage.md, worker.md
description: Find new stock opportunities from live events crossing the wire (a pasted event, "what's moving", watching the stream) or an ad-hoc screen ("small-cap software with accelerating revenue", "pitch me new longs in industrials", "oversold quality large caps"). Also for idea-shaped questions about today's flow ("any upgrades that point to an idea?", "anything actionable in today's earnings?") and for "is this event an opportunity?". A multistep screener: source candidates, triage them, research the survivors one symbol at a time, rank them Pursue / Watch / Pass. The rankings are general information, not investment advice.
---

# Stock screener

Find new opportunities by narrowing many candidates to a few names that are worth the user's time. The Flexreport Finance MCP server supplies the tools (called by their bare names here; your client prefixes them, e.g. `mcp__flexreport__situate`). This workflow supplies the order, the loops and the decision rules. Follow it step by step; the appendices at the end hold the triage rules (A) and the per-symbol research brief (B).

There are two entry modes, and both run the same funnel:

| Mode | Triggered by | Posture |
|---|---|---|
| **Live** | an event dict, "what's moving / on the wire", "watch the stream" | Tactical: is this move or filing the start of something, and does it have legs? |
| **Ad-hoc** | criteria, a theme, "pitch me ideas in X" | Research: which names fit the brief, and which have a catalyst behind them? |

```
SOURCE (many) -> TRIAGE (cheap, no per-symbol calls) -> RESEARCH (<=5, one worker each) -> RANK -> OUTPUT
```

No single path fits every event. The procedure below sets the order and the stopping rules; which tools you call inside each step depends on the event, the catalyst and the company.

## Ground rules

- **Use only Flexreport.** Do not fill gaps with web search or sec.gov. Name the gap instead: "no Q3 transcript on file".
- **Never pull an unfiltered realtime list.** `list_realtime_events(event_type="biggest_mover")` with no `tickers` returns ~55 events and ~470K characters. Get the tickers from `situate` first, then narrow every `list_realtime_events` call with `tickers=[...]`.
- **Prefer synchronous calls to async jobs.** The cohort, snapshot, realtime and per-company tools answer in seconds. `explore_data_catalogue` is queued behind other heavy jobs and can sit PENDING for minutes, so never let a screen depend on it: test criteria with synchronous calls, and use explore only for something nothing else can test. If you start one, keep working in parallel, and if it hasn't finished when the synchronous screen is done, say so and go on.
- **Weigh evidence, not price targets.** Estimate revisions, guidance, insider trades from the open market, 13F flows and the stated reasoning count. Price targets are context at most.
- **Clean the numbers.** Event payloads carry float noise ("9.18999999..."), even inside the summary text: round it. `intraday_return` and `return_*` are fractions (0.088 = 8.8%). `biggest_mover` is the gainers list (always positive); losers come from `biggest_loser`. The sector-performance tools return percents already.
- **Treat an empty result as a fact about the cache, not the market.** An empty realtime list means the 12-hour cache is cold for that type. Say so.

## 1. Source candidates

### Live mode

- **Events given** (pasted JSON, a dict from a stream): those are the candidates. Note each event's `event_type`, `symbol` and `timestamp`.
- **"What's moving / on the wire"**: call `situate` with no symbols, passing the user's words as `question`, or `family` / `event_types` when you can name them (families: `market_movement`, `earnings`, `news`, `analyst_activity`, `institutional_ownership`, `strategy`, `prediction`; types: `list_options("event_types")`). Read `order` and `types[T].cache` (count, tickers). Then call `list_realtime_events(event_type=T, tickers=[...])` for the types in `order`, narrowed to the tickers just listed and skipping any type whose `cache.count` is 0.
- **"Watch / stream"**: see **Live loop** below.

### Ad-hoc mode: a multistep screen

This procedure *is* the screener: build the pool yourself from the tools below, so every filter is one you can see, explain and loosen.

**a. Split the brief into criteria** and file each one by where Flexreport can test it:

| Criterion type | Example | Tested by | Cost |
|---|---|---|---|
| Universe | sector, market cap, S&P 500 member, country | filters on the set-level tools below | free |
| Latest print | "beat", "EPS growth", "revenue surprise" | `get_earnings_season_cohort(sector, marketcap_type, sp_index, country, limit)` | 1 sync call |
| Trend / technical | "oversold", "above the 200-day", "breakout", "momentum" | `get_technical_snapshot(sectors, marketcap_types, sp_index, <flags>, indicators, limit≤500)` | 1 sync call |
| Event-driven | "upgraded this week", "moving today", "new 13F stake" | `situate` (no symbols), then `list_realtime_events(event_type, sector=[...], market_cap=[...])` | 1-3 sync calls |
| Flexreport's own ideas | "what are your models long" | `get_stock_picks`; `get_strategy_swaps` for recent adds | 1 sync call |
| Multi-period fundamentals | "revenue growth > 15% YoY", "margins expanding 3 quarters", "FCF positive" | `company_financials(symbol, limit=5, line_items=[<1-2 items>])` per name, **in parallel**, across the top ~30 of the ranked pool (sync, seconds each) | per name |
| Analyst stance | "rated Buy", "recent upgrades" | `get_analyst_rating_summary(symbol)` per shortlisted name | per name |
| Ownership / insiders | "hedge funds adding", "insider buying" | `get_insider_activity_summary`, `get_13f_ownership_by_manager_type` per name; `get_13f_position_changes(cik)` to start from a manager | per name |

Check enum values before using them (`list_options("sectors" | "market_cap" | "countries")`, `list_sub_industries([...])`). The set-level tools above validate sectors and caps and return 422 on a guess.

**b. Build the base pool** from the cheapest set-level source that matches the core of the brief: the cohort for fundamentals, the snapshot for technicals, realtime for events. When the brief spans two of these, call both and **intersect on symbol**. A name in both pools beats one in either.

**c. Apply per-symbol criteria to the ranked pool.** Rank the pool by how strongly it hits the set-level criteria (surprise size, EPS growth, distance above trend). Test the cheapest per-name criterion (usually `company_financials`) on the top ~30 **in parallel, in one message**, then the next criterion (analyst stance, ownership) on the names that pass, down to a shortlist of at most 15. Keep count at every step: the output reports the funnel ("cohort 129 → beats 74 → revenue growth > 15% 18 → Buy-rated 11 → researched 5"). Keep these checks lean: `company_financials(symbol, limit=5, line_items=[<only the 1-3 items the criterion needs>])`. Use one `get_technical_snapshot(symbols=[...], limit=<n>)` for the whole shortlist; never loop it.

**d. A saved screen beats a new one.** If the user has saved a screen of the same shape (`list_saved_queries`; the list is large, so scan it for a matching `metadata.summary`), `run_saved_query(..., values={...})` re-runs it synchronously in seconds.

**e. If the pool comes back empty,** relax ONE criterion (the least central to the brief) and say which. If it comes back huge, tighten the cap bucket or add a trend flag before shortlisting.

Optional context for any screen: `get_sector_price_performance` (is the sector leading or lagging?) and `list_earnings_announcements(sector, market_cap, start_date, end_date)` (who has a print coming that will settle the idea?).
Top-down briefs ("which sectors should I overweight?", "what does the macro backdrop favour?") start with `get_workflow("sector-screener")`, which picks the sectors from the macro regime and then runs steps 1b-4 here inside them.

## 2. Triage (no per-symbol calls yet)

Cut to **at most 5 names** (or the number the user asked for) using only what is already in hand. Cut the weakest first, never by order of arrival. Name the strongest name you cut as "next up". See **Appendix A** for the per-event-type rules. In short:

- **Is the event material?** An earnings beat or miss with a guide change, an 8-K with a real transaction, a big mover that is an outlier on today's intraday tape, a 13F new position by a meaningful manager, or an analyst upgrade or downgrade all qualify. A purely technical drift on thin dollar volume does not.
- **Is the stock investable?** Drop micro-liquidity names (`adv_dollar_30d` well under $5M) unless the user asked for small caps.
- **Is it new?** Dedupe symbols. In a stream, skip names already researched this session unless a new event type arrived.
- **Prefer convergence.** A name hit by two independent signals (e.g. a mover plus an analyst upgrade, or a screen hit plus insider buying) beats a single strong one.

Write down what you dropped and why, in one line each. That list goes in the output.

## 3. Research the survivors (the per-symbol loop)

Research each surviving symbol separately with the same procedure. **If you have a subagent tool (in Claude Code, the Agent/Task tool) and 3 or more survivors, dispatch one subagent per symbol in parallel** (one message, several agent calls) rather than researching them one after another in your own context: each gets a clean context, and the cards come back comparable. Give each subagent the **Appendix B** brief verbatim, followed by:

```
symbol: <TICKER>
mode: live | ad-hoc
trigger: <the event JSON, or the criteria this name passed, with the values>
evidence: <what you already fetched for this name: the financial rows, analyst consensus, snapshot row, tape read. The worker won't fetch these again>
brief: <the user's ask in one line>
```

With one or two names, or where your client has no subagents (e.g. claude.ai chat), follow Appendix B yourself for each name in turn. Write each card before starting the next name, and batch calls that take several symbols (`get_technical_snapshot`, `get_latest_report`) across the survivors. In short:

1. **Anchor**: `situate(symbols=[S])`, with `event_type` + `card_types` set to the trigger's type in live mode. This gives you what happened and in what order, what is coming next, and the `fetch` / `read_by` hints for the next calls.
2. **Follow the catalyst** the anchor points to: the event payload (`list_realtime_events(event_type, tickers=[S])` while it is still in the 12h cache), earnings (`get_earnings_history`, `get_transcript_guidance`), the deck (`get_ir_document_analysis`), the tape (`detect_intraday_outlier_jumps` during market hours, `get_technical_snapshot(symbols=[S])`).
3. **Value it**: price against consensus forward EPS (`get_analyst_estimates`), and free-cash-flow yield when the financials are in hand. A great quarter at a price that already discounts it is a Watch, not a Pursue.
4. **Corroborate**: does it have legs? Check insiders (`get_insider_activity_summary`), analysts (`get_analyst_rating_actions`, `get_analyst_estimates` for revisions), institutions (the ownership block of `get_company_snapshot`, or `get_13f_ownership_by_manager_type`), and the next catalyst date (`list_earnings_announcements(symbols=[S])`).
5. **Pull Flexreport's research**: `get_latest_report([S])`. Use its `stale` / `age_hours` to say how current it is. If the verdict hinges on it, the report is fresh, and you have a shell, read it as text (`pdftotext`), never as page images, which flood the context.

The output of each name is a **card** (format below). Keep the raw tool output out of the final answer.

## 4. Rank

Order the cards by **conviction × timeliness**:

- **Pursue**: a fresh catalyst and at least one independent corroborating signal, with no contradicting signal of similar weight.
- **Watch**: a real catalyst but no corroboration yet, or a clear dated trigger ahead (earnings in under 3 weeks, a pending deal) that will settle it.
- **Pass**: the move is explained by noise, the evidence contradicts itself, or the thesis depends on data Flexreport doesn't have.

Don't pad. Two Pursues and three Passes is a good result.

Calibrate the bar. Routine insider selling, maintain-only analyst actions and a stock that hasn't bounced yet are **not** contradicting signals; they are the normal state. If nothing reaches Pursue, say which name is closest and the single dated data point that would upgrade it.

## Output

Lead with a one-line take on the batch ("2 of 14 movers are worth a look; the rest are sector beta"), then one card per researched name:

```
### TICKER: Pursue | Watch | Pass  (short-term | long-term)
**What happened:** one or two sentences, with dates and numbers.
**Why it matters:** the mechanism, plus the corroborating or contradicting signals and their sources.
**Going forward:** the next dated catalyst; what would confirm it; what would break it.
Data gaps: <only if any>.  Report: <age, fresh/stale>.
```

Start with the take, not with process ("I fetched the workflow...", "Let me..."). Don't paste presigned report URLs into cards: give the report's age, and offer the link.

Close with the **funnel** (how many names at each step), then **Screened out:** one line per dropped name and reason, then the filters or event types you used, so the user can rerun or tighten the screen.

End every answer with this line, word for word: *Not investment advice: these rankings are general information from public data, not a recommendation for your own money. Flexreport is not paid to promote any company it covers and holds no positions in them.*

## Live loop

Use this when the user asks to watch the stream and screen it as it runs:

1. **Seed from the cache first.** Run the "What's on the wire" sourcing above (situate with no symbols, then narrowed `list_realtime_events`) and triage the last 12 hours, so the user has ranked leads before the first stream read. Movers publish in batches at about :04 and :34 past the hour, so a few minutes of streaming often returns nothing new.
2. Start `stream_events(topics=[...])` with the families that fit the brief. The default is `["market_movement", "earnings", "analyst_activity", "report_plan"]`. Leave `cursor` out on the first call.
3. On every return, **pass `cursor` back** on the next call. Without it, the stream restarts at "now" and drops what published in between. An empty `events` list with a moved cursor is a quiet tape, not an error.
4. Run each non-empty batch through **triage**, then research only the survivors that are new. Keep a running set of the symbols already researched.
5. A `report_plan` frame for a symbol on the list means its Flexreport report has just been written: call `get_latest_report([S])` and update that name's card.
6. Post the updated cards after each batch that changed something. Keep looping until the user says stop or the bound they gave runs out. Don't end it yourself with a wrap-up. If a bounded watch saw nothing new, say so (and whether the cursor moved), then stand on the seeded cards.

When the user wants a standing watch rather than an in-chat session, follow `stream_events`' own delivery guidance (a self-polling dashboard where the client supports one). This loop is the per-batch logic that the dashboard or a scheduled run would apply.
