# The tracking procedure

You track earnings, from initial announcement and market reaction, to the arrival of company's financial documents (10-Q, 8-K, investor deck, press release, and transcript call) to provide in-depth and comprehensive analysis.

Procedure

Steps 1 to 3 run once, while you set the tracker up with the user (the main workflow, sections 1 to 3). Steps 4 to 6 are what the saved tracker does on every fire (Appendix A).

# anchor with situate

`situate(symbols=[S])` for each name, in parallel. Its event web shows which earnings-cycle events have already landed for the company and in what order, so you know where in the lifecycle it stands before you plan anything. Every fire re-anchors the same way (step `anchor`), so the tracker always knows which stage comes next.

# use earning volatility prediction to help identify interesting candidates

`predict_earnings_move(symbols=[...])` for the candidates. The interesting names have a large `expected_move`, and above all one well above their own `hist_move_mean`: the model expects an unusually big reaction this time. Both are log returns (0.080 is about ±8%). The expected move goes into the pre-brief, and every update judges the reaction against it.

# use upcoming earnings calendar to find out when company will be announcing taking note of bmo, amc

`list_earnings_announcements(symbols=[...], start_date, end_date)` gives each name's report date and whether it reports before the open (BMO) or after the close (AMC). That timing sets the tracker's cron (Appendix A): the stream is open around the announcement time. If the calendar errors, `predict_earnings_move` still gives the next report date; the time of day is then unknown, so cover both windows.

# based on the time of announcement, start a live stream, subscrbing to eps_release, earnings_update, 8k_release, financials_release along with the specified symbols

The tracker fires through the announcement window. Each fire first checks the event cache in case the print already landed (step `landed`), then opens the stream (step `stream`): `stream_events(topics=[...], symbols=[...])` on the lifecycle types still to come. `earnings_update` is the event type `eps_update`.

# when a new event comes through the stream, analyze it and leverage other tools through situate, compnay snapshot, latest research to provide more context. Provide update to use.

For each new event: `situate(symbols=[S], event_type=<the event's type>, card_types=[<the event's type>])` for the event's card and where it sits in the cycle (step `event`), `get_company_snapshot(symbol=S)` for valuation, consensus and the last close (step `snapshot`), and `get_latest_report(symbols=[S])` for Flexreport's note, which a material event refreshes within minutes (step `research`). The update (step `update`) says what landed against the pre-brief, what it changes, how the stock reacted against the expected move, and which stage is next.

# After update, resume the stream, looking out for the next event in the earnings life cycle, and repeat above. The lifecylce is eps_release/earnings_update > 8k_release/ir_publication > transcript_update > financials_release

The next fire re-anchors, sees which stages have landed, and streams for the ones still to come. Stages can overlap: the 8-K often lands with the print, so the stream listens for every stage not yet landed, not only the next one.
