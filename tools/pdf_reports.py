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
    ticker: Annotated[str, Field(description='Stock to write about.')],
    user_override: Annotated[
        bool,
        Field(description='Build the report around the fields below.'),
    ] = False,
    financial_items: Annotated[
        Optional[list[str]],
        Field(description='Line items from list_options("financial_items").'),
    ] = None,
    as_reported_financial_items: Annotated[
        Optional[list[str]],
        Field(description='The company\'s own line items from list_options("as_reported_items").'),
    ] = None,
    ratios: Annotated[
        Optional[list[str]],
        Field(description='Ratios from list_options("financial_ratios").'),
    ] = None,
    revenue_segment: Annotated[
        Optional[list[str]],
        Field(description='Segments from list_options("revenue_segments").'),
    ] = None,
    technical_analysis_items: Annotated[
        Optional[list[str]],
        Field(description='Indicators to chart.'),
    ] = None,
    estimate_items: Annotated[
        Optional[list[str]],
        Field(description='Estimates to compare with results.'),
    ] = None,
    institutional_ownership: Annotated[
        Optional[list[str]],
        Field(description='Fund CIKs to feature.'),
    ] = None,
    include_as_report_financials: Annotated[
        bool,
        Field(description='Add figures linked to the SEC filing.'),
    ] = False,
    as_reported_periods: Annotated[
        Optional[list[str]],
        Field(description='Periods for those figures: quarter, year to date or annual.'),
    ] = None,
) -> StockReportResult:
    """Write a new research report on one stock. Takes a few minutes and replaces the current report. Try get_latest_report first."""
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
    """Write a full research report answering a broad question or theme. Takes about 10 minutes. Use only when the user asks for a full report. Limit 20 per hour."""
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
    """Get the latest research report (PDF link) for one or more stocks. Use this first whenever the user asks for a report or analysis."""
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
    """List which stocks have a research report ready, and whether it is up to date."""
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
@guide("""Returns {"file_name": ..., "media_type": "application/pdf", "report": "<base64 pdf>"}
— decode `report` to read, render, or save the PDF.""")
async def download_pdf_from_url(
    ctx: Context,
    url: Annotated[
        str,
        Field(description="Presigned S3 link, e.g. get_latest_report's `url`. The host must end in "
                          "\"amazonaws.com\" and contain \"s3\" (anything else is a 400)."),
    ],
    file_name: Annotated[str, Field(description="Download filename to label the document, e.g. \"AAPL.pdf\".")],
) -> DownloadedPdf:
    """Download a report PDF as base64. Use only if you cannot open the report link yourself."""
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
        Field(description='A full HTML page in the wanted style (max 200 KB).'),
    ],
    template_type: Annotated[
        _TemplateType,
        Field(description='add_on restyles one section; bespoke restyles the whole report.'),
    ],
    anchor: Annotated[
        Optional[str],
        Field(description='Section to restyle. Required for add_on.'),
    ] = None,
) -> TemplateTask:
    """Preview the user's own PDF report design from HTML. Returns images to approve. Nothing is saved until save_user_template."""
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
    """Save the user's PDF design and apply it to their future reports. Replaces any earlier design."""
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
    """Change the user's saved PDF design."""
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
@guide("""Returns {"template_type", "template_format", "anchor", "template", "created_at",
"updated_at"}. `template` is the sanitized markup as submitted (up to 200 KB) —
the compiled blueprint the backend renders from is not returned. To change the
format, draft again and pass the chosen variant to `update_user_template`
rather than editing this text blind.""")
async def get_user_template(ctx: Context) -> UserTemplateRecord:
    """Show the user's saved PDF design."""
    return _ok(await _send(ctx, "GET", "/get-user-template"))


@mcp.tool(annotations=ToolAnnotations(title="Delete Saved PDF Template", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
@guide("""Returns {"msg": "Template deleted. Your PDFs will use the standard layouts."}.
A 404 means there was nothing saved to delete.""")
async def delete_user_template(ctx: Context) -> DeleteTemplateResult:
    """Permanently delete the user's saved PDF design. Confirm first."""
    return _ok(await _send(ctx, "DELETE", "/delete-user-template"))
