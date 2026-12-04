# The scheduled tracker

The tracker is an 8-step saved workflow. Each time it fires, Flexreport runs the steps on its own servers and emails the last step's output. There are three kinds of step:
- **`fetch`** calls an allowlisted API route with fixed params (the first step must be a fetch).
- **`tool`** pins a Flexreport tool. At fire time a model fills in its arguments from the earlier steps' results, following `params_instruction`, and makes up to `max_calls` calls.
- **`transform`** applies an `instruction` (at most 2,000 characters) to all earlier results.

Copy the template exactly. Replace `SYMS` with the symbols (e.g. `"ADBE","AVGO"` in the JSON list, `ADBE, AVGO` in prose), and the `PREBRIEF` block with your pre-brief lines, one per name. Keep step 8's instruction under 2,000 characters: drop words from the watch items before you drop names.

```json
[
  {"kind": "fetch", "label": "print", "endpoint": "get-realtime-events",
   "params": {"event_type": "eps_release", "tickers": [SYMS]}},

  {"kind": "tool", "label": "lifecycle", "tool": "list_realtime_events", "max_calls": 5,
   "params_instruction": "Make exactly 5 calls, one per event_type, in this order: eps_update, 8k_release, ir_publication, transcript_update, financials_release. Every call passes tickers=[SYMS]. Make all 5 even if earlier results are empty."},

  {"kind": "tool", "label": "reaction", "tool": "list_realtime_events", "max_calls": 4,
   "params_instruction": "Make exactly 4 calls, one per event_type: realtime_ratings_update, financial_estimate_update, biggest_gainer, biggest_loser. Every call passes tickers=[SYMS]."},

  {"kind": "transform", "label": "stages",
   "instruction": "For each of SYMS, list the earnings-lifecycle event types present in the print, lifecycle and reaction results (eps_release, eps_update, 8k_release, ir_publication, transcript_update, financials_release, realtime_ratings_update, financial_estimate_update, biggest_gainer, biggest_loser), each with its timestamp if it has one, and the 3 to 6 most decision-relevant facts it carries: reported numbers vs estimates, guidance, flags, transcript thesis deltas, rating or estimate changes, the move. Copy numbers exactly. Rows: {symbol, stages, facts}. Extract only, no opinions."},

  {"kind": "tool", "label": "research", "tool": "get_latest_report", "max_calls": 1,
   "params_instruction": "One call with symbols=[SYMS]."},

  {"kind": "tool", "label": "tape", "tool": "get_aftermarket_data", "max_calls": 1,
   "params_instruction": "One call with symbols=[SYMS], start_datetime = the previous calendar day at 16:00, end_datetime = today at 20:00 (format as the tool's schema asks)."},

  {"kind": "tool", "label": "snapshot", "tool": "get_company_snapshot", "max_calls": 5,
   "params_instruction": "One call per symbol in [SYMS], with symbol=<that ticker>."},

  {"kind": "transform", "label": "update",
   "instruction": "Write an earnings-tracker update on SYMS for an investor. Pre-brief, written before the print:\nPREBRIEF\nCycle: print (eps_release/eps_update) > 8-K and deck (8k_release, ir_publication) > call (transcript_update) > 10-Q (financials_release). The results hold only events new since the last update, a stages digest, Flexreport research, after-hours bars (tape) and snapshots. Per symbol with new events, most material first: a headline (stage reached, your read), then 4-6 short bullets: what landed vs the pre-brief (beat/miss in % vs consensus; adjusted and GAAP EPS are not comparable; guide raised/held/cut; the watch items); what it changes (8-K flags, deck guidance, call thesis deltas, 10-Q quality); the reaction vs the expected move, measured from the snapshot close and the tape bars (news quotes only if those are empty), plus ratings and estimate changes; Flexreport report date; next stage. Nothing new for a symbol: one line, next expected <stage>. No news at all: one sentence. Only numbers from the results; money in $M or $B (8-K tables are in thousands); no URLs; name empty sources."}
]
```

**Cron:** `30 7,19 <days> <months> *`. The fires are 12 hours apart because the event cache keeps 12 hours: each event reaches exactly one update. **Delivery:** `email`. **Name:** `earnings-<symbols>-<yyyymm>`.

What each step is for:
- **print, lifecycle, reaction:** every earnings-cycle event for the names in the last 12 hours, one event type per call.
- **stages:** a compact digest per symbol for the final step. The tool steps after it take the symbols directly, not from this digest: a tool step's argument model sees only a ~30K-character digest of the earlier results, and a large stages output can be cut from it.
- **research:** Flexreport's own note on each active name. A material event triggers a fresh report within minutes, so the 19:30 fire usually sees the post-print note.
- **tape:** the after-hours reaction for after-close reporters. The next session's move shows up in `reaction` (gainers and losers) and in the snapshot.
- **snapshot:** valuation, estimates and the last close, as context for the read.
- **update:** the email, judged against the pre-brief.

If `schedule_task` returns a 422, the message names the step. Common causes are a tool not on the allowlist, a duplicate `label`, an instruction over 2,000 characters, or a first step that isn't a fetch.
