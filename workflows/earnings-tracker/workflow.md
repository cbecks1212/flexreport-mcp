---
name: earnings-tracker
title: Earnings tracker: follow companies through their earnings cycle
appendices: schedule.md, worker.md
description: Track one or more companies through an earnings cycle: the print, the 8-K and deck, the call, the 10-Q. Flexreport runs the tracker as a saved schedule that watches the live stream around each announcement and emails every update as it lands. For "track X's earnings", "keep me posted on X's report", "set up earnings alerts for ...", "which of next week's reporters should I track?".
---

# Earnings tracker

An earnings cycle arrives as a sequence of events on the Flexreport wire:

| Stage | Event types | Typically lands |
|---|---|---|
| The print | `eps_release`, `eps_update` | announcement time (before the open, or after the close) |
| Filing and deck | `8k_release`, `ir_publication` | with the print to a few hours after |
| The call | `transcript_update` | hours after the call |
| The 10-Q | `financials_release` | same day to a few weeks later |

The tracker follows each name through those stages and judges every update against a **pre-brief** you write before the print (consensus, the expected move, the last guide, and what the print must show). The procedure is **Appendix B**: steps 1 to 3 below set the tracker up; Appendix A is the saved tracker that runs steps 4 to 6 on every fire.

**One mode: Scheduled**
- **Scheduled (Flexreport runs it).** You save the tracker with `schedule_task` (Appendix A). Flexreport fires it on the saved cron schedule and acts as an earnings tracker on behalf of the user: think constantly checking for an update through the reporting window, and emailing each update. Each fire checks the event cache first, in case the event already landed. If it didn't, it opens a stream and watches for it.

## Ground rules

- **Flexreport only.** No web or SEC fetches to fill gaps. If data is missing, say so and continue.
- **When the user asks to track, save the schedule: that is the request,** so don't ask permission first. If they only asked who is reporting or what's worth tracking, recommend names and offer to save a tracker.
- **Clean numbers.** `expected_move` and `hist_move_mean` are log returns: 0.080 is about ±8%. Round, and drop float noise.

## 1. Anchor with situate

`situate(symbols=[S])` for each named company, in parallel: what has happened recently, and which earnings-cycle events have already landed. For "which should I track?", run this step on the top few candidates from step 2.

## 2. Volatility prediction for the candidates

- **Named by the user:** `predict_earnings_move(symbols=[...])` for each name's expected move and next report date.
- **"Which should I track?"** List the window's reporters with `list_earnings_announcements` (filter by `sector` / `market_cap` if the user gave one), then score them with `predict_earnings_move`. The interesting names have a large `expected_move`, and above all one well above their own `hist_move_mean`. Anchor the top few (step 1) and recommend 3 to 5, with a line each on why.
- **At most 5 names per tracker:** the per-symbol steps fan out to at most 5 calls.

## 3. Calendar timing: BMO or AMC

`list_earnings_announcements(symbols=[...], start_date, end_date)` gives each name's report date and whether it reports before the open (BMO) or after the close (AMC). That sets the cron (Appendix A):

| Timing | Cron | Covers |
|---|---|---|
| BMO | `*/5 6-13 <days> <month> *` | the print (06:00 to 08:30), the 8-K and deck, the call and its transcript by early afternoon |
| AMC | `*/5 16-22 <days> <month> *` | the print (16:00 to 16:30), the 8-K and deck, the call and its transcript in the evening |
| Unknown (calendar failed) | `*/5 6-13,16-22 <days> <month> *` | both windows |

- **Days:** the report day through 3 days after it, to catch the transcript and often the 10-Q. A window that crosses a month end lists both months' days, e.g. `*/5 16-22 29,30,31,1 12,1 *`. New York time.
- **Every 5 minutes** because one fire's stream listens for about 5 minutes, so consecutive fires keep the stream open across the window.
- **Names with different timing** (one BMO, one AMC, or different days) get separate trackers. A user can hold 10 schedules.
- **Already reported?** If the print is in the past and its events are still arriving, the tracker covers the rest of the cycle (8-K, call, 10-Q). Start the window today, and say so.

## 4. Write the pre-brief

For each name, **in parallel**:
- `get_analyst_estimates(symbol=S, limit=2)`: consensus EPS and revenue for the quarter being reported.
- `get_transcript_guidance(symbol=S, limit=2)`: whether management raised, held or cut the guide last time.
- The expected move from step 2, and what step 1 showed is at stake.

Boil each name down to one line of **at most 160 characters**, for example:

`ADBE Dec 9 AMC: cons EPS $5.40, rev $6.32B; exp move ±8.0% (hist ±7.5%); last guide RAISED; watch: AI ARR, FY27 guide`

These lines go into the saved tracker (Appendix A, step `update`), so every update judges the news against them. Show them to the user too.

## 5. Save the tracker

Follow **Appendix A**. In short:
1. Fill the template: the symbols, the lifecycle topics, and the pre-brief lines in the last step.
2. **Name:** `earnings-<symbols>-<yyyymm>`, e.g. `earnings-adbe-avgo-202612` (lowercase, no spaces).
3. **Cron:** from step 3.
4. **Delivery:** `email`.
5. **Check for an existing tracker first** (`list_scheduled_tasks`). If an `earnings-...` tracker for the same names and days exists, tell the user, and re-save it under the same name if anything should change (an added symbol, a longer window). Never answer a tracking request with no tracker running.
6. Call `schedule_task`. On a 422, read the message (it names the bad step or endpoint), fix it and save again under the same name.
7. Confirm the schedule with `list_scheduled_tasks`.

## 6. Tell the user

Lead with the result, not your process (no "I fetched the workflow..."). Keep it short:
- **What is tracked:** each name, its report date and time, and the pre-brief line.
- **When updates arrive:** Updates can arrive throughout the day. The goal is to tell the user as soon as possible.
- **What each update holds:** what landed, how it compares with the pre-brief, the reaction, and which stage is next. When nothing is new, no email is sent.
- **How to stop it:** `delete_scheduled_task("<task_name>")`. The cron has no year, so the schedule would fire on the same dates next year. Offer to delete it once the 10-Q has landed.
