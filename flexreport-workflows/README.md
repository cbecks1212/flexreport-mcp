# Flexreport Workflows

Repeatable research procedures built on top of the Flexreport Finance MCP server. The MCP server supplies the tools; this plugin supplies the order, the loops, and the decision rules for chaining them.

The first workflow is a dynamic, multistep **stock screener** for finding new opportunities. It starts from either live events crossing the wire or an ad-hoc brief, builds a candidate pool from the set-level tools, narrows the candidates cheaply, researches the survivors one symbol at a time (in parallel), and returns a ranked list of Pursue / Watch / Pass cards that each say what happened, why it matters, and what comes next.

## Components

| Component | Path | What it does |
|---|---|---|
| Skill `stock-screener` | `skills/stock-screener/SKILL.md` | The funnel: source → triage → research → rank → output, in live and ad-hoc modes, plus the live stream loop. Invoke it with `/flexreport-workflows:stock-screener`, or let Claude pick it up from asks like "pitch me new ideas in industrials" or "is anything on the wire worth a look?" |
| Triage rules | `skills/stock-screener/references/triage.md` | Keep/drop rules per event type (movers, earnings, filings, analyst, 13F, insider, strategy) and for ad-hoc pools (cohort, snapshot, picks). |
| Agent `screener-worker` | `agents/screener-worker.md` | Researches one symbol (anchor with situate → follow the catalyst → corroborate → Flexreport research) and returns a fixed-format card. The skill dispatches one per survivor. |
| MCP server | `.mcp.json` | The hosted Flexreport Finance server (`https://mcp.flexreportfinapi.com/mcp`). Sign-in is OAuth in the browser; there are no tokens to configure. |

## Install

```bash
# from a clone of this repository
claude plugin marketplace add ./flexreport-workflows
claude plugin install flexreport-workflows@flexreport-finance
```

Or, for a single session while developing: `claude --plugin-dir ./flexreport-workflows`.

If you already connected Flexreport Finance as an MCP server, Claude Code keeps your connection and skips the plugin's copy, since both point at the same URL. The tools are not duplicated.

## Usage

```
/flexreport-workflows:stock-screener small-cap software with revenue growth over 20% and positive EPS
/flexreport-workflows:stock-screener what on the wire today is worth a closer look?
/flexreport-workflows:stock-screener {"event_type": "biggest_mover", "symbol": "INCY", ...}
/flexreport-workflows:stock-screener watch the stream for new longs
```

## Limits to know

- The screen is built from synchronous, set-level tools (the earnings-season cohort, the technical snapshot, realtime events and strategy picks), then narrowed per name. It does not use `screen_stocks`. `explore_data_catalogue` (20 calls an hour) is used only for criteria nothing else can test.
- The realtime cache keeps events for 12 hours. An empty list means a cold cache, not a quiet market.
- Coverage is US and LSE listings. The skill flags names outside the universe instead of falling back to the web.
