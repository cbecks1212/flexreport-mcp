---
name: earnings-tracker
title: Earnings tracker: follow companies through their earnings cycle
appendices: schedule.md, worker.md
description: Track one or more companies through an earnings cycle: the print, the 8-K and deck, the call, the 10-Q. Flexreport runs the tracking for the user as a saved schedule (emailed updates, no session needed), or the agent watches it live. For "track X's earnings", "keep me posted on X's report", "set up earnings alerts for ...", "which of next week's reporters should I track?".
---

# Earnings tracker

An earnings cycle arrives as a sequence of events on the Flexreport wire:

| Stage | Event types | Typically lands |
|---|---|---|
| The print | `eps_release`, `eps_update` | release time (before the open, or after the close) |
| Filing and deck | `8k_release`, `ir_publication` | minutes to hours after the print |
| The call | `transcript_update` | hours after the call |
| The 10-Q | `financials_release` | same day to a few weeks later |
| Reaction | `realtime_ratings_update`, `financial_estimate_update`, `biggest_gainer`, `biggest_loser` | the sessions after the print |

The tracker follows each name through those stages and judges every update against a **pre-brief** you write before the print (consensus, the expected move, the last guide, and what the print must show).

**Two modes. Scheduled is the default.**
- **Scheduled (Flexreport runs it).** You save the tracker with `schedule_task` (Appendix A). Flexreport fires it twice a day through the reporting window and emails each update. Nobody has to keep a session open. Use it whenever the user asks to track, follow, set up alerts or be kept posted.
- **Live (you run it).** The print lands while the user is here and they want to watch it: stream it (see **Live mode**). When the print is today, save the schedule *and* offer live mode.

## Ground rules

- **Flexreport only.** No web or SEC fetches to fill gaps. If data is missing, say so and continue.
- **When the user asks to track, save the schedule: that is the request,** so don't ask permission first. If they only asked who is reporting or what's worth tracking, recommend names and offer to save a tracker.
- **Clean numbers.** `expected_move` and `hist_move_mean` are log returns: 0.080 is about ±8%. Round, and drop float noise.
- **The calendar can fail.** If `list_earnings_announcements` errors, `predict_earnings_move` still gives each name's next report date. The time of day is then unknown, and the schedule's two daily fires cover both a before-open and an after-close release.

## 1. Pick the names

- **Named by the user:** use them. Get each date and time of day from `list_earnings_announcements(symbols=[...], start_date, end_date)` (before the open or after the close), and the expected move from `predict_earnings_move(symbols=[...])`.
- **"Which should I track?"** List the window's reporters with `list_earnings_announcements` (filter by `sector` / `market_cap` if the user gave one), then score them with `predict_earnings_move`. The interesting names have a large `expected_move`, and above all one well above their own `hist_move_mean`: the model expects an unusually big reaction this time. `situate` the top few to see what is at stake. Recommend 3 to 5, with a line each on why.
- **At most 5 names per tracker:** each scheduled step fans out to at most 5 calls. For more names, save two trackers (a user can hold 10 schedules).
- **Already reported?** If the print is in the past and its events are still arriving, the tracker covers the rest of the cycle (call, 10-Q, estimate revisions). Say so.

## 2. Write the pre-brief

For each name, **in parallel**:
- `situate(symbols=[S])`: what happened recently, and what is next.
- `get_analyst_estimates(symbol=S, limit=2)`: consensus EPS and revenue for the quarter being reported.
- `get_transcript_guidance(symbol=S, limit=2)`: whether management raised, held or cut the guide last time.
- `predict_earnings_move`: already in hand from step 1.

Boil each name down to one line of **at most 160 characters**, for example:

`ADBE Dec 9 after close: cons EPS $5.40, rev $6.32B; exp move ±8.0% (hist ±7.5%); last guide RAISED; watch: AI ARR, FY27 guide`

These lines go into the saved tracker (Appendix A, step 8), so every scheduled update judges the news against them. Show them to the user too.

## 3. Save the tracker

Follow **Appendix A**. In short:
1. Fill the template: the symbols, plus the pre-brief lines in the last step.
2. **Name:** `earnings-<symbols>-<yyyymm>`, e.g. `earnings-adbe-avgo-202612` (lowercase, no spaces).
3. **Cron:** `30 7,19 <first>-<last> <month> *`. That is 07:30 and 19:30 New York time, from the first report day through three days after the last one (to catch the call and, often, the 10-Q). A window that crosses a month end lists both months' days, e.g. `30 7,19 29,30,31,1,2 12,1 *`.
4. **Delivery:** `email`.
5. **Check for an existing tracker first** (`list_scheduled_tasks`). `list_scheduled_tasks` shows names and crons but not steps, so only an `earnings-...` tracker this workflow saved for the same names and days counts as coverage. If one exists, tell the user, and re-save it under the same name if anything should change (an added symbol, a longer window). Any other schedule that only *looks* related can't be checked, so save a dedicated tracker anyway. Never answer a tracking request with no tracker running.
6. Call `schedule_task`. On a 422, read the message (it names the bad step or endpoint), fix it and save again under the same name.
7. Confirm the schedule with `list_scheduled_tasks`.

Why exactly 12 hours apart: the event cache keeps 12 hours, so two fires 12 hours apart see every event exactly once, with no repeats and no gaps. **Don't add fires,** because extra runs would email the same events again.

## 4. Tell the user

Lead with the result, not your process (no "I fetched the workflow..."). Keep it short:
- **What is tracked:** each name, its report date and time, and the pre-brief line.
- **When updates arrive:** 07:30 and 19:30 ET on the window's days, by email.
- **What each update holds:** what landed, how it compares with the pre-brief, the reaction, and which stage is next. When nothing is new it is one line.
- **How to stop it:** `delete_scheduled_task("<task_name>")`. The cron has no year, so the schedule would fire on the same dates next year. Offer to delete it once the 10-Q has landed.
- If a print is today and within reach, offer live mode.

## Live mode

1. If the print is more than about an hour away, say when to come back. Don't stream for hours waiting for it.
2. `stream_events(topics=["eps_release","eps_update","8k_release","ir_publication","transcript_update","financials_release","realtime_ratings_update","financial_estimate_update"], symbols=[...])`. Pass the returned `cursor` back on every call.
3. **For each event:** analyze it with **Appendix B** and post the update: what landed, how it compares with the pre-brief, and the next stage. With several events at once and a subagent tool available, hand each event to a subagent with the Appendix B brief. Otherwise follow Appendix B yourself.
4. Resume streaming. Keep looping until the user stops you or the same-day stages are done (the transcript is usually the last). The saved schedule covers the 10-Q.
