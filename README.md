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

95 tools in these groups. The full reference, with each tool's backend endpoint and behaviour, is in [docs/TOOLS.md](docs/TOOLS.md).

- Situate & real-time events (`tools/realtime_events.py`)
- Workflows (`tools/workflows.py`, `workflows/`)
- Event streaming (`tools/event_subscriptions.py`)
- Reports & PDF templates (`tools/pdf_reports.py`)
- Data exploration, citations & saved queries (`tools/data_exploration.py`)
- Market data (`tools/market_data.py`)
- Institutional ownership (`tools/institutional_ownership.py`)
- Investor-relations documents (`tools/ir_documents.py`)
- Earnings season (`tools/earnings_season.py`)
- Sector performance (`tools/sector_performance.py`)
- Macro (`tools/macro.py`)
- Earnings, estimates, analyst ratings & insiders (`tools/company_data_updates.py`)
- Data feeds (`tools/data_feeds.py`)
- Portfolios & strategies (`tools/strategies.py`)
- Scheduling (`tools/scheduling.py`)
- Utility & billing (`tools/utility.py`)
- Feature requests (`tools/feature_requests.py`)

`tools/list` is lean by default: it leaves out each tool's `outputSchema` and pydantic's auto-generated `title` keys. Results still carry `structuredContent`. Connect to `/mcp?schemas=full` to get the full schemas.

Each tool description says what the tool does, when to call it and its limits. How to read a result, and which call comes next, rides on the result itself: tools registered with `@guide(...)` (in `core.py`) append a short reading guide as one extra text block, leaving `structuredContent` unchanged.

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
  utility.py             get_task_status, list_options, list_sub_industries, onboard_symbol, plan usage, billing
  market_data.py         technical indicators + multi-symbol snapshot, intraday outliers, after-hours bars, earnings calendar + move prediction, market status
  institutional_ownership.py  13F position changes, ownership by manager type, portfolio allocation
  sector_performance.py       sector price returns (median / market-cap-weighted), sector share volume by market-cap bucket, sector TTM valuation quartiles, sector analyst rating actions, sector forward consensus growth
  macro.py                    FRED macro signals and derived regimes by pillar, FRED series lookup and history
  company_data_updates.py     earnings history, analyst estimates, rating actions / summary, Flexreport rating changes, insider transactions / activity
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
