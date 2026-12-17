"""PDF report tools: latest-report pulls, plan inventory, on-demand notes, research reports, PDF templates."""

import base64
from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import guide, mcp, _send, _ok, compact_output
from schemas.pdf_reports import (
    CachedReportsResult,
    DeleteTemplateResult,
    DownloadedPdf,
    ReportPlansResult,
    StockReportResult,
    TaskDispatch,
    TemplateTask,
    UserTemplateRecord,
)


# The fields that shape a CUSTOM company report — Report.OVERRIDE_FIELDS on the backend.
# Setting any of them steers /create-full-report's note toward those items, and the
# backend rejects them (422) unless `user_override` is also true.
_REPORT_SHAPING_FIELDS = (
    "financial_items", "as_reported_financial_items", "ratios", "revenue_segment",
    "technical_analysis_items", "estimate_items", "institutional_ownership",
    "include_as_report_financials", "as_reported_periods",
)


@mcp.tool(annotations=ToolAnnotations(title="Generate Stock Report", readOnlyHint=False, destructiveHint=True, openWorldHint=False))
@guide("""
    On SUCCESS the task result is the note's saved plan, NOT the PDF: call get_latest_report([ticker]) for the document (it comes back `stale: false`). With a `report_plan` subscription open, the ticker's frame says the same without polling.

    Bespoke route for "a report on X covering Y": (1) EXPLORE the named items (list_saved_queries first, then explore_data_catalogue, after situate when event-driven); (2) IDEATE with the user over the result sets; (3) OVERLAY the agreed results into their template (get_user_template returns the markup; none saved -> offer draft_user_template). Faster, iterative, and the user sees the data first.

    CHOOSING CUSTOM SHAPING FIELDS FROM THE ONTOLOGY (do not guess): read situate(symbols=[ticker]) for the latest web node, then get_event_ontology(event_type=node.type), and derive from the card's family and `informs`:
      earnings family          -> financial_items + estimate_items; add include_as_report_financials when the user wants the filed statement
      institutional_ownership  -> institutional_ownership CIKs from the node's fetch.cik (a 13F node is FILER-scoped)
      market_movement / news   -> technical_analysis_items (validate names via list_options)
      analyst_activity         -> estimate_items + ratios
    Omit anything the ontology gives no reason for. The tool sets user_override whenever a shaping field is non-empty (the backend 422s shaping fields without it).
""")
async def generate_report_for_stock(
    ctx: Context,
    ticker: Annotated[str, Field(description="The ONE ticker to write a new note for, e.g. \"SNOW\".")],
    user_override: Annotated[
        bool,
        Field(description="CUSTOM mode switch (steer the note toward the shaping fields; it still replaces the "
                          "symbol's report). Set automatically "
                          "whenever any shaping field is non-empty."),
    ] = False,
    financial_items: Annotated[
        Optional[list[str]],
        Field(description="Standardized EDGAR line items (\"revenue\", \"operatingIncome\") "
                          "from list_options(\"financial_items\")."),
    ] = None,
    as_reported_financial_items: Annotated[
        Optional[list[str]],
        Field(description="The filer's OWN tagged XBRL concepts (\"us-gaap_RevenueFromContractWithCustomer...\", "
                          "or a company extension such as \"snow_...\") from "
                          "list_options(\"as_reported_items\", ticker=...)."),
    ] = None,
    ratios: Annotated[
        Optional[list[str]],
        Field(description="EDGAR ratios (\"grossProfitMargin\") from list_options(\"financial_ratios\")."),
    ] = None,
    revenue_segment: Annotated[
        Optional[list[str]],
        Field(description="The filer's revenue segments (\"Product revenue\") from "
                          "list_options(\"revenue_segments\", ticker=...)."),
    ] = None,
    technical_analysis_items: Annotated[
        Optional[list[str]],
        Field(description="Indicators to chart (\"rsi\", \"macd\") from list_options(\"technical_indicators\")."),
    ] = None,
    estimate_items: Annotated[
        Optional[list[str]],
        Field(description="Estimate line items to compare against actuals."),
    ] = None,
    institutional_ownership: Annotated[
        Optional[list[str]],
        Field(description="Managers to feature, by SEC CIK (any width; the backend pads to 10 digits). Get them "
                          "from list_options(\"institutional_managers\", q=\"berkshire\") -> {cik, name, category, "
                          "current_portfolio_value}; pass the `cik` values, never names."),
    ] = None,
    include_as_report_financials: Annotated[
        bool,
        Field(description="Add an AS-REPORTED statement section built from the SEC filing itself: every figure a "
                          "tagged XBRL fact deep-linked to its location in the filed document (distinct from the "
                          "standardized tables, whose derived figures no filer states). Line items come from "
                          "`as_reported_financial_items` when given, else are chosen to match the narrative."),
    ] = False,
    as_reported_periods: Annotated[
        Optional[list[str]],
        Field(description="Window(s) the as-reported section shows: \"quarter\" (discrete three months, the "
                          "default), \"ytd\" (cumulative), \"annual\" (fiscal year, from the 10-K). Several render "
                          "as adjacent columns. Not cosmetic: a filing states the same concept over more than one "
                          "window at the SAME period end, so the basis must be explicit."),
    ] = None,
) -> StockReportResult:
    """Write a NEW research note for ONE ticker (a few minutes); never the first call. The note replaces the symbol's report: later get_latest_report calls return it, and `report_plan` subscribers are notified.

    STANDARD (ticker only): only after get_latest_report returned the ticker `stale` (with no newer report on the way) or `missing`, and the user wants to wait; tell them it takes a few minutes. If `latest_event_at` is minutes old, that event's report is probably still being written: wait instead. Never fan it out across a list.

    CUSTOM (`user_override` plus shaping fields: line items, ratios, segments, indicators, estimates, holder CIKs): the same note steered toward named items, only when the user explicitly wants the Flexreport note written around them. Bespoke asks usually go through explore_data_catalogue and the user's template instead. Look each shaping value up with list_options; never guess. Event context is server-owned.

    For open-ended or multi-company questions use generate_research_report. Asynchronous: returns {TICKER: {task_id, status}}; poll get_task_status. The result carries a `guide`.
    """
    shaping: dict[str, Any] = {
        "financial_items": financial_items,
        "as_reported_financial_items": as_reported_financial_items,
        "ratios": ratios,
        "revenue_segment": revenue_segment,
        "technical_analysis_items": technical_analysis_items,
        "estimate_items": estimate_items,
        "institutional_ownership": institutional_ownership,
        "include_as_report_financials": include_as_report_financials,
        "as_reported_periods": as_reported_periods,
    }
    assert set(shaping) == set(_REPORT_SHAPING_FIELDS)
    payload: dict[str, Any] = {"ticker": ticker}
    # Only non-empty fields travel: the backend defaults every list to [] and every flag
    # to false, and treats a set field as "custom". Any shaped request carries the
    # switch so it is never rejected with a 422 nor quietly served the standard plan.
    payload.update({k: v for k, v in shaping.items() if v})
    if user_override or len(payload) > 1:
        payload["user_override"] = True
    return _ok(await _send(
        ctx, "POST", "/create-full-report", json=payload
    ))


@mcp.tool(annotations=ToolAnnotations(title="Generate Research Report", readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def generate_research_report(
    ctx: Context,
    query: Annotated[
        str,
        Field(description="The research question in natural language, e.g. \"high-growth semis with rising estimates\"."),
    ],
    delivery: Annotated[str, Field(description="Delivery channel for the finished report, e.g. \"email\" or \"dashboard\".")] = "email",
) -> TaskDispatch:
    """Answer an OPEN-ENDED or THEMATIC research QUESTION (extensible, multi-section).

    ===> THE RIGHT TOOL when the user's intent is a QUESTION rather than a request for an
    existing report — an exploratory or thesis-style ask about a ticker, or a market-wide
    theme not tied to one company (e.g. "Are large caps driving earnings season?",
    "What's the bull/bear case on NVDA?", "high-growth semis with rising estimates").
    For a plain "get me the latest report/research on <ticker>", use `get_latest_report`
    instead. This is the slow, professional DEEP-DIVE — reach for it only when the user
    EXPLICITLY asks for a full writeup, not for an ordinary exploratory question.

    If the user only wants to EXPLORE the data or "use Flexreport to explore...", do NOT
    start here — call `explore_data_catalogue` first (interactive charts/tables, usually a
    few minutes rather than ~10-12) and
    reach for THIS deep-dive only later, once the user has reviewed the exploration and
    EXPLICITLY asks for the full report. Never run both for the same question at once.

    Rate-limited to 20/hour per user server-side.

    Asynchronous: returns {"task_id": "...", "status": "PENDING"}. Poll with
    `get_task_status` until SUCCESS, then read its `result`.
    """
    return _ok(await _send(
        ctx, "POST", "/generate-research-report",
        json={"query": query, "delivery": delivery},
    ))


# Structured since the backend dropped the inline base64 PDF (2026-11-02): a result is now
# ~350 characters per symbol (link + freshness), where the base64 was 118K-744K and five
# symbols came to 2.2M characters, so the payload no longer needs the unstructured path.
@mcp.tool(annotations=ToolAnnotations(title="Get Latest Cached Reports", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    Read each symbol's flag before handing anything over:
      stale: false   -> the PDF reflects the symbol's latest event. Serve it.
      stale: true    -> an event landed after this PDF (`latest_event_at` says when). If minutes ago, its report is probably still being written: say so and fetch again in a few minutes (or wait for its `report_plan` frame). Otherwise hand over the PDF with that caveat and offer generate_report_for_stock(ticker) (a few minutes). Never fan it out across a list unasked.
      stale: null    -> freshness cannot be judged: serve the PDF and quote `generated_at` / `age_hours`.
      in `missing`   -> no report yet: generate_report_for_stock(ticker) writes the first one (say so before starting), or onboard_symbol if the ticker is not covered.
    `stale_symbols` lists the stale hits; `rendering` is always empty (kept for older clients). `template` is "user" when the PDF is the caller's copy in their saved template.
    Reading the PDF: download the link (HTTP fetch, or curl -o <SYMBOL>.pdf "<url>") and quote the report from what you read, not from this metadata. A client that cannot fetch a URL but can run code: download_pdf_from_url(url) returns the PDF as base64.
""")
async def get_latest_report(
    ctx: Context,
    symbols: Annotated[
        list[str],
        Field(description="One or many tickers, e.g. [\"SNOW\", \"AAPL\"]; uppercased and de-duplicated "
                          "server-side, at most 100 after dedupe (413 above that)."),
    ],
) -> CachedReportsResult:
    """THE DEFAULT for "the report", "the latest research", "analysis" or "the PDF" on named tickers (one or many, up to 100 per call). Fetch-only and fast: every material event writes the symbol's report as it happens, so this returns each symbol's latest PDF in seconds with how current it is. Always call it before generate_report_for_stock.

    Each symbol comes back in `result` (a presigned `url` valid ~6 hours, `generated_at`, `age_hours`, `latest_event_at`, `stale`, `template`) or in `missing`. The PDF is behind `url`: hand the link to the user, or download it to read the report yourself; call again for a fresh link, never edit one.

    Open-ended or exploratory questions go to explore_data_catalogue; a full deep dive only on explicit request to generate_research_report. To see which symbols have a current report before pulling anything, use list_available_reports. 500/hour. Requires sign-in. The result carries a `guide` to the `stale` flag.
    """
    return _ok(await _send(
        ctx, "POST", "/get-cached-reports", json=symbols
    ))


@mcp.tool(annotations=ToolAnnotations(title="List Available Report Plans", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    Returns {"plans": [{"symbol", "event_type", "planned_at" (when the plan was built), "queued_at" (the event it was built from), "fresh", "source" (redis = built within 3 days, s3 = older durable copy)}, ...]}, newest first.
    fresh: false -> its own report may still be in progress (minutes); otherwise get_latest_report returns the older PDF flagged stale and generate_report_for_stock writes a new note in a few minutes. An event in the 12h cache with no plan here means the plan is still being built: check again in a minute.

    PICKING THE MOST PERTINENT PLANS ("pull the most relevant reports today"): rank by the EVENT, not the plan.
      a) FILTER on what published: list_realtime_events for the material types (transcript_update, 8k_release, ir_publication, eps_release / eps_update, financials_release) and the tape (biggest_mover, biggest_loser). A symbol on both lists is the strongest candidate.
      b) ANALYZE the content: keep the events that change something (get_event_ontology says what each type means).
      c) CONFIRM with intraday price action: detect_intraday_outlier_jumps (get_aftermarket_data after the close).
      d) MATCH to plans: call this with event_types=[...], preferring `fresh: true`; `queued_at` should be the event you read.
      e) PULL the few winners with get_latest_report, saying which are fresh or stale.
""")
async def list_available_reports(
    ctx: Context,
    event_types: Annotated[
        Optional[list[str]],
        Field(description="Plan-earning event types to list: eps_update, eps_release, 8k_release, "
                          "financials_release, ir_publication, transcript_update, biggest_mover, "
                          "biggest_loser, company_update. Any other type is a 422. Omit for every type."),
    ] = None,
    report_date: Annotated[
        Optional[str],
        Field(description="Lower bound on when the plan was built, YYYY-MM-DD (default today). Earlier dates "
                          "widen the window and cost more; plans stay listed for 7 days. A malformed date "
                          "is a 422."),
    ] = None,
) -> ReportPlansResult:
    """The inventory of saved report plans: which symbols have real-time research that get_latest_report can hand over now, and whether each is current. A plan is saved when a material event publishes for a symbol (earnings, 8-K, 10-Q/10-K, IR deck, transcript) and nightly for company_update. It builds nothing.

    Each plan carries `event_type`, `planned_at`, `queued_at` and `fresh` (true = the report get_latest_report returns is current; false = a newer event landed since). `report_date` (YYYY-MM-DD) defaults to TODAY and plans stay listed 7 days: an empty list means nothing was planned in the window, so widen `report_date` before concluding a symbol has no research. Filter with `event_types`.

    Use it between list_realtime_events (what just published) and get_latest_report (pull it), or alone for today's research. It is an inventory, not a ranking. Synchronous, 500/hour. Requires sign-in. The result carries a `guide` to picking the most pertinent plans.
    """
    body: dict[str, Any] = {}
    if event_types:
        body["event_types"] = event_types
    if report_date:
        body["report_date"] = report_date
    plans = _ok(await _send(ctx, "POST", "/list-available-reports", json=body))
    return ReportPlansResult(plans=plans)


@mcp.tool(
    annotations=ToolAnnotations(title="Download Report PDF", readOnlyHint=True, destructiveHint=False, openWorldHint=True),
    # structured_output=False: results can be very large (base64 PDFs, task results
    # like the 127 MB one behind the 2026-09-10 OOM), and structured output would
    # send them twice (text + structuredContent). The model is still the documented shape.
    structured_output=False,
)
@compact_output
async def download_pdf_from_url(
    ctx: Context,
    url: Annotated[
        str,
        Field(description="Presigned S3 link, e.g. get_latest_report's `url`. The host must end in "
                          "\"amazonaws.com\" and contain \"s3\" (anything else is a 400)."),
    ],
    file_name: Annotated[str, Field(description="Download filename to label the document, e.g. \"AAPL.pdf\".")],
) -> DownloadedPdf:
    """Fetch a presigned S3 PDF URL server-side and return the document as base64.

    The FALLBACK for reading a report: `get_latest_report` returns only a presigned
    `url`, and fetching that link yourself (an HTTP / web fetch) is the normal way to
    read the PDF. Use this only when your client cannot reach the link but can run code
    to decode base64 — the result is large (~120K characters for a 5-page note, ~750K
    for a 20-page report with charts) and is no use to a model that cannot decode it.
    The backend fetches the URL for you and streams the PDF back. Only S3 URLs are
    accepted: the host must end in "amazonaws.com" and contain "s3"; any other host is
    rejected with a 400 (SSRF guard).

    Returns {"file_name": ..., "media_type": "application/pdf", "report": "<base64 pdf>"}
    — decode `report` to read, render, or save the PDF.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    # raw=True: bytes on success, _send's error dict otherwise (raised by _ok)
    pdf = _ok(await _send(
        ctx, "POST", "/download-pdf-from-url",
        json={"url": url, "file_name": file_name}, raw=True,
    ))
    return DownloadedPdf(
        file_name=file_name,
        media_type="application/pdf",
        report=base64.b64encode(pdf).decode("ascii"),
    )


_TemplateType = Literal["add_on", "bespoke"]


@mcp.tool(annotations=ToolAnnotations(title="Draft PDF Template Previews", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
@guide("""
    The finished result is {"draft_id", "variants": [{"variant_id", "name", "rationale", "preview_urls": [...], "preview_pages"}], "expires_in_seconds", "next_step", "warnings"} (or {"error", "warnings"} when the draft failed). Show the user EVERY variant's preview images (inline where the client can, otherwise the links) with its name and rationale, side by side. `preview_urls` are time-limited presigned PNG links, one per page.
    Read `warnings`: a treatment that "changed too much" was dropped, and an empty variant list means no usable adaptation survived: revise the template rather than retrying it unchanged. Add `break-inside: avoid` to a panel that must not split across pages. Later changes go through update_user_template.
""")
async def draft_user_template(
    ctx: Context,
    template: Annotated[
        str,
        Field(description="The template as a complete HTML page in the intended style (max 200 KB; markdown is "
                          "a 422). Its sample content is discarded at save — only structure and styling are kept."),
    ],
    template_type: Annotated[
        _TemplateType,
        Field(description="\"add_on\" restyles ONE section of the standard report and keeps the rest; "
                          "\"bespoke\" drives the whole document."),
    ],
    anchor: Annotated[
        Optional[str],
        Field(description="REQUIRED for add_on: the section it applies to, matched as a substring against the "
                          "document's block keys (e.g. \"technical\", \"financials\", \"ownership\"). Omit for bespoke."),
    ] = None,
) -> TemplateTask:
    """Step 1 of 2 for the user's own PDF format: compiles their HTML page into a blueprint under several treatments and renders each as PNG previews of a specimen document (one of every content kind), so they approve it by looking. Nothing is stored: the draft lives 24 hours. Step 2 is save_user_template(draft_id, variant_id) with the variant the user chose; never save a treatment they have not seen.

    `template_type`: "add_on" restyles one block inside the standard report (previewed at its 360pt column width; wider content is clipped), "bespoke" drives the whole document. Rules (a 422 lists violations): HTML only, max 200 KB; full CSS works; images only as data: URIs; external stylesheets, fonts and scripts are stripped.

    Asynchronous (minutes): returns a task_id; poll get_task_status. 30/min. Requires sign-in. The result carries a `guide`.
    """
    if not (template or "").strip():
        raise ToolError("template is required — the HTML to preview.")
    if template_type == "add_on" and not (anchor or "").strip():
        raise ToolError("anchor is required for an add_on template — the section it applies to (e.g. 'technical').")
    return _ok(await _send(
        ctx, "POST", "/draft-user-template",
        json={
            "template": template,
            "template_type": template_type,
            "template_format": "html",
            "anchor": anchor,
        },
    ))


@mcp.tool(annotations=ToolAnnotations(title="Save PDF Template", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
@guide("""
    The finished result is {"status": "SAVED", "template_type", "anchor", "bytes", "patterns": [content kinds the design styles], "tones": {positive | negative | neutral | accent: css class}, "warnings"}. Tell the user which content kinds their design styles. A warning "keeping the previously compiled blueprint" means the new compile was rejected and the previous blueprint stays in force (the markup itself is saved). Validation failures are a 422 with `detail.errors`. An add_on saved by the direct path still gets an unreviewed harmonise pass. When you compose a PDF yourself from Flexreport data, get_user_template returns the markup to lay it out in.
""")
async def save_user_template(
    ctx: Context,
    draft_id: Annotated[
        Optional[str],
        Field(description="Signed-off path: the draft_id from draft_user_template's finished task. Pass with variant_id."),
    ] = None,
    variant_id: Annotated[
        Optional[str],
        Field(description="Signed-off path: the variant_id the user chose from the previews. Pass with draft_id."),
    ] = None,
    template: Annotated[
        Optional[str],
        Field(description="Direct path only: the HTML template (markdown is a 422). Omit on the signed-off path — "
                          "the draft supplies it."),
    ] = None,
    template_type: Annotated[
        Optional[_TemplateType],
        Field(description="Direct path only (required there): \"add_on\" or \"bespoke\"."),
    ] = None,
    anchor: Annotated[
        Optional[str],
        Field(description="Direct path, add_on only (required there): the section it applies to, e.g. \"technical\"."),
    ] = None,
) -> TemplateTask:
    """Step 2 of 2: save the user's PDF format, applied from then on to every report rendered for them (event-time reports get a copy in their template, which get_latest_report serves as `template: "user"`, as do scheduled reports).

    Normal path: `draft_id` plus the `variant_id` the user chose from draft_user_template's previews; the exact treatment they saw is stored (404 = draft expired after 24h: draft again). Direct path, only when the user explicitly skips previews: `template` + `template_type` (+ `anchor` for an add_on); HTML only.

    One template per user: saving REPLACES the previous one with no history. Check get_user_template and confirm before overwriting; later changes go through update_user_template. Asynchronous: returns a task_id; poll get_task_status. 100/min. Requires sign-in. The result carries a `guide`.
    """
    if (draft_id is None) != (variant_id is None):
        raise ToolError("draft_id and variant_id go together — pass both (from draft_user_template) or neither.")
    if draft_id is None:
        if not (template or "").strip():
            raise ToolError("Nothing to save — pass draft_id + variant_id for a reviewed draft, or the template text itself.")
        if template_type is None:
            raise ToolError("template_type is required ('add_on' or 'bespoke') when saving a template directly.")
        if template_type == "add_on" and not (anchor or "").strip():
            raise ToolError("anchor is required for an add_on template — the section it applies to (e.g. 'technical').")

    # The backend body model requires `template` and `template_type` even on the
    # sign-off path, where the draft supplies both and overrides whatever is sent —
    # so send neutral fillers there rather than making the agent resend the markup.
    payload: dict[str, Any] = {
        "template": template or "",
        "template_type": template_type or "add_on",
        "template_format": "html",
        "anchor": anchor,
    }
    if draft_id is not None:
        payload["draft_id"] = draft_id
        payload["variant_id"] = str(variant_id)
    return _ok(await _send(ctx, "POST", "/save-user-template", json=payload))


@mcp.tool(annotations=ToolAnnotations(title="Update Saved PDF Template", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
async def update_user_template(
    ctx: Context,
    template: Annotated[
        Optional[str],
        Field(description="New HTML template without previews (markdown is a 422). Omit to keep the stored one."),
    ] = None,
    template_type: Annotated[
        Optional[_TemplateType],
        Field(description="New type, \"add_on\" or \"bespoke\". Omit to keep the stored one."),
    ] = None,
    anchor: Annotated[
        Optional[str],
        Field(description="New add_on section, e.g. \"technical\". Omit to keep the stored one."),
    ] = None,
    draft_id: Annotated[
        Optional[str],
        Field(description="Visual change: the draft_id from draft_user_template's finished task. Pass with variant_id."),
    ] = None,
    variant_id: Annotated[
        Optional[str],
        Field(description="Visual change: the variant_id the user chose from the previews. Pass with draft_id."),
    ] = None,
) -> TemplateTask:
    """Change your saved PDF template — any field, or none to recompile it as stored.

    Complements `draft_user_template` (preview), `save_user_template` (create) and
    `delete_user_template` (remove). Every argument is optional; a field you omit
    keeps its stored value, and the result is compiled into a blueprint again:
      - a VISUAL change: draft the new page with `draft_user_template`, show the
        previews, then pass the chosen `draft_id` + `variant_id` here (both or
        neither);
      - a change without previews: pass `template`, `template_type` and/or
        `anchor` directly (HTML only — markdown is rejected with a 422);
      - NO arguments: recompiles the stored template with the current compiler —
        how a saved design picks up an improved compile without resubmitting it.

    Async: returns {"task_id", "status": "PENDING", "changed": [the fields that
    were updated], "next_step"} — poll `get_task_status` for {"status": "SAVED",
    "patterns", "tones", "warnings"}. A 404 means nothing is saved yet (use
    `save_user_template` first); a 422 lists validation errors in `detail.errors`.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    if (draft_id is None) != (variant_id is None):
        raise ToolError("draft_id and variant_id go together — pass both (from draft_user_template) or neither.")
    body: dict[str, Any] = {}
    if template is not None:
        body["template"] = template
        body["template_format"] = "html"
    if template_type is not None:
        body["template_type"] = template_type
    if anchor is not None:
        body["anchor"] = anchor
    if draft_id is not None:
        body["draft_id"] = draft_id
        body["variant_id"] = str(variant_id)
    return _ok(await _send(ctx, "PUT", "/update-user-template", json=body))


@mcp.tool(annotations=ToolAnnotations(title="Get Saved PDF Template", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_user_template(ctx: Context) -> UserTemplateRecord:
    """Return the PDF template this user has saved, or a 404 if they have none.

    Call it to answer "what format am I on?", BEFORE `save_user_template` when a
    template may already exist (saving replaces it without history, so the user
    should know what they are overwriting), and whenever you are about to compose
    a PDF yourself from Flexreport data: lay the content out in this markup so the
    document matches the user's format. A 404 there is the cue to offer drafting
    one (`draft_user_template` -> previews -> `save_user_template`).

    Returns {"template_type", "template_format", "anchor", "template", "created_at",
    "updated_at"}. `template` is the sanitized markup as submitted (up to 200 KB) —
    the compiled blueprint the backend renders from is not returned. To change the
    format, draft again and pass the chosen variant to `update_user_template`
    rather than editing this text blind.

    An HTTP 404 means no template is saved — the standard layouts are in force. An
    HTTP 503 means the backend's user_templates table has not been created yet, NOT
    that nothing is saved; report that difference.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    Rate-limited 100/min.
    """
    return _ok(await _send(ctx, "GET", "/get-user-template"))


@mcp.tool(annotations=ToolAnnotations(title="Delete Saved PDF Template", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
async def delete_user_template(ctx: Context) -> DeleteTemplateResult:
    """Delete the user's saved PDF template so their PDFs go back to the standard layouts.

    Permanent and there is no history: re-creating the format means drafting and
    saving again. Confirm with the user before calling. Ownership is enforced
    server-side, so only the caller's own template can be removed.

    Returns {"msg": "Template deleted. Your PDFs will use the standard layouts."}.
    A 404 means there was nothing saved to delete.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    Rate-limited 100/min.
    """
    return _ok(await _send(ctx, "DELETE", "/delete-user-template"))
