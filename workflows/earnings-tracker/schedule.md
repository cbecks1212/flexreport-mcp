# The scheduled tracker

The tracker is a 7-step saved workflow. Each time it fires, Flexreport runs the steps on its own servers and emails the last step's output. There are three kinds of step:
- **`fetch`** calls an allowlisted API route with fixed params (the first step must be a fetch).
- **`tool`** pins a Flexreport tool. At fire time a model fills in its arguments from the earlier steps' results, following `params_instruction`, and makes up to `max_calls` calls. It plans all its calls before the first one runs, and calls with identical arguments run once.
- **`transform`** applies an `instruction` (at most 2,000 characters) to all earlier results.

Copy the template exactly. Replace `SYMS` with the symbols: `"ADBE","AVGO"` in the `tickers` list (the only JSON list), and `ADBE, AVGO` everywhere else, including inside the instructions (`symbols=[ADBE, AVGO]`), and the `PREBRIEF` block with your pre-brief lines, one per name. Keep the last step's instruction under 2,000 characters: drop words from the watch items before you drop names.

```json
[
  {"kind": "fetch", "label": "landed", "endpoint": "get-realtime-events",
   "params": {"event_type": "eps_release", "tickers": [SYMS]}},

  {"kind": "tool", "label": "anchor", "tool": "situate", "max_calls": 1,
   "params_instruction": "One call with symbols=[SYMS], card_types=[\"eps_release\",\"eps_update\",\"8k_release\",\"ir_publication\",\"transcript_update\",\"financials_release\"]."},

  {"kind": "tool", "label": "stream", "tool": "stream_events", "max_calls": 5,
   "params_instruction": "Listen for the next earnings-lifecycle events for SYMS. Lifecycle: eps_release/eps_update > 8k_release/ir_publication > transcript_update > financials_release. topics = every lifecycle type that has NOT yet landed this cycle for any of SYMS, judged from the landed and anchor results (an event in landed, or a node in the anchor's event web from the last 14 days, counts as landed). If nothing has landed yet, use all six types. Make exactly 5 calls, all with the same topics, symbols=[SYMS], max_events=20, no cursor, and max_wait_seconds 55, 54, 53, 52 and 51 in that order (the waits differ so every call runs)."},

  {"kind": "tool", "label": "event", "tool": "situate", "max_calls": 5,
   "params_instruction": "For each symbol with a new lifecycle event (in the stream results, or in landed or the anchor's event web published in the 60 seconds before fired_at), one call with symbols=[that symbol], event_type=<that event's event_type>, card_types=[<that event_type>]. A symbol with several new events: use its latest stage. No new events: make no calls."},

  {"kind": "tool", "label": "snapshot", "tool": "get_company_snapshot", "max_calls": 5,
   "params_instruction": "One call per symbol in [SYMS], with symbol=<that ticker>."},

  {"kind": "tool", "label": "research", "tool": "get_latest_report", "max_calls": 1,
   "params_instruction": "One call with symbols=[SYMS]."},

  {"kind": "transform", "label": "update",
   "instruction": "Write an earnings-tracker update on SYMS for an investor. Pre-brief, written before the print:\nPREBRIEF\nLifecycle: print (eps_release/eps_update) > 8-K and deck (8k_release, ir_publication) > call (transcript_update) > 10-Q (financials_release). New events are those in the stream results, plus any lifecycle event in landed or the anchor's event web published in the 60 seconds before fired_at and not already in the stream results. The anchor and event results are situate's event web and cards; snapshot and research are context. Per symbol with a new event, most material first: a headline (stage reached, your read), then 4-6 short bullets: what landed vs the pre-brief (beat/miss in % vs consensus; adjusted and GAAP EPS are not comparable; guide raised/held/cut; the watch items); what it changes (8-K flags, deck guidance, call thesis deltas, 10-Q quality); the reaction vs the expected move, from the snapshot's last close and any move in the events; Flexreport's note (call, date; say if not refreshed since the event); next stage to watch. No new event for a symbol: one line, still watching for <next stage>. No new events at all: nothing to report. Only numbers from the results; money in $M or $B (8-K tables are in thousands); no URLs; name empty sources."}
]
```

**Cron:** from the workflow's step 3, `*/5 <hours> <days> <months> *` with the hours set by BMO or AMC timing. **Delivery:** `email`. **Name:** `earnings-<symbols>-<yyyymm>`.

What each step does (Appendix B, steps 4 to 6):
- **landed:** checks the event cache first, in case the print already landed before this fire.
- **anchor:** situate's event web for the names: which lifecycle stages have landed so far, so the stream listens for what is still to come.
- **stream:** the live stream on the lifecycle types not yet landed. Five reads of up to 55 seconds each, about 5 minutes per fire; the 5-minute cron keeps it open across the window. Stages can overlap (the 8-K often lands with the print), so it listens for every stage still to come, not only the next one.
- **event:** situate's card for each new event: what it says and where it sits in the cycle.
- **snapshot:** valuation, consensus and the last close, for the reaction against the expected move.
- **research:** Flexreport's own note. A material event triggers a fresh report within minutes.
- **update:** the email, judged against the pre-brief, naming the next stage.

The tool steps after `stream` take the symbols directly (`[SYMS]`) where they can: a tool step's argument model sees only a ~30K-character digest of the earlier results, and a large result can be cut from it.

If `schedule_task` returns a 422, the message names the step. Common causes are a tool not on the allowlist, a duplicate `label`, an instruction over 2,000 characters, or a first step that isn't a fetch.
