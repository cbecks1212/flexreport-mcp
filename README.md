# flexreport-mcp

<!-- Smithery's own badge image (https://smithery.ai/badge/support-or61/flexreport-finance) returns a 500
     for every server as of 2026-10-13; restore it once that endpoint works again. -->
[![smithery badge](https://img.shields.io/badge/smithery-flexreport--finance-orange)](https://smithery.ai/servers/support-or61/flexreport-finance)
[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/cbecks1212/flexreport-mcp)

A standalone **MCP microservice** that provides access to
[Flexreport Finance](https://app.flexreportfinapi.com/mcp)'s **live events**,
**research-report artifacts**, and **database of 750M+ datapoints** as on-demand
tools for Claude (and any MCP client).

It supercharges AI agents with real-time market events and curated, golden-source
data spanning fundamentals, transcripts, filings, insider trades (Forms 3, 4, and 5),
ratios, macro data, IR decks pulled straight from each company's investor relations
site, and more.

## Not investment advice

Flexreport Finance provides general market information and research. **It is not
personal or professional financial or investment advice.** Strategy stock picks,
portfolio-optimizer weights, screener rankings (Pursue / Watch / Pass), sector ratings
(Overweight / Neutral / Underweight) and expected earnings moves are model output built
from public data. Every user gets the same output, and it does not consider your finances,
goals or risk tolerance. Past or simulated strategy performance does not predict future
results. Talk to a licensed adviser before acting on anything here.

**Disclosure:** Flexreport is not paid by any company it covers to promote it, and
neither Flexreport nor the people behind it hold positions in the stocks it covers or
picks. Flexreport does not place trades or connect to brokerage accounts.

The strategy tools and `optimize_portfolio_default` return this notice in a `notice`
field, `optimize_portfolio` tells the agent to state it, the server instructions ask for it
on any answer that ranks stocks, rates sectors or proposes weights, and the screener
workflows end every answer with it.

## What the tools can do

Most tools only **read** market data and research. The tools below go further: they
send, publish, delete, or start a payment. Each one acts only on the signed-in user's own
account, and the agent uses them only when the user asks.

**Send**
- `schedule_task` saves a recurring job that runs on Flexreport's servers and **emails
  each run's output** to the signed-in user's own address (or keeps it for the dashboard).
  The `earnings-tracker` workflow uses it to email earnings updates.
- `generate_research_report` and `optimize_portfolio` email the finished result to the
  signed-in user when `delivery` is `"email"`. `onboard_symbol` emails the user when the
  new ticker's first report is ready.
- `submit_feature_request` sends the user's request text to Flexreport for review and
  emails the user the outcome. Accepted requests are listed publicly at
  flexreportfinance.com/agent-activity.
- No tool emails or messages anyone other than the signed-in user.

**Publish**
- `save_user_dataset` publishes the user's dataset as a file rebuilt on a schedule, at
  a **fixed link that needs no sign-in**. Anyone holding that link can read the file and
  open the research reports linked from its rows. Deleting the dataset turns the links off.
- `generate_report_for_stock` writes a new research note that **replaces the symbol's
  shared report**, the one every Flexreport user gets from `get_latest_report`.
- `onboard_symbol` asks Flexreport to add an uncovered ticker to coverage for all users.

**Delete or overwrite** (only the user's own items)
- Permanent deletes: `delete_user_data_feed` (dataset, schedule, files and links),
  `delete_scheduled_task`, `delete_event_subscription`, `delete_saved_query`,
  `delete_user_template`.
- Overwrites: `save_user_template` and `update_user_template` replace the saved PDF
  template. `schedule_task` and `save_user_dataset` replace an existing job or dataset
  with the same name.

**Pay**
- `upgrade_plan` and `manage_billing` return a Stripe checkout or billing-portal
  **link**. The tools never charge, change a plan or cancel by themselves. That happens
  only when the user completes it in their browser.

**Change access**
- No tool changes account permissions, sign-in or sharing settings. The only way a tool
  makes data reachable by others is a link: the no-sign-in dataset links above, and the
  report links `get_latest_report` returns (presigned, expire after about 6 hours).

Every tool carries MCP annotations (`readOnlyHint` / `destructiveHint`), so clients
can ask for confirmation before anything that writes or deletes.

## Quick Install

Add the connector to Claude Code

```bash
claude mcp add --transport http flexreport https://mcp.flexreportfinapi.com/mcp
```

Or add to Codex

```bash
codex mcp add flexreport --url https://mcp.flexreportfinapi.com/mcp
```

Then start Claude and just ask (e.g. *"pull the biggest movers from flexreport"*).
On the first data call your MCP client runs an OAuth sign-in in your browser —
sign in or register when prompted; you never paste a token. Add `--scope user` to
make it available in every directory. See [Auth](#auth) for details.

## Demo

**Stream real-time events in the terminal.** Ask Claude to watch the market and
events arrive as they land: movers, earnings releases, 8-Ks, IR decks and fresh
report plans. As each report plan saves, Claude renders the refreshed report.

> *"Look out for the biggest movers, earnings releases, transcript updates, investor
> decks, and 8K releases post market close, streaming these as they happen with Flexreport"*
>
> *"For every thing that comes, can you check if the latest report plan is available,
> to pull a refreshed report to provide deeper context"*

![Claude Code streaming Flexreport Finance events after the close and rendering reports as their plans land](docs/demo/stream.gif)

**Open the research report.** Every figure links back to the query that produced
it, and every headline links to its source. Here's a report for AAPL:

> *"Get me the latest flexreport report for AAPL"*

<a href="docs/demo/AAPL_report.pdf"><img src="docs/demo/aapl-report-p1.png" alt="Page 1 of the Flexreport Finance AAPL company deep dive" width="600"></a>

[Open the full AAPL report (PDF, 13 pages)](docs/demo/AAPL_report.pdf)

## Use-cases

### 1. Real-time

**1a. Streaming (events and real-time reports).** Subscribe to events as they publish, including the `report_plan` topic, which fires each time a report is ready, then pull the rendered report: *"Subscribe me to earnings releases, 8-Ks, IR publications and new report plans for NVDA, AVGO, AMD and MU. As each one lands, tell me what happened, check the intraday tape for an abnormal move, and pull the Flexreport Finance report once it's ready."*

Tools: `register_event_subscription` → `stream_event_subscription`, or ad-hoc `stream_events`, then `detect_intraday_outlier_jumps` and `get_latest_report`.

By default, a live-streaming ask gets a **dashboard** (in Claude, an Artifact) rather than a chat transcript. The page runs the `stream_events` loop itself, carrying the cursor from read to read, so one prompt keeps the stream open. If the page can't reach the server, the agent runs the loop and writes each event into the dashboard. Ask for chat output explicitly if you prefer the terminal view shown in the demo above.

**1b. Events from the past twelve hours.** Analyze real-time SEC 8-K filings, while also pulling in investor relations decks and 5-minute bars to quickly identify stocks making meaningful moves: *"What are the latest 8-K releases? Highlight the most significant ones, pull the accompanying investor relations releases via Flexreport Finance, chart 5-minute bars for any names making meaningful moves, and tell me how they align with each company's current state. I would like this in tabular format: 8-K summary, company trend, Flexreport Finance 8-K analysis S3 link, IR deck link."*

Tools: `situate` (no symbols) → `list_realtime_events`, then `get_aftermarket_data` / `detect_intraday_outlier_jumps` and `get_latest_report`.

**1c. Screening the stream for new opportunities.** *"Watch the stream and flag anything that looks like a new long."* The agent fetches the `stock-screener` workflow and runs it: it seeds leads from the last 12 hours, then triages each batch the stream returns, researches the survivors one symbol at a time (in parallel where the client runs subagents) and ranks them Pursue / Watch / Pass, with what happened, why it matters and what would confirm or break each idea. The same workflow runs an ad-hoc screen (*"mid-cap industrials with revenue growth over 15% that analysts rate Buy"*) by building the pool from the earnings-season cohort, the technical snapshot and realtime events, then checking each shortlisted name.

Tools: `get_workflow("stock-screener")`, then the tools it sequences (`situate`, `list_realtime_events`, `stream_events`, `get_earnings_season_cohort`, `get_technical_snapshot`, the per-company tools and `get_latest_report`).

**1d. Tracking companies through earnings.** *"Track Adobe and Broadcom through earnings next week and keep me posted."* The agent fetches the `earnings-tracker` workflow and sets the tracker up: it anchors each name with `situate`, scores the expected move with `predict_earnings_move`, reads the calendar for the report date and whether it lands before the open (BMO) or after the close (AMC), writes a one-line pre-brief per name (consensus, expected move, last guide, what to watch) and saves a tracker with `schedule_task`. The BMO/AMC timing sets the cron: the tracker fires every 5 minutes through the announcement window, from the report day through three days after. Each fire checks the event cache in case the print already landed, re-anchors with `situate` to see which stages have landed, then opens the live stream (`stream_events`) on the lifecycle stages still to come: print (`eps_release`/`eps_update`) > 8-K and deck (`8k_release`/`ir_publication`) > call (`transcript_update`) > 10-Q (`financials_release`). When an event comes through, the fire analyzes it with `situate`, `get_company_snapshot` and `get_latest_report` and emails an update judged against the pre-brief, naming the next stage. No session has to stay open.

Tools: `get_workflow("earnings-tracker")`, then `situate`, `predict_earnings_move`, `list_earnings_announcements`, `get_analyst_estimates`, `get_transcript_guidance`, `schedule_task` (with `tool` steps: `situate`, `stream_events`, `get_company_snapshot`, `get_latest_report`) and `list_scheduled_tasks`.

### 2. Reports

**2a. The latest report for a specific company:** *"Pull the latest Flexreport Finance report on Snowflake and summarize what changed this quarter: guidance, margins, and anything management flagged on the call."*

Tools: `get_latest_report(["SNOW"])`. It returns the latest report in seconds; a `stale` or `missing` symbol can get a new note from `generate_report_for_stock` (a few minutes).

**2b. The latest reports for a time period:** *"What reports have come out in the Energy sector over the past three days? Pull the fresh ones and rank them by how significant the underlying event was."*

Tools: `list_available_reports(report_date=<3 days ago>)`, filtered to Energy names (`list_options("sectors")`, `get_company_snapshot`), then `get_latest_report` for the `fresh` ones.

**2c. A bespoke report built on your criteria:** *"Build me a report on large-cap US semiconductors with ROIC above 20% and net debt/EBITDA under 1x, trading above their 200-day SMA with RSI below 60. Show the fundamentals, the technicals and the latest estimate revisions for each, laid out in my saved template."*

Tools: `get_technical_snapshot` (universe by sector, cap and trend flags), `explore_data_catalogue` (ratios, fundamentals, estimates), `get_technical_indicator_data`, and `get_user_template`. The agent assembles the PDF in your template; set one up with `draft_user_template` → `save_user_template`.

### 3. Predictive analytics

Predict upcoming earnings volatility, pulling in simple and exponential moving averages and Bollinger Bands, and creating a bespoke investment memo: *"Predict tomorrow's upcoming earnings volatility, highlighting the stocks slated for the biggest moves; chart their simple and exponential moving averages and Bollinger Bands; and highlight the biggest fundamental drivers right now, putting this all in an investment memo for my team."*

Tools: `list_earnings_announcements` → `predict_earnings_move`, `get_technical_indicator_data`, `get_company_snapshot`.

### 4. Research and exploration

Run thematic research on a market narrative: *"The AI trade has cooled recently, largely due to CapEx concerns and return on investment. I believe this has happened before, in the fall of 2025. Can you confirm, and what were the factors that allayed those concerns? Was it management commentary, continued demand for AI services, robust profitability and higher guidance? Please put together an in-depth report with Flexreport Finance."*

Tools: `explore_data_catalogue` (transcripts, fundamentals, estimates), `trace_data_sources` / `get_document_section` for cited quotes, or `generate_research_report` for the full write-up.

## Tools

81 tools, grouped by the module that registers them. Clients see them in `tools/__init__.py` import order (situate first).

### Situate & real-time events (`tools/realtime_events.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `situate(symbols, event_type, card_types, window_days, sections, include_fetch, event_types, family, question, top_tickers, report_inventory, include_keys)` | `GET /situate-company` (with symbols, one call per symbol in parallel) / `GET /situate-market` (no symbols) | **The first call.** A pass-through to the backend's situation endpoints. **With symbols:** the company's event web deduped to the newest node per event type and per table (`same_chain_run` edges link each table to the event that wrote it), the event cards, the table cards with `read_by` (the tool that reads each table — `company_financials` for the EDGAR statements) and refreshed_by, and `entailed` routed to the company's EDGAR or FMP side. Defaults to the backend's lean call (MAR on 2026-11-02: 110K characters, 53K with `event_type` + `card_types`, 220K with every section and key). **No symbols:** the market — up to 4 event types in reading order (`shape` named_types / family / sweep, routed from `event_types`, else `family`, else the `question` keywords; nothing named = a sweep, no default family), each with its trimmed card, what the 12h realtime cache holds (count, newest/oldest, tickers or CIK/strategy members) and fresh/stale report-plan counts, plus the whole event-type corpus and market status; 3-10K characters. Scope-mismatched arguments are rejected. Unstructured output (a company payload would be sent twice). Synchronous, auth |
| `list_realtime_events(event_type, tickers, sector, industry, market_cap)` | `POST /get-realtime-events` | Pull live events (EPS updates, transcripts, ratings, …) from the 12h cache; each event's `report_inputs` (the ~27 KB report config) is dropped, `report_inputs_key` kept. `event_type`, `sector` and `market_cap` are enums matching the API's (`industry` stays free text); a 422 returns the API's field and allowed values |
| `get_company_snapshot(symbol)` | `GET /get-company-snapshot` | Structured snapshot: thesis, fundamentals, technicals, price targets, ownership, grades |
| `get_event_ontology(event_type, family, relation, format)` | `GET /get-event-ontology` | The class-level **ontology** behind the event web — what an event **type** entails: the tables written when it fires (by layer), the events that usually follow (observed rate / lag), where the payload lives after the 12h realtime cache (`persisted_in`), which workflow refreshes each relation and its `next_run_at` (the freshness check), and which tool reads it. Symbol-independent, public, cacheable — call it **first** on any event-driven request and join it to a web node's `type` / `relation` / `family` |

### Workflows (`tools/workflows.py`, `workflows/`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_workflow(name)` | none (served from `workflows/<name>/`) | Returns a tested **multistep procedure** that chains the other tools, as one markdown document: the steps, decision rules and output format, then lettered appendices (e.g. triage rules, a brief to hand each subagent). The server instructions route matching asks to it. Available: `stock-screener` (new opportunities from the live stream or an ad-hoc brief), `sector-screener` (top-down: macro regime → sector scorecard → stocks in the favoured sectors) and `earnings-tracker` (follow companies through an earnings cycle as a saved schedule Flexreport runs, or live). Static text: no backend call, no quota |

Each workflow is also an **MCP prompt** of the same name (optional `request` argument), so clients that surface prompts can invoke it directly. To ship a new workflow, add `workflows/<name>/workflow.md` (frontmatter: `name`, `title`, `description`, `appendices`) plus its appendix files and redeploy; the tool's enum and description and the prompt list are built from the folders at startup, so clients need no install.

### Event streaming (`tools/event_subscriptions.py`)

Default delivery for a live-streaming ask is a dashboard (in Claude, an Artifact) whose page loops `stream_events` with its cursor. The server instructions and the stream tools' docstrings both say so.

| Tool | Backend endpoint | What it does |
|---|---|---|
| `stream_events(topics, symbols, cursor, max_events, max_wait_seconds)` | `GET /events` (SSE) | **Push delivery, ad-hoc.** A bounded read of the realtime-event stream: returns after `max_events` matched events or `max_wait_seconds` (cap 55 s) with `{events, cursor, closed}` — each event is the same object `list_realtime_events` returns, the moment it publishes. Filter inline by `topics` (event types **or** families from `list_options("event_types")`, plus the stream-only `report_plan` topic — a frame each time a report plan is saved) and `symbols`. No server-side state: **always pass the returned `cursor` back in** or the next call starts at "now" (authed) |
| `stream_quotes(symbols, fields, max_events, max_wait_seconds)` | `GET /quotes/stream` (SSE) | **Live prices, bounded read.** Watches up to 25 US/UK tickers (`symbols` and `fields` sent comma-separated): each call opens with a `snapshot` of every symbol, then `update` frames as quotes change (about every 15 s while the market is open), and returns after `max_events` (default 50) or `max_wait_seconds` (default 30, cap 55 s) with `{events, closed, elapsed_seconds, keepalives}` — snapshot / update / error frames in arrival order, keepalives only counted. The stream is always closed on return, releasing the user's 3-open-streams cap. A 429 (stream cap) or 503 (server capacity) comes back with the backend detail, Retry-After and a next step. Market closed → use `get_quotes` (authed) |
| `register_event_subscription(topics, symbols)` | `POST /register-subscription` | Save a filter server-side → `{subscription_id, filter, cursor, created_at}`. Only events published after registration are delivered; keep the id (no list endpoint yet). 30/hour (authed) |
| `stream_event_subscription(subscription_id, cursor, max_events, max_wait_seconds)` | `GET /event-subscription/{id}` (SSE) | **Push delivery, resumable.** Same bounded-read shape as `stream_events`, but the API saves the cursor when the read closes, so repeated calls see every matching event exactly once with no `cursor` bookkeeping; `cursor` only overrides the saved position for one connection. `closed: "subscription deleted"` means stop reconnecting; 404 covers a missing id and another user's id alike (authed) |
| `delete_event_subscription(subscription_id)` | `DELETE /event-subscription/{id}` | Remove a saved subscription; any open stream on it ends with a `closed` frame within one read cycle (authed) |

### Reports & PDF templates (`tools/pdf_reports.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_latest_report(symbols)` | `POST /get-cached-reports` | **The fast path, fetch-only**, for one or more **named** tickers. Every material event writes the symbol's report as it happens, so each symbol comes back in seconds as its latest PDF — a presigned `url` (valid ~6h: download it to read the report, hand it to the user to open; call again for a fresh link) with `generated_at`, `age_hours`, `latest_event_at`, `stale`, `template` — or in `missing`. No inline PDF since 2026-11-02 (the base64 was 118K–744K characters per symbol); `stale_symbols` lists the stale hits and `rendering` is always empty (kept for older clients). `stale: true` means an event landed after the PDF — if minutes ago its report is probably still being written (it arrives on `report_plan`); otherwise `generate_report_for_stock(ticker)` writes a new note (a few minutes). 500/hour |
| `list_available_reports(event_types, report_date)` | `POST /list-available-reports` | Inventory of **saved report plans** built on or after `report_date` (`YYYY-MM-DD`, **default today**; plans stay listed for 7 days, so pass an earlier date for the running inventory — an empty list means nothing was planned in the window, not that there is no research) — every symbol whose material event (eps_update, eps_release, 8k_release, financials_release, ir_publication, transcript_update, biggest_mover, biggest_gainer, biggest_loser; company_update nightly) saved a plan, newest first, each with `event_type`, `planned_at`, `queued_at`, `source` and a `fresh` flag that applies the same rule `/get-cached-reports` uses: `true` → the report `get_latest_report([ticker])` returns is current, `false` → a newer event landed since (its report may be minutes away; otherwise `generate_report_for_stock` writes a new note). Filter by `event_types`; widen with `report_date` (a malformed date is a 422). The check between `list_realtime_events` (what just published) and `get_latest_report` (pull it), or the direct way to see what real-time research is available now |
| `generate_report_for_stock(ticker, user_override, financial_items, as_reported_financial_items, ratios, revenue_segment, technical_analysis_items, estimate_items, institutional_ownership, include_as_report_financials, as_reported_periods)` | `POST /create-full-report` | **Writes a new research note (a few minutes) that replaces the symbol's report — use sparingly.** **Standard** (ticker only): the call to make only when `get_latest_report` returned the ticker `stale` (with no report on the way) or `missing` and the user wants to wait. **Custom** (`user_override=true` + shaping lists): the same note, also replacing the symbol's report, steered toward the line items, ratios, as-reported concepts, segments, indicators, estimates, or manager CIKs the user named; the tool sets the switch whenever a shaping field is non-empty. Bespoke asks are normally explore → ideate → overlay into the template instead. Async → `{ticker: {task_id, status}}`; the task result is the saved plan, so fetch the PDF with `get_latest_report` on SUCCESS (or on its `report_plan` frame) |
| `generate_research_report(query, delivery)` | `POST /generate-research-report` | **Deep dive** (~10-12 min, async) — analyst-grade writeup, only when the user explicitly asks for a full report → `{task_id, status}` |
| `download_pdf_from_url(url, file_name)` | `POST /download-pdf-from-url` | Fallback only: fetch a presigned **S3** PDF URL server-side (SSRF-guarded) and return it inline as base64, for clients that can't reach the link but can run code to decode it — e.g. a `get_latest_report` `url` on clients that can't open the link (authed) |
| `draft_user_template(template, template_type, anchor)` | `POST /draft-user-template` | **Step 1 of 2** for a user's own PDF format: compiles an HTML page into a blueprint under several treatments and renders each as presigned **PNG previews** of the platform's specimen document — one of every content kind (title, lead, sections, bullets, KPI cards, tables, charts, figure, source line, footnote); an `add_on` at its in-report column width, a `bespoke` as full pages — plus a `draft_id`. The user signs off on how the design treats each kind of content, not on sample text. Nothing is stored — the draft lives 24h (authed, 30/min) |
| `save_user_template(draft_id, variant_id, template, template_type, anchor)` | `POST /save-user-template` | **Step 2 of 2**: pass `draft_id` + the chosen `variant_id` and the reviewed treatment is saved; or pass `template` + `template_type` (+ `anchor`) directly to skip the previews (HTML only — markdown is a 422). **One template per user — upsert**, saving replaces the previous one. Returns `{status: "SAVED", template_type, anchor, bytes, patterns, tones, warnings}` — the content kinds the design styles and its tone classes (authed, 100/min) |
| `update_user_template(template, template_type, anchor, draft_id, variant_id)` | `PUT /update-user-template` | Change the saved template — any field (omitted fields keep their stored values), or **no fields** to recompile it as stored with the current compiler. Async: `{task_id, status: "PENDING", changed, next_step}` → poll `get_task_status` for `{status: "SAVED", patterns, tones, warnings}`. 404 = nothing saved yet (save first); 422 = validation errors (authed) |
| `get_user_template()` | `GET /get-user-template` | The caller's saved template (`template_type`, `template_format`, `anchor`, sanitized `template`, timestamps). 404 = none saved; a 503 means the backend table isn't created yet, **not** "nothing saved". Also the markup to lay an agent-composed PDF out in |
| `delete_user_template()` | `DELETE /delete-user-template` | Delete the saved template — permanent, PDFs revert to the standard layouts; ownership enforced in the `WHERE` clause |

### Data exploration, citations & saved queries (`tools/data_exploration.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `company_financials(symbol, financial_type, limit, line_items)` | `POST /company-financials` | **One company's EDGAR statements, read directly** — standardized quarterly/annual (`edgar_quarterly_financials` default), as filed (`edgar_10q_financials` / `edgar_10k_financials`, XBRL concepts with accession + filing_url), 8-K tables (`edgar_eight_k`) or YoY change (`edgar_financials_yoy_change_m`, stale until the post-transcript / 19:00 ET refresh). `limit` 1-12, default 5 (includes the year-ago quarter); always pass `line_items` — unfiltered as-filed pulls cost 28K-108K tokens and provenance comes from `trace_data_sources(relation=<financial_type>, keys=[{symbol, date, statement, line_item}])`. `situate`'s table cards name it in `read_by`. Synchronous, auth |
| `company_s1(symbol, table_names, limit, sections)` | `POST /company-s1` | **One company's S-1 / S-1/A, read directly** — `s1_significant_passages` (default: one row per key passage with `passage_id`, `section`, `anchor`, `page_number`, `type`, verbatim `passage`, `why_significant`) and/or `s1_raw_tables` (`page_number`, `table_number`, `table_context`, `table_text`); every row carries `accession_no`, `form`, `filing_date`, `source_url`. `limit` 1-5 filings, default 1. An unfiltered passages read is ~390 KB, so call `list_s1_sections` first and pass `sections` (case-insensitive; filters passages only). S-1 web nodes in `situate` carry fetch hints with `{symbol, table_names, limit}`. 404 = no S-1 stored. Synchronous, auth |
| `list_s1_sections(symbol)` | `GET /list-s1-sections` | The latest S-1's sections that hold key passages, in document order: `section`, `start_page`, `end_page`, `passages` (count), with `accession_no`, `form`, `filing_date`. Returns `{symbol, count, sections, note}`; the names are `company_s1`'s `sections` values. Public |
| `explore_data_catalogue(query)` | `POST /data-catalogue-exploration` | **Default route** — fast, interactive EDA against the data platform → result sets to render as charts/tables (dashboard only, 20/hour) → `{task_id, status}` |
| `explore_data_coverage(query)` | `POST /data-coverage-exploration` | **Coverage counts and breakdowns** — how many symbols carry a dataset (IR decks, transcripts, 13F, insider, estimates…), by sector / industry / country / market cap / year, and how far history goes. Public: no account needed, so prospects can ask what the platform covers |
| `get_signed_sql_drilldown(encrypted_query_token, prompt, values, max_rows)` | `GET /query-data` | Follow a `situate` web node's `signed_query_url` (or its bare `t` token) to the rows behind it — new record flagged `is_new_record: true`, plus context rows; tokens are server-minted only, never constructed. Optional `values` (typed slot fill, no LLM) and `prompt` (natural language, fills what `values` left out) re-aim a token that is a placeholder twin at other entities; `max_rows` caps the payload, and a sliced reply carries `row_count` + `truncated: true` (authed) |
| `trace_data_sources(relation, keys, column, encrypted_query_token, prompt, values, max_documents, resolve_passages)` | `GET /trace-sources` | **Citations** — resolve numbers from `explore_data_catalogue` / `run_saved_query` / `get_signed_sql_drilldown` rows back to the filing, section, or verified quote they were read from. Prefer `relation` + `keys` (every identifying column, incl. the period) over a token |
| `get_document_section(symbol, year, quarter, n, name)` | `GET /query-section` | Open **one numbered section** of a source document — the exact earnings-call speaker turn a `trace_data_sources` citation points at. Read the four values off the citation URL; `year` / `quarter` are the **fiscal** period of the call, not the calendar quarter |
| `get_transcript_guidance(symbol, limit)` | `POST /transcript-guidance` | One company's **guidance label** call by call (`RAISED`, `INLINE`, `REVISED DOWNWARDS`, `NOT_PROVIDED`), newest first; `limit` 1-20, default 4 (about a year). Returns `{symbol, count, rows, note}` |
| `get_transcript_analysis(symbol, limit)` | `POST /transcript-analysis` | One company's **call-over-call analysis**: the summary and what the call added, removed, strengthened, weakened or reinforced against the prior call, with `source_urls` resolving its `[n]` markers on calls that have stored citations. Returns `{symbol, count, rows, note}` |
| `save_user_query(user_request, query_tokens)` | `POST /save-user-query` | Save an `explore_data_catalogue` result's opaque `query_token`s under the user's own wording, so the request can be replayed without re-planning it. Returns `{msg, id, placeholder_status}` — `id` is the delete key; `PENDING` means the backend is authoring a **placeholder twin** of each query plus the row's `metadata` slot schema (~10 s to 5 min) so the request can later be re-asked for other entities; `NOT_DISPATCHED` means exact replay only (authed, owner-scoped; **no upsert** — saving twice creates two rows, 100/min) |
| `list_saved_queries(limit)` | `GET /get-saved-queries` | The caller's saved requests, newest first — `id` (what delete takes), `queries` (the tokens for an exact replay), `query_placeholder` (the twin tokens, index-aligned with `queries`), `user_request` (the user's own label), and `metadata`: the row's `summary` (one line, slots in braces), `parameters` slot schema (`{name, type, description, example}` — the keys of `run_saved_query(values=…)`), `entities`, `datasets`, `topics`, per-query `result_schema`, `stale`, `run_count`, `last_run_at`. **Match a question on `metadata`, not on the label**, and skip `stale` rows; `metadata` and `query_placeholder` are `null` until the placeholder task has run. A 503 means the backend table isn't created yet, **not** "nothing saved" |
| `run_saved_query(query_tokens, prompt, values, max_rows)` | `GET /query-data` | Replay a saved request: each token runs against **live** data, synchronously, in the order given (max 25) — rows only, never SQL; seconds instead of a ~1-5 min planning job, and no draw on the 20/hour exploration budget. With `query_placeholder` tokens, `values` (keyed by `metadata.parameters`, filled deterministically with no LLM — entity-set slots take `[{id, name}]` rows and a name with no id resolves server-side) re-aims the saved queries; `prompt` ("the past 8 quarters of sales for KSS") fills only what `values` left out, and a slot neither covers keeps its saved example. The reply carries `parameters`, `defaulted_parameters` and `ignored_values`; a 422 means the request could not be mapped — fall back to `explore_data_catalogue`. **Always pass `max_rows`** (e.g. 500): a row's `_constituents` companion returns 7,000–35,000 rows uncapped |
| `delete_saved_query(query_id)` | `DELETE /delete-saved-query` | Delete one saved request by `id` — permanent, and the tokens go with it; the 404 deliberately covers both "no such id" and "not yours" |

### Market data (`tools/market_data.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_technical_indicator_data(symbol, indicator, start_date, end_date)` | `GET /technical-indicator-endpoint` | Daily history of one technical indicator (from `list_options("technical_indicators")`) over an inclusive `YYYY-MM-DD` range (authed) |
| `get_technical_snapshot(symbols, sectors, marketcap_types, sp_index, indicators, price_above_50_sma, price_above_200_sma, sma_50_above_200, rsi_overbought, rsi_oversold, macd_buy, limit)` | `POST /technical-snapshot` | **Latest daily technical indicators for many symbols in one call** (max 200 symbols), or a screen of the universe by sector, market cap, S&P 500 membership and stored signal flags. `indicators` from sma, ema, rsi, macd, bollinger_bands, adx, atr, obv, stoch, mfi, cci, mom, roc, willr, sar, aroon (server default sma, rsi, macd, atr, obv). Rows are largest market cap first, up to `limit` (1-500, server default 50; set it to at least the number of symbols passed). `is_50_sma_higher` / `is_200_sma_higher` are TRUE when that SMA is **above** the close (price below its average). Every argument is optional and unset ones are left out of the body. Returns the endpoint's `{rows, not_covered}` as is; use `get_technical_indicator_data` only for one symbol's history or for `not_covered` symbols (authed) |
| `get_quotes(symbols, fields)` | `POST /quotes` | **Current price and change vs the prior close for up to 25 US/UK tickers in one call** (e.g. `AAPL`, `VOD.L`, `^GSPC`). `fields` picks from price, change, change_percent, volume, timestamp (omit for all). Returns `{as_of, delay_status, quotes, errors}`: `delay_status` is real time, delayed or closed (closed = last session's final quote); every symbol comes back in `quotes` or in `errors` with a reason; UK `.L` prices are in pence. Live watching: `stream_quotes`; history: `get_technical_indicator_data` / `detect_intraday_outlier_jumps` (authed) |
| `detect_intraday_outlier_jumps(symbol, frequency, zscore_threshold)` | `GET /detect-intraday-outlier-jumps` | Live look at today's 1-min tape; at `frequency` (from `list_options("intraday_frequency")`); flags bars whose move is a daily-sigma outlier (synchronous, authed) |
| `get_aftermarket_data(symbols, start_datetime, end_datetime)` | `POST /get-aftermarket-data` | Query **stored** after-hours 15-minute bars (open/high/low/close/volume, 16:00-20:00 ET) for symbols over an ET datetime range; rows ordered symbol, bar time DESC (defaults to today, authed, 300/min) |
| `predict_earnings_move(symbols)` | `POST /predict-earnings-announcement-move` | Expected size of each stock's move on its next earnings reaction (e.g. NFLX `expected_move` 0.10, about 10%), next to its own historical average |
| `list_earnings_announcements(start_date, end_date, symbols, industry, sector, market_cap)` | `POST /list-upcoming-earnings-announcements` | Scheduled earnings announcements in a date window (both default to today), covered names only; `sector` / `industry` / `market_cap` validated server-side (422 on a bad value) |
| `is_market_open(exchange)` | `GET /is-market-open` | Is an exchange open now — returns a single `is_open` boolean (exchange code, default `NYSE`) — routes between `detect_intraday_outlier_jumps` (open) and `get_aftermarket_data` (closed). Public |

### Institutional ownership (`tools/institutional_ownership.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_13f_position_changes(cik, position_filter)` | `POST /13f-position-change` | One filer's positions in its **latest filed quarter**, one row per position with share and value changes and `sec_urls`. `position_filter` defaults to `NEW` + `CLOSED` here (the API defaults to all five; BlackRock's full book is 2,680 rows, 1.16 MB). Returns `{cik, position_filter, count, rows, note}` |
| `get_13f_ownership_by_manager_type(symbol, manager_type, limit)` | `POST /13f-position-by-manager-type` | One symbol's institutional ownership **by manager type, per quarter**. `limit` counts quarters (1-8, default 8). Changes are percentages of value, so they include price moves. Returns `{symbol, count, rows, note}` |
| `get_13f_cik_allocation(cik, group_by, limit)` | `POST /13f-cik-allocation` | One filer's **portfolio weights** by sector or industry against all institutions. `weight_pct` is a share of `covered_value`, so report `coverage_pct` with it. `limit` defaults to 8 quarters for sector and 2 for industry (about 300 KB at 8). Returns `{cik, group_by, limit, count, rows, note}` |
| `get_13f_sector_weights(manager_type, sectors, min_portfolio_value, limit)` | `POST /13f-sector-weights` | How **hedge funds and other large 13F filers are positioned by sector**, and the change from the previous quarter, one row per `(quarter, manager type, sector)`: `{date, manager_type, sector, num_managers, value, weight_pct, median_manager_weight_pct, num_managers_compared, previous_quarter_weight_pct, weight_chg_pts}`. `manager_type` defaults to `["Hedge Fund"]` (values from `list_options("institutional_investor_types")`), `min_portfolio_value` to 3000000000 dollars, `limit` to 1 quarter (1-8); all three are always sent, `sectors` only when set. `weight_pct` is dollar-weighted (the largest managers drive it), `median_manager_weight_pct` is the typical manager; both are **percents** (27.88 = 27.88%). `weight_chg_pts` is percentage points over managers that filed in both quarters, so it can differ slightly from the difference of the two weights. Weights move with prices as well as trades, so a rising weight is not proof of buying; quarter-end US long stock only (no shorts, options or ETFs), filed up to 45 days later. Returns `{manager_type, sectors, min_portfolio_value, limit, count, rows, note}` |

All four are synchronous and need auth (100/min, counts toward plan quota). The CIK comes from `list_options("institutional_managers", q=...)`.

### Investor-relations documents (`tools/ir_documents.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `list_ir_documents(symbol, limit)` | `POST /ir-document` | A company's **IR documents** (decks, presentations), newest first. `limit` 1-100, default 10. A row is `{document_url, symbol, title, doc_type, fiscal_year, fiscal_period, published_date, page_count, content_type, source_url, last_updated}`. `document_url` is the stored copy that `get_ir_document_content` takes; `source_url` is the company's IR-site link. Returns `{symbol, count, rows, note}` |
| `get_ir_document_analysis(symbol, limit)` | `POST /ir-document-analysis` | The **analyst's read** of the most recent decks, with the latest analysis for each deck. `limit` 1-50, default 5. A row is `{symbol, document_url, source_url, title, doc_type, document_date, summary, key_takeaways, reported_metrics, guidance_commentary, flags, cited_pages, page_number_url, last_updated}`. `page_number_url` holds `document_url#page=N` links in cited order (empty when nothing was cited). Those links are the analysis's provenance, and the agent cites them whenever it repeats a figure. Returns `{symbol, count, rows, note}` |
| `get_ir_document_content(url)` | `POST /ir-content` | A deck's **extracted text, page by page**: `{page_number, page_number_url, char_count, content}`. `url` must be a `document_url` (http(s), no whitespace, max 2048 characters). A trailing `#page=N` from a `page_number_url` is removed before the call. Returns `{url, count, pages, note}` |
| `get_ir_financial_tables(symbol, limit, fiscal_year)` | `POST /ir-financial-tables` | The **financial tables extracted from the most recent decks**: management's own slide figures (non-GAAP metrics, segment results, KPIs, guidance ranges), which are adjusted and unaudited; GAAP line items come from `company_financials`. `limit` 1-50, default 5; `fiscal_year` is an optional list of integers (e.g. `[2026]`) and is left out of the request body when not given. Returns the backend response as is (compact JSON, no structured output): `{SYMBOL: {documents: [{document_url, fiscal_year, fiscal_period, fiscal_reporting_period, pages: {page_number: [cell, ...]}}]}}`. Values are strings. A cell's period is its `column_label`, not the document's `fiscal_year` / `fiscal_period`. Each cell carries a `page_url`, and the agent cites it |

Typical chain: `list_ir_documents` → `get_ir_document_analysis` → `get_ir_document_content` for the cited pages, with `get_ir_financial_tables` for the deck figures. All four are synchronous and need auth (100/min per user, counts toward plan quota). The tools surface a 401 (sign-in expired) and a 429 (rate limit or plan quota hit) as tool errors.

### Earnings season (`tools/earnings_season.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_earnings_season_cohort(symbol, sector, sp_index, country, marketcap_type, limit)` | `POST /earnings-season-cohort` | Each covered company's **latest earnings result this season**, one row per symbol, newest first. `limit` 1-1000, default 100. A row is `{symbol, sector, sp_index, country, marketcap_type, date, eps_actual, eps_estimated, revenue_actual, revenue_estimated, beat_flag, eps_yoy_change, cohort}`. `beat_flag` is `beat` / `miss` / `in_line`; `eps_yoy_change` is a **fraction** (0.12 = +12%, null with no prior-year actual); `cohort` is `sp500` / `beyond_sp500_us` / `other`. Returns `{filters, count, rows, note}` |
| `get_earnings_season_cohort_summary(group_by, sector, sp_index, country, marketcap_type, min_companies)` | `POST /earnings-season-cohort-summary` | **The current season aggregated per group**: earnings breadth across the whole universe (S&P 500 and beyond) in one small call. `group_by` is a list of `sector` / `sp_index` / `cohort` / `marketcap_type` / `country` (default `[sector, sp_index]`); `min_companies` 1-100, default 1, drops smaller groups. A row is the group columns plus `{company_count, beat_count, miss_count, in_line_count, beat_rate, miss_rate, eps_yoy_count, median_eps_yoy_change, latest_report_date}`. `beat_rate`, `miss_rate` and `median_eps_yoy_change` are **fractions** (0.12 = 12%); the median skips companies with no prior-year EPS (`eps_yoy_count` says how many it covers). Returns `{filters, count, rows, note}` |
| `list_ir_documents_season(symbol, sector, sp_index, country, marketcap_type, limit)` | `POST /ir-documents-season` | **IR decks and press releases published or ingested this season**, across companies, newest first. `limit` 1-500, default 50. A row is `{document_url, symbol, company_name, sector, industry, country, sp_index, marketcap_type, in_coverage_universe, document_date, published_date, ingested_at, doc_type, title, source_url, fiscal_year, fiscal_period, page_count, pages_extracted, has_extracted_text}`. Symbols are **not** limited to the coverage universe (`in_coverage_universe = false` marks the rest); rank recency on `document_date` (`published_date` is mostly null); `document_url` feeds `get_ir_document_content`. Returns `{filters, count, rows, note}` |

Every filter is optional and filters are ANDed; unset filters are left out of the request body. `symbol` is a ticker (1-12 characters, A-Z 0-9 `.` `-`), `sector` one of the 11 sectors (Basic Materials … Utilities), `marketcap_type` one of Micro-cap / Small-cap / Medium-cap / Large-cap / Mega-cap, `country` a 2-letter ISO code, `sp_index` a boolean. An empty list is a valid answer (`note` explains it), not an error. Typical chain: `get_earnings_season_cohort_summary` for breadth (e.g. beat rate by sector) → `get_earnings_season_cohort` (e.g. small-cap healthcare misses) → `list_ir_documents_season` for those names → `get_ir_document_analysis` / `get_ir_document_content` on the decks. All three are synchronous and need auth (100/min per user, counts toward plan quota); 401, 422 and 429 come back as tool errors.

### Sector performance (`tools/sector_performance.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_sector_price_performance(sectors, sp_index)` | `POST /sector-price-performance` | **Price returns by sector**, one row per sector: `{sector, universe, as_of, n_symbols, median_return_*, mcap_weighted_return_*}` for `1d`, `1w`, `1m`, `3m`, `6m`, `12m`, `ytd`. Returns are in **percent** (1.25 = +1.25%), unlike the fractions in the earnings tools. `sp_index` true = S&P 500 members, false = companies outside the S&P 500, omitted = all. Returns `{filters, count, rows, note}` |
| `get_sector_volume_performance(sectors, marketcap_types, limit)` | `POST /sector-volume-performance` | **Share volume by sector and market-cap bucket** for US listings, one row per `(date, sector, marketcap_type)`: `one_week`, `one_month`, `three_months`, `six_months`, `one_year`, plus `*_pct`, the **percent** change against the window just before it of the same length. `limit` 1-252, default 1, counts the most recent **dates**, not rows. Returns `{filters, count, rows, note}` |
| `get_sector_valuation(sectors, sp_index, marketcap_types, countries, ratios)` | `POST /sector-valuation` | **Trailing-twelve-month valuation by sector**, one row per `(sector, ratio)`: `{sector, ratio, n_symbols, n_in_stats, p25, median, p75, as_of_date}`. `ratios` defaults to all 12 (`priceToEarningsRatio`, `priceToBookRatio`, `priceToSalesRatio`, `priceToFreeCashFlowRatio`, `priceToOperatingCashFlowRatio`, `evToEBITDA`, `evToSales`, `evToFreeCashFlow`, `evToOperatingCashFlow`, `earningsYield`, `freeCashFlowYield`, `dividendYield`). Multiples (`priceTo*`, `evTo*`) are plain **x** (18.5 = 18.5x) over positive values only, so loss-makers drop out (`n_in_stats` vs `n_symbols` shows how many); yields are **fractions** (0.05 = 5%) and keep their sign. ETFs, funds and inactive names are excluded. `countries` is a list of 2-letter ISO codes. Returns `{filters, count, rows, note}` |
| `get_sector_beta(sectors, sp_index, marketcap_types)` | `POST /sector-beta` | **Median beta vs the S&P 500**, one row per `(sector, sp_index, marketcap_type)`: `{sector, sp_index, marketcap_type, median_beta}`. Beta is a plain number, **not** a percent (1.0 = moves with the S&P 500, above 1 more, below 1 less), measured over the trailing 252 trading days. US common stocks only; companies with under 252 days of returns are not covered. Rows carry no company count and some combinations hold only 1-4 companies (e.g. S&P 500 Medium-cap), so don't read much into a single odd row, and don't average the medians into one sector figure. `marketcap_type` can be null. Returns `{filters, count, rows, note}` |
| `get_sector_rating_actions(sectors, sp_index, marketcap_types, countries, days)` | `POST /sector-rating-actions` | **Analyst upgrades and downgrades per sector** over the last `days` days ending today (1-365, default 30, always sent), one row per sector: `{sector, start_date, upgrades, downgrades, maintains, net_upgrades, upgrade_share_pct, companies, companies_upgraded, companies_downgraded, latest_action_date}`. `upgrades` / `downgrades` / `maintains` count **firm actions** (a company upgraded by three firms adds 3 to `upgrades` and 1 to `companies_upgraded`); `net_upgrades` = upgrades - downgrades. `upgrade_share_pct` is a **percent** (43.8 = 43.8%) of upgrades over upgrades + downgrades, null when there were none. A sector with no actions has no row. Downgrades usually outnumber upgrades market-wide, so compare sectors with each other rather than with 50%; under 10 upgrades + downgrades is a thin read. Returns `{filters, count, rows, note}` |
| `get_sector_estimate_growth(sectors, sp_index, marketcap_types, countries)` | `POST /sector-estimate-growth` | **Forward consensus EPS and revenue growth per sector**, one row per sector: `{sector, as_of_date, n_symbols, next_quarter_eps_growth_pct, next_quarter_revenue_growth_pct, n_ntm_eps_growth, ntm_eps_growth_p25_pct, ntm_eps_growth_pct, ntm_eps_growth_p75_pct, ntm_revenue_growth_pct, pct_ntm_eps_above_ltm}`. Every `*_pct` is a **percent** (12.5 = 12.5%). `next_quarter_*` is the median company's next-quarter consensus vs the same quarter a year earlier; `ntm_*` is the next four quarters' consensus vs the four just ended, with EPS growth measured only where the base is positive (`n_ntm_eps_growth` of `n_symbols`). Consensus vs consensus, never reported results. A low base can make next-quarter growth extreme, so prefer the ntm figures for comparisons. Percentiles can be null. Returns `{filters, count, rows, note}` |

Every filter is optional. `sectors` is a list of the 11 sector names, `marketcap_types` a list of Micro-cap / Small-cap / Medium-cap / Large-cap / Mega-cap and `countries` a list of 2-letter ISO codes; omitting a filter covers all values, and unset filters are left out of the request body. An empty list is a valid answer (`note` explains it), not an error. All six tools are synchronous and need auth (counts toward plan quota); 401, 422 and 429 come back as tool errors.

### Macro (`tools/macro.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_macro_signals(pillar, series_id, signal_key, limit)` | `POST /fred-macro-signals` (+ `POST /fred-macro-derived` while the API still returns a plain list) | **The one call for a 360-degree view of macro conditions.** `derived` comes first and gives the regime: Flexreport's derived signals (spreads, real rates, breakevens, volatility) as `{signal_key, label, pillar, as_of, value, chg_1m, chg_3m, zscore_2y, regime, last_updated}`. A derived `as_of` is the date the signal was calculated, so its inputs can be older, and `regime` can be null. `non_derived` is the evidence: the latest reading per live FRED series (growth, jobs, inflation, housing, commodities, ...), most popular first, as `{series_id, title, pillar, value_type, transform_class, units, native_freq, is_live, days_stale, as_of, level, chg_1m/3m/6m/12m, chg_1m/3m/12m_bp, yoy_pct, qoq_pct, zscore_2y, pctile_5y, trend}`. `transform_class` says which fields carry the signal (`bp_delta_z` → `chg_*_bp` + `zscore_2y`; `growth_yoy` → `yoy_pct`; `level_z_pct` → `zscore_2y` + `pctile_5y`; `pct_change_z` / `smoothed_pct` → `chg_*` + `trend`). Don't base a conclusion on `derived` alone. Where a derived signal and its FRED series disagree on a change, quote the FRED series. `pillar` is required. `series_id` filters only `non_derived` and `signal_key` filters only `derived`. `limit` (1-250, default 100) caps only `non_derived`. Returns `{filters, derived, non_derived, note}`; `note` is set only when both lists are empty |
| `fred_lookup(series_name, limit)` | `GET /fred-lookup` | Search FRED series by name: `{series_id, title, frequency, units, seasonal_adjustment, popularity, observation_start, observation_end, pillar, is_live}`. `limit` 1-250, default 50. Returns `{filters, count, rows, note}` |
| `get_fred_series_data(series_id, start_date, end_date)` | `POST /fred-series-data` | One series' history: `metadata` (incl. `rolling_window`) plus `observations` `{series_id, date, value, rolling_average}`, where `rolling_average` is a trailing mean whose window follows the series frequency. A range with no observations returns an empty list with `note` set. Returns `{filters, metadata, count, observations, note}` |

`pillar` is a list of commodities, credit_risk, equity, financial_conditions, fiscal, growth_activity, inflation, labor, money_liquidity, other, rates_curve, usd_fx, volatility_uncertainty. Every row's `as_of` is the date of the reading (for a derived signal, the date it was calculated), not today. Don't guess identifiers. `signal_key` is one of breakeven_10y, credit_spread_baa_aaa, credit_spread_baa_ust, dollar_index, financial_conditions, jobless_claims, policy_uncertainty, real_10y, real_fed_funds, term_spread_10y_ff, vix_level. Look up `series_id` with `fred_lookup`. All three tools need auth (counts toward plan quota); 401, 404, 422 and 429 come back as tool errors. The `sector-screener` workflow chains these into a top-down screen.

### Earnings, estimates, analyst ratings & insiders (`tools/company_data_updates.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_earnings_history(symbol, limit)` | `POST /earnings-history` | One company's **quarterly earnings reports**, newest first: `{symbol, date, status, timing, fiscal_year, fiscal_period, period_ending, eps_actual, eps_estimated, eps_surprise, revenue_actual, revenue_estimated, revenue_surprise, beat_flag, eps_yoy_change}`. `limit` 1-20, default 8 **reported** quarters; the next scheduled report (`status: upcoming`) is added on top. Surprises and `eps_yoy_change` are **fractions**; EPS is adjusted (street), not the GAAP EPS in `company_financials`. Returns `{symbol, limit, count, rows, note}` |
| `get_analyst_estimates(symbol, limit)` | `POST /analyst-estimates` | One company's **quarterly consensus** (EPS / revenue avg-low-high, EBITDA, net income, analyst counts, consensus YoY growth as fractions), newest period first. `limit` 1-20, default 8, counted back from the furthest of the next 4 quarters (8 = next 4 + last 4 ended). Low/high are null when `est_range_is_modeled`; no revision history. Returns `{symbol, limit, count, rows, note}` |
| `get_analyst_rating_actions(symbol, limit)` | `POST /analyst-rating-actions` | One company's **upgrades / downgrades / maintains**, newest first: `{date, rating_company, prev_rating, new_rating, action, news_title, publisher, news_url}`. `limit` 1-200, default 25. Ratings are in each firm's own words; `news_*` is null for most actions. Returns `{symbol, count, rows, note}` |
| `get_analyst_rating_summary(symbol, limit)` | `POST /analyst-rating-summary` | **Where the analysts stand now**: `{symbol, consensus_rating, firm_count, analysis, firms, note}`. `limit` 1-100, default 25 firms, most recently active first; `firm_count` counts every firm active in the year up to the latest action, even when `limit` cuts the list. `analysis` can be months old, so its date is reported |
| `get_insider_transactions(symbol, side, role, limit)` | `POST /insider-transactions` | One company's **Form 4 trades** by senior insiders over the last 6 months, newest first. `side` defaults to `BUY` + `SELL` (open market); `role` narrows to ceo / director / founder / ten_pct_owner (ANY of); `limit` 1-500, default 50. `mkt_value` is shares × close for every side. Rows carry ~1 KB of `footnotes` (CSCO default: 49 rows, 53 KB). Returns `{symbol, side, role, count, rows, note}` |
| `get_insider_activity_summary(symbol, limit)` | `POST /insider-activity-summary` | One company's **insider activity rolled up** by quarter (`limit` 1-36, default 8) and by insider (last 6 months, largest net dollar value first). Buy / sell / net are open-market trades valued at the close; `net_buy_ratio` runs -1 to +1. Returns `{symbol, quarters, insiders, note}` |

Until these endpoints, the same rows were reachable only through `explore_data_catalogue` or a signed drilldown link. Typical chains: `get_earnings_history` ↔ `get_analyst_estimates` ↔ `company_financials`; `get_analyst_rating_summary` → `get_analyst_rating_actions`; `get_insider_activity_summary` → `get_insider_transactions`. An unknown symbol returns empty results (never a 404), with `note` set; a bad symbol or enum value is a 422. All six are synchronous and need auth (100/min per user, counts toward plan quota); 401, 422 and 429 come back as tool errors.

### Data feeds (`tools/data_feeds.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `download_dataset(dataset, start_date, end_date, latest_file_version, bulk_download, event_types, symbols, include_page_text, document_urls, max_rows)` | `GET /list-data-feed-options` + `POST /download-flexreport-dataset` | Read Flexreport's **versioned daily feed files** by date. The feeds are not hardcoded: each call first reads the public catalogue (`list_options("data_feeds")`) and refuses an unknown `dataset` or `event_types` before spending a download; the catalogue's `returns` picks rows vs presigned links (valid 12 h), and rows carrying `document_url` + `page_number` collapse to one row per document unless page text is asked for. **Rate-limited to 3 calls/week per user**, so `start_date` is required (explicit ET dates, never the API's UTC default) and the tool does the narrowing itself on the one response: `symbols` / `document_urls` filtering, page collapsing, a `max_rows` cap (default 500) with `row_count` / `truncated`, and `notes` saying what was left out. Fetch once and embed; never poll it from a dashboard (authed) |
| `draft_custom_dataset(request, previous_draft_id, feedback, sample_rows, target_format)` | `POST /draft-custom-dataset` | Step 1 of the user's **own scheduled datasets**: plans candidate tables from a plain-English description and samples each; `target_format` rss/atom shapes one row per feed item. Async (`task_id` = `draft_id`, ~45 s-4 min via `get_task_status`; `sample_rows` 1-5, default 5). For event/news feeds the agent researches first (situate + ontology, definitions agreed with the user, one scoped explore census) and sends a request naming the table and column behind each field; plain data feeds draft directly. Research reports are in every feed by default: the build adds `research_url` to rows with a `symbol`/`ticker` column, so the request never writes report links (that link is for the feed's readers only: agents never call or offer it, and users get reports via `get_latest_report`); the result's candidates carry an opaque `query_token` that is never shown, only passed to the save. Refine with the same `request` + `previous_draft_id` + `feedback`. 20/hour per user (authed) |
| `save_user_dataset(draft_id, query_token, dataset_name, date_mode, cron, format, build_now)` | `POST /save-user-dataset` | Step 2: saves the chosen candidate with its schema, format (parquet, csv, tsv, json, jsonl, xlsx, xml, rss, atom), date mode (`rolling` shifts fixed dates to each build date, `snapshot` re-runs as saved) and any valid 5-field ET cron (hourly, every 30 minutes, ranges). New items are LLM-reviewed before publishing, up to 40 per build (the rest of a large first build publish as queried and are reviewed later; links/GUIDs/tickers/dates never change); rss items carry `<company:symbol>` and up to 10 `<category>`, one item per guid. Every row with a `symbol`/`ticker` gets `research_url`, a fixed signed link (`/user-dataset-research/<token>/<SYMBOL>`, no sign-in) to the research report PDF behind the item, shown as a "Research" link in rss/atom items. It exists only for feed redistribution: anyone holding the feed can open its reports (the agent says so when the user plans to share it), deleting the dataset kills the links, and agents never call it or offer it as a download route. Upserts by name; schedule appears as `ds:{email}:{name}` in `list_scheduled_tasks`. Returns `latest_url`, a fixed sign-in-free link to the newest file, and `feed_fields` for rss/atom. Max 5 datasets, 10 schedules shared with workflows (authed) |
| `list_user_datasets(dataset_name, start_date, end_date, latest_only)` | `GET /list-user-datasets` | The user's datasets with last build status (`written` / `unchanged` / `empty` / `too_large` / `schema_drift` / `failed`) and presigned 12 h links to each build's file — handed to the user, never fetched (authed) |
| `get_user_dataset_file(dataset_name, version)` | `GET /list-user-datasets` + the file at `latest_url` (or a dated version's presigned link) | Reads one of the user's datasets **as published** and returns its rows (json, jsonl, csv, tsv, xml, or rss/atom items with categories, tickers and `research_url`). This is how dashboards read a dataset, never a replay of its saved query; the file is fetched server-side without the bearer (the link is its own key) under the response size cap (authed) |
| `delete_user_data_feed(dataset_name)` | `DELETE /delete-user-data-feed` | Removes one of the user's datasets entirely: schedule, files, fixed link and saved query. Irreversible, so the agent confirms first; a 503 is safe to retry (authed) |

### Portfolios & strategies (`tools/strategies.py`)

Model output, not investment advice: every synchronous result carries a `notice` field saying so,
with the no-paid-promotion / no-positions disclosure (see [Not investment advice](#not-investment-advice)).

| Tool | Backend endpoint | What it does |
|---|---|---|
| `optimize_portfolio_default(symbols, risk_tolerance)` | `POST /optimize-symbols-non-llm` | **Default optimizer** — risk-optimized weights for a ticker list, synchronous, no LLM; unsupported tickers in `missing`, short-history ones in `dropped`. Public |
| `optimize_portfolio(symbols, risk_tolerance, delivery)` | `POST /optimize-symbols` | Slower LLM-curated variant: multi-signal scoring + LLM curation + risk optimization. Async → `{task_id}` (10/hour) |
| `get_stock_picks(strategy_name)` | `GET /get-stock-picks` | Latest LLM-selected stock picks for the current rebalance (optionally one strategy) |
| `get_strategy_performance_summary(amount)` | `GET /get-strategy-performance-summary` | Leaderboard of every strategy book vs the S&P 500 since inception (return, excess, Sharpe, drawdown, YTD, growth of `amount`) — the first stop for "how are the picks doing?" |
| `get_strategy_track_record(strategy_name, book, amount)` | `GET /get-strategy-track-record` | One book's daily since-inception series vs the S&P 500 plus headline stats; `book` = `llm` (default) or `mechanical`, `strategy_name` may be `pooled` |
| `get_strategy_swaps(strategy_name)` | `GET /get-strategy-swaps` | Per-trade ledger of weekly adds / drops, each measured against the S&P 500 (drops as foregone return) |

### Scheduling (`tools/scheduling.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `schedule_task(name, steps, regular_cron, delivery, description)` | `POST /save-user-workflow` | Save a 1-8 step workflow (`fetch` allowlisted endpoints + `transform` steps) and attach a recurring cron delivery; upsert by lowercase-slug `name` |
| `list_scheduled_tasks()` | `GET /get-scheduled-tasks` | The caller's cron jobs (`name`, `schedule`, `enabled`, `last_run_at`, `total_run_count`); workflow jobs are named `wf:{email}:{workflow-name}` |
| `delete_scheduled_task(task_name)` | `DELETE /delete-scheduled-task` | Remove a cron job by the full `name` from `list_scheduled_tasks`; the saved workflow definition is kept |

### Utility & billing (`tools/utility.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `get_task_status(task_id)` | `GET /task-status` | Poll an async job to `SUCCESS` and read its `result`. Results over 8 MB (`MCP_MAX_TASK_RESULT_BYTES`) are refused with a "narrow the query" error; every other backend response is capped at 16 MB (`MCP_MAX_RESPONSE_BYTES`) in `_send` |
| `list_options(kind, ticker, q, cik, manager_type, limit, offset)` | `GET /list-realtime-event-options`, `/list-financial-items`, `/list-financial-ratios`, `/list-as-reported-items?ticker=`, `/list-revenue-segments?ticker=`, `/list-institutional-managers?q=&cik=&manager_type=&limit=&offset=`, `/get-sectors`, `/list-institutional-investor-types`, `/list-countries`, `/get-fiscal-quarter`, `/list-marketcap-options`, `/list-intraday-chart-options`, `/list-technical-indicators`, `/list-tickers`, `/list-symbols-with-names`, `/list-data-feed-options` | One catalogue tool: enumerate valid values for a parameter (event types, line items, ratios, a filer's own as-reported XBRL concepts and revenue segments (`ticker`), institutional managers by name fragment / CIK / manager type (`q` / `cik` / `manager_type`, paged with `limit` / `offset`), sectors, investor types, countries, fiscal quarter, market-cap buckets, intraday frequencies, technical indicators, the ticker universe with or without company names, and the `download_dataset` feeds) |
| `list_sub_industries(sectors)` | `GET /get-sub-industries` | Distinct industries within the given sector(s) |
| `onboard_symbol(symbol)` | `POST /onboard-symbol` | Request onboarding of an uncovered ticker (async, authed, 5/hour) |
| `upgrade_plan()` | `GET /payment/upgrade-link` | Checkout link to upgrade or change the user's plan (e.g. after hitting a quota); payment completes in the browser |
| `manage_billing()` | `GET /payment/portal-link` | Stripe billing-portal link — invoices, card, cancellation |

### Feature requests (`tools/feature_requests.py`)

| Tool | Backend endpoint | What it does |
|---|---|---|
| `submit_feature_request(request)` | `POST /feature-requests` | Forward the user's own enhancement request (20-4000 chars) for LLM review; returns `{task_id, status: "STARTED"}`, the outcome is emailed, accepted ones appear as `FR-U-<first 8 chars of task_id>` at https://flexreportfinance.com/agent-activity (authed, 5/hour) |

For a single named company, start with `situate(symbols=[symbol])` and pair it with `get_company_snapshot`. The snapshot is the **what** (where the company stands now: thesis, fundamentals, technicals, ownership, grades); situate's event web is the **why** (the episode behind it: earnings print → 8-K → transcript update → IR publication → analyst reaction, in order), plus the cards and the follow-up tools for each node. A snapshot on its own is a verdict with no evidence; the web is the evidence.

Typical agent loop: default to `explore_data_catalogue(query)` for open-ended/exploratory questions (fast, interactive charts/tables). Escalate only on a crystal-clear intent — `get_latest_report(symbols)` for the existing report on a named ticker, `get_workflow("stock-screener")` to screen for new opportunities, or `generate_research_report(query)` for an explicit deep dive (~10-12 min, async — **poll** with `get_task_status`).

Asked the same question twice — or the same question about a different company? `explore_data_catalogue` re-plans its SQL every time, so once an exploration is done the agent offers to save it: `save_user_query` stores its `query_token`s, and the backend authors a **placeholder twin** of each query — lifting the ticker, CIK list, date, interval, and count into typed slots — alongside the row's `metadata`, which names those slots and summarises what the row asks. `run_saved_query` then replays the row's `queries` exactly (the same queries against live data, in seconds, no planning step, no polling), or takes the row's `query_placeholder` tokens plus typed `values` to re-aim the request at other entities — "TGT's last 8 quarters of sales" saved yesterday answers "KSS's last 8 quarters of sales" today, deterministically and with no language model in the fill, the substituted `parameters` (and any `defaulted_parameters` / `ignored_values`) returned beside the rows; a `prompt` still covers what the agent cannot type. `list_saved_queries` is the thing to check **before** any exploration, matching the question against each row's `metadata` — `summary`, `parameters`, `datasets` — rather than its `user_request` label, and skipping rows marked `stale`; `delete_saved_query` clears one out. Pass `max_rows` on every replay, and pick the queries to run from `metadata.result_schema` so the `_constituents` companion (7,000–35,000 rows) stays out of the call. The tokens are opaque ciphertext the backend minted: pass them through unchanged, never construct or edit one, and never show one to the user.

Want reports in your own format? A user supplies an HTML page — masthead, colours, layout, branding — and it is saved as a **blueprint**: the author's stylesheet and page chrome plus one markup pattern per content kind, which the backend applies automatically to every report written for that user (each event-time report gets a copy in their template, which `get_latest_report` serves as `template: "user"`, and scheduled reports). A template is structure and style applied to the document's own content: nobody fills template markup, and no other call changes. It is a visual choice, so it is approved by **looking**: `draft_user_template` compiles the page under several treatments and renders each as PNG previews of the platform's specimen document (an `add_on` restyles one section of the standard layout, named by `anchor`; a `bespoke` drives the whole document), the user picks one, and `save_user_template(draft_id, variant_id)` stores that treatment — one template per user, upserted. `update_user_template` changes any field later, or recompiles the stored design when called with no arguments; `get_user_template` shows what is in force; `delete_user_template` returns the user to the standard layouts.

There is no agent-driven PDF builder: the `build_pdf_full_width` / `build_pdf_sidebar` tools (backend `/create-pdf` and `/create-pdf-sidebar`) and the `pdf_options` catalogue were retired in favour of templates. When a user wants a document composed from Flexreport Finance data that no backend report covers — including a **bespoke** take on a company report ("the SNOW report, built around product revenue and RPO") — the agent explores the items they named, ideates with them over the result sets, and builds the PDF with its own document tooling, overlaying the agreed results in the user's saved template (`get_user_template`) when one exists — and offering to draft one (draft → preview → save, then update) when none does.

Reports are written at event time: each material event publishes a new report for the symbol, announced on the stream-only `report_plan` topic. The two report endpoints are strictly separate:

- **`get_latest_report` → `/get-cached-reports` is the fast path, and fetch-only.** A material event publishing for a symbol saves a report plan (JSON — brief, queries, results, format map) and writes the symbol's report from it within minutes, plus a copy in each saved user template (`template: "user"`). The endpoint returns that latest PDF in seconds, tagged `stale` (`true` = an event landed after it — its report may still be in progress) or lands the symbol in `missing`. Nothing is rendered on fetch: `rendering` is always empty.
- **`generate_report_for_stock` → `/create-full-report` writes a new research note (a few minutes), used sparingly.** The agent calls it with the ticker alone only when `get_latest_report` returned the symbol `stale` with no report on the way, or `missing`, and the user wants to wait; the note replaces the symbol's report, so later `get_latest_report` calls return it and `report_plan` subscribers are notified. Never fanned out across a list.
- **Bespoke requests go through exploration, not a rebuild.** The agent explores the items the user named (`list_saved_queries`, then `explore_data_catalogue`), ideates with them over the result sets, and overlays the agreed results into their template (`get_user_template`) with its own document tooling.

`list_available_reports(event_types, report_date)` is the inventory of those saved plans, scoped to plans built on or after `report_date` (default today) — which symbols have real-time research ready and whether each is `fresh` (the report `get_latest_report` returns is current) or has a newer event since — so the agent can go from `list_realtime_events` (an event published) to a fresh report without guessing, or skip the events step and list what is available outright. For "pull the most relevant reports today" the events are the filter and the plans are the availability check, in that order: pull the material types (`transcript_update`, `8k_release`, `ir_publication`, `eps_release`, `financials_release`) and the tape (`biggest_mover`, `biggest_loser`), read the content, confirm significance against intraday price action (`detect_intraday_outlier_jumps`), match the survivors to plans with `list_available_reports(event_types=[...])`, and pull only those with `get_latest_report`. `situate` surfaces this as a suggestion on every market-wide plan, carrying `report_date` when the 12h realtime window opened on an earlier UTC date. Only an explicit ask for the pipeline's own report rebuilt around named items makes it a **custom** report — `user_override=true` plus the shaping lists (`financial_items`, `ratios`, `as_reported_financial_items`, `revenue_segment`, `technical_analysis_items`, `estimate_items`, `institutional_ownership` CIKs, `include_as_report_financials` / `as_reported_periods`) — which writes the same note steered toward those items (a few minutes) and, like a standard call, replaces the symbol's report. The backend rejects shaping lists without the switch (422), so the tool sets it whenever a shaping field is non-empty. Vocabularies come from `list_options`: `financial_items`, `financial_ratios`, `technical_indicators`, and the ticker-scoped `as_reported_items` / `revenue_segments` and the `q`-scoped `institutional_managers` (returns CIKs). Event context is server-owned — the request carries no thesis, change-summary, `include_*`, or price-date fields.

## Code layout

```
server.py            entrypoint: imports the tools package, adds /health, runs the transport
core.py              the FastMCP instance, server instructions and `_send` (backend forwarding)
client.py            shared httpx client + inbound-bearer forwarding
auth_verifier.py     OAuth resource-server token validation (RS256 via the backend JWKS)
instructions.json    server instructions (non-code copy)
workflows/<name>/    multistep procedures served by get_workflow (workflow.md + appendices)
tools/
  realtime_events.py     situate, list_realtime_events, company snapshot, event ontology
  workflows.py           get_workflow + one MCP prompt per workflows/<name>/ folder
  event_subscriptions.py stream_events, stream_quotes, register / stream / delete_event_subscription (SSE bounded reads)
  pdf_reports.py         get_latest_report, list_available_reports, generate_*, download_pdf_from_url, PDF templates
  data_exploration.py    company_financials, company_s1 / list_s1_sections, explore_data_*, signed drilldowns, trace_data_sources, document sections, saved queries
  utility.py             get_task_status, list_options, list_sub_industries, onboard_symbol, billing
  market_data.py         technical indicators + multi-symbol snapshot, intraday outliers, after-hours bars, earnings calendar + move prediction, market status
  institutional_ownership.py  13F position changes, ownership by manager type, portfolio allocation
  sector_performance.py       sector price returns (median / market-cap-weighted), sector share volume by market-cap bucket, sector TTM valuation quartiles, sector analyst rating actions, sector forward consensus growth
  macro.py                    FRED macro signals and derived regimes by pillar, FRED series lookup and history
  company_data_updates.py     earnings history, analyst estimates, rating actions / summary, insider transactions / activity
  data_feeds.py          download_dataset (versioned daily feed files), user datasets (draft / save / list / delete)
  strategies.py          portfolio optimization, stock picks, strategy track records
  scheduling.py          schedule / list / delete scheduled tasks
  feature_requests.py    submit_feature_request (user enhancement requests)
tests/               offline pytest suite (see Tests); run in the Dockerfile's test stage
```

Each module does `from core import mcp, _send` and registers with `@mcp.tool(...)`;
importing `tools` registers everything. `tools/__init__.py` fixes the import order,
which is the order tools are advertised to clients (situate first).

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set API_BASE_URL, MCP_HOST, MCP_PORT
set -a && source .env && set +a
python server.py              # serves streamable-http on http://MCP_HOST:MCP_PORT/mcp
```

## Auth

The server is an **OAuth 2.0 Resource Server** and **stateless** (load-balancer
friendly), so auth rides each call. It holds **no credentials and no signing
secret** — it validates the inbound bearer token and forwards it to the backend,
which enforces scope, plan, and quota.

When the backend answers **429**, every tool hands the agent a structured error
(built in `core._send`) instead of a generic failure: `detail` (the backend's body,
e.g. the reset time and upgrade path), `retry_after` (the `Retry-After` header),
`limit` and `next_step`. A detail that mentions the quota is `limit: "plan_quota"`:
the agent is told not to retry, to tell the user and to offer `upgrade_plan`.
Anything else is `limit: "rate_limit"` (per-minute): retry after `Retry-After`.

### How it works

Sign-in is a standard browser **authorization-code + PKCE** flow, run by your MCP
client (e.g. Claude) against the Flexreport Finance backend, which is the **Authorization
Server**. Register or sign in with an email + password, or use **Google
Sign-In** — you never paste or type a token:

1. On a request without a valid token the server returns `401` with a
   `WWW-Authenticate` challenge and serves Protected Resource Metadata at
   `/.well-known/oauth-protected-resource`, pointing the client at the backend AS.
2. The client opens your browser; you sign in / consent and it receives an RS256
   access token issued by the backend.
3. The server validates that token on **every** call — signature via the
   backend's **JWKS** (RS256 public key) plus `aud`, `iss`, and `exp` — then
   forwards it to the backend. Invalid or expired → a clean `401` and the client
   re-runs the flow.

The server never sees your password and never holds the signing key — it stays a
credential-free proxy. Only valid RS256 OAuth tokens are accepted; there is no
password or static-JWT fallback.

### Config (env)

| Var | Default | Purpose |
|---|---|---|
| `OAUTH_ISSUER` | `https://app.flexreportfinapi.com` | Expected token `iss` + advertised authorization server. **Must match the backend's `iss`** — prod uses the root domain `https://flexreportfinapi.com`. |
| `OAUTH_AUDIENCE` | = `OAUTH_ISSUER` | Expected token `aud`. Set both sides to the canonical MCP URL for true audience binding. |
| `OAUTH_JWKS_URL` | `{issuer}/.well-known/jwks.json` | Where public keys are fetched (decoupled from issuer for container networking). |
| `MCP_RESOURCE_URL` | `https://mcp.flexreportfinapi.com/mcp` | This server's canonical resource identifier (the PRM `resource`). |

### Static header

Configure `Authorization: Bearer <OAuth access token>` in your MCP client and the
server validates and forwards it like any other call — useful for testing with a
token minted elsewhere. Nothing is stored at rest; tokens are forwarded per-call.

## Wire into an MCP client

`.mcp.json` (Claude Code):

```json
{
  "mcpServers": {
    "flexreport": {
      "type": "http",
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer <YOUR_OAUTH_ACCESS_TOKEN>" }
    }
  }
}
```

## Verify with MCP Inspector

```bash
npx @modelcontextprotocol/inspector
# Connect to http://localhost:8000/mcp with header Authorization: Bearer <OAuth access token>
# Confirm the tools list loads (46 tools), then exercise:
#   list_realtime_events("eps_update")        -> events (or [])
#   get_latest_report(["AAPL"])               -> rendering task_id, cached PDF url, or missing  [named-ticker report; max 100 symbols]
#   list_available_reports(["eps_release"])   -> plans built today with `fresh` flags (or []); report_date="YYYY-MM-DD" widens
#   explore_data_catalogue("MU EPS growth last 8 quarters")  -> task_id  [default exploratory route]
#   get_task_status(task_id)                  -> eventually SUCCESS
# Negative: connect with no/invalid token     -> 401 + WWW-Authenticate challenge
```

## Tests

`tests/` runs offline: backend calls are faked with `httpx.MockTransport`, and CI runs
the suite with `--network none`. It checks that every tool module imports and registers,
that tool names are unique and annotated, that the server instructions and workflow
documents name only tools and workflows that exist, the `_send` / `_ok` plumbing, and
the OAuth gate on `/mcp`.

```bash
docker build --target test -t flexreport-mcp:test .
docker run --rm --network none flexreport-mcp:test
```

Or locally: `pip install -r requirements.txt -r requirements-dev.txt && python -m pytest`.

The Dockerfile's `test` stage is the runtime image plus pytest and `tests/`; it is never
pushed. CI (`.github/workflows/docker.yml`) runs it on every pull request and push to
master, and a failure stops the job before the image is pushed or deployed.

## Deploy

Build the image and run it as its own container (e.g. a separate ECS service with
its own task definition), independent of the API and Celery workers. Set
`API_BASE_URL` to the deployed backend URL.

```bash
docker build -t flexreport-mcp .
docker run -p 8000:8000 -e API_BASE_URL=https://flexreportfinapi.com flexreport-mcp
```

## Privacy

Flexreport Finance's privacy policy — what's collected, retention windows, and the
third parties involved — is published at
[app.flexreportfinapi.com/privacy](https://app.flexreportfinapi.com/privacy)
(source: [PRIVACY.md](PRIVACY.md)).
