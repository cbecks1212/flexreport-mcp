"""Utility tools: async task polling, parameter-option catalogues, symbol onboarding, billing."""

import os
from typing import Annotated, Literal, Optional, get_args

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import _ok, _send, _too_large, compact_output, guide, mcp
from schemas.utility import (
    BillingLinkResult,
    ListOptionsResult,
    OnboardAccepted,
    PlanUsage,
    PlanUsageResult,
    SubIndustriesResult,
    TaskStatusResult,
    UserTools
)


_OPTION_ENDPOINTS = {
    "event_types": "/list-realtime-event-options",
    "financial_items": "/list-financial-items",
    "financial_ratios": "/list-financial-ratios",
    "sectors": "/get-sectors",
    "institutional_investor_types": "/list-institutional-investor-types",
    "countries": "/list-countries",
    "fiscal_quarter": "/get-fiscal-quarter",
    "market_cap": "/list-marketcap-options",
    "intraday_frequency": "/list-intraday-chart-options",
    "technical_indicators": "/list-technical-indicators",
    "tickers": "/list-tickers",
    "tickers_with_names": "/list-symbols-with-names",
    # Report vocabularies scoped by a query parameter (see _OPTION_QUERY_PARAMS).
    "as_reported_items": "/list-as-reported-items",
    "revenue_segments": "/list-revenue-segments",
    "institutional_managers": "/list-institutional-managers",
    "data_feeds": "/list-data-feed-options",
}

# Catalogues that take a query parameter: a filer's own vocabularies (its tagged XBRL
# concepts, its revenue segments) need a `ticker`; the manager lookup needs a name
# fragment `q`, a SEC `cik` and/or a `manager_type`. `list_options` forwards whichever
# were passed and refuses the call when none of the kind's parameters is present.
_OPTION_QUERY_PARAMS: dict[str, tuple[str, ...]] = {
    "as_reported_items": ("ticker",),
    "revenue_segments": ("ticker",),
    "institutional_managers": ("q", "cik", "manager_type"),
}

# The `kind` schema advertised to MCP clients. Members must stay in lockstep
# with the dict keys above (guarded by the assert).
_OptionKind = Literal[
    "event_types",
    "financial_items",
    "financial_ratios",
    "sectors",
    "institutional_investor_types",
    "countries",
    "fiscal_quarter",
    "market_cap",
    "intraday_frequency",
    "technical_indicators",
    "tickers",
    "tickers_with_names",
    "as_reported_items",
    "revenue_segments",
    "institutional_managers",
    "data_feeds",
]
assert set(get_args(_OptionKind)) == set(_OPTION_ENDPOINTS)
assert set(_OPTION_QUERY_PARAMS) <= set(_OPTION_ENDPOINTS)


# Tighter than _send's default: a task result this big is useless in an agent's context.
MAX_TASK_RESULT_BYTES = int(os.environ.get("MCP_MAX_TASK_RESULT_BYTES", str(8_000_000)))


@mcp.tool(
    annotations=ToolAnnotations(title="Get Async Task Status", readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    # structured_output=False: results can be very large (base64 PDFs, task results
    # like the 127 MB one behind the 2026-09-10 OOM), and structured output would
    # send them twice (text + structuredContent). The model is still the documented shape.
    structured_output=False,
)
@compact_output
@guide("""Returns {"task_id": ..., "status": ..., "result": ...}. `status` is one of
PENDING, SUCCESS, FAILURE, RETRY. `result` is populated once status is SUCCESS.""")
async def get_task_status(
    ctx: Context,
    task_id: Annotated[str, Field(description="The task_id an async tool returned.")],
) -> TaskStatusResult:
    """Check a background job and get its result when it finishes."""
    resp = await _send(
        ctx, "GET", "/task-status",
        params={"task_id": task_id}, require_auth=False, max_bytes=MAX_TASK_RESULT_BYTES,
    )
    if _too_large(resp):
        raise ToolError(
            f"Task {task_id} finished, but its result is over {MAX_TASK_RESULT_BYTES // 1_000_000} MB — too large to "
            "return. Don't poll it again: re-run the job scoped narrower (fewer tickers, a shorter date window, a row "
            "limit in the wording) — explore returns ALL rows."
        )
    return _ok(resp)


@mcp.tool(annotations=ToolAnnotations(title="List Valid Parameter Options", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def list_options(
    ctx: Context,
    kind: Annotated[_OptionKind, Field(description="Which catalog to list; see the kinds below.")],
    ticker: Annotated[
        Optional[str], Field(description="Filer ticker, e.g. \"AAPL\". Required for as_reported_items and revenue_segments.")
    ] = None,
    q: Annotated[
        Optional[str], Field(description="Manager name fragment, e.g. \"berkshire\" (institutional_managers).")
    ] = None,
    cik: Annotated[
        Optional[str], Field(description="SEC CIK, any width, e.g. \"1067983\" (institutional_managers).")
    ] = None,
    manager_type: Annotated[
        Optional[str],
        Field(description="One value from list_options(\"institutional_investor_types\"), e.g. \"Pension Fund\" "
                          "(institutional_managers)."),
    ] = None,
    limit: Annotated[
        Optional[int], Field(description="Rows per page, 1-500, default 50 (institutional_managers).", ge=1, le=500)
    ] = None,
    offset: Annotated[
        Optional[int], Field(description="Rows to skip, default 0; past the end returns [] (institutional_managers).", ge=0)
    ] = None,
) -> ListOptionsResult:
    """List the valid values for tool inputs, such as tickers, sectors, event types or fund manager IDs. Check here instead of guessing."""
    wanted = _OPTION_QUERY_PARAMS.get(kind, ())
    given = {"ticker": ticker, "q": q, "cik": cik, "manager_type": manager_type}
    params = {name: given[name] for name in wanted if given[name]}
    if wanted and not params:
        _ok({"error": f'list_options("{kind}") needs {" and/or ".join(wanted)} — '
                      "pass it as a keyword argument."})
    if kind == "institutional_managers":
        # After the guard: paging alone must not satisfy "needs a parameter".
        params.update({k: v for k, v in {"limit": limit, "offset": offset}.items() if v is not None})
    options = _ok(await _send(
        ctx, "GET", _OPTION_ENDPOINTS[kind],
        params=params or None, require_auth=False,
    ))
    return ListOptionsResult(kind=kind, options=options)


@mcp.tool(annotations=ToolAnnotations(title="List Sub-Industries", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns `industries`, the distinct industries used to narrow
`list_realtime_events(industry=[...])`.""")
async def list_sub_industries(
    ctx: Context,
    sectors: Annotated[
        list[str], Field(description='Sectors to include. Omit for all.', min_length=1)
    ],
) -> SubIndustriesResult:
    """List the industries within one or more sectors."""
    industries = _ok(await _send(
        ctx, "GET", "/get-sub-industries",
        params={"sector": sectors}, require_auth=False,
    ))
    return SubIndustriesResult(industries=industries)


# --- User PDF templates ----------------------------------------------------
# THE way a user gets reports in their own format. A saved template is a
# BLUEPRINT — the author's stylesheet and page chrome plus one markup pattern
# per content kind (title, lead, sections, bullets, KPI cards, tables, charts,
# figure, source line, footnote) — which the backend applies automatically to
# every report written for that user (each event-time report gets a copy in their
# template, served by `get_latest_report`; scheduled reports too). Nobody fills template
# markup: a template is structure and style;
# the document supplies the content. A template is a visual choice, so the
# flow is draft (rendered previews) -> the user looks and picks -> save the
# treatment they approved -> `update_user_template` for later changes.
#
# There is no agent-driven PDF builder here any more: the build_pdf_* tools
# over /create-pdf and /create-pdf-sidebar (and the pdf_options catalogue that
# described their tag DSL) were retired in favour of templates. When a user
# wants a document composed from Flexreport data that no backend report
# covers — including a bespoke take on a company report — the agent explores,
# ideates with the user over the results, builds the PDF with its own document
# tooling and, if the user has a saved template (`get_user_template`), lays the
# content out in that format; if none is saved, it offers to draft one. A
# custom `generate_report_for_stock` note is the exception.


@mcp.tool(annotations=ToolAnnotations(title="Onboard New Symbol", readOnlyHint=False, destructiveHint=False, openWorldHint=True))
@guide("""Returns {"task_id": ..., "status": "PENDING"}.""")
async def onboard_symbol(
    ctx: Context,
    symbol: Annotated[str, Field(description="The ticker to onboard, e.g. \"IMCR\".")],
) -> OnboardAccepted:
    """Request coverage for a stock Flexreport does not have yet. Takes 30 to 60 minutes and emails the user. Limit 5 per hour."""
    return _ok(await _send(
        ctx, "POST", "/onboard-symbol",
        params={"symbol": symbol},
    ))

@mcp.tool(annotations=ToolAnnotations(title="Load relevant tools for user",readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def load_user_relevant_tools(ctx: Context) -> UserTools:
    """List the tools this user uses most."""
    return _ok(await _send(ctx, "GET", "/user-relevant-tools"))


@mcp.tool(annotations=ToolAnnotations(title="Get Plan Usage", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_plan_usage(ctx: Context) -> PlanUsageResult:
    """Show your plan and how many requests you have used and have left."""
    # _send forwards the caller's inbound bearer token, which identifies the user.
    # Every figure comes from the backend; plan limits are never hard-coded here.
    data = _ok(await _send(ctx, "GET", "/get-user-plan"))
    if not isinstance(data, dict):
        raise ToolError("Couldn't read your plan just now: the backend sent an unexpected response. "
                        "Please try again in a moment.")

    plan = data.get("plan")
    name = f"**{plan}** plan" if plan else "plan"
    status = " (not active)" if data.get("is_active") is False else ""
    if data.get("limit") is None:
        # Unlimited plans are not metered: whatever `used` says, never report it as usage.
        message = f"You're on the {name}{status}. It has no request limit, so requests are not counted."
    else:
        if data.get("used") is not None:
            message = f"You're on the {name}{status}: {data['used']}/{data['limit']} requests used"
        else:
            message = f"You're on the {name}{status}: a limit of {data['limit']} requests"
        if data.get("period"):
            message += f" ({data['period']})"
        message += "."
        if data.get("remaining") is not None:
            message += f" {data['remaining']} left."
    return PlanUsageResult(**{**data, "message": message})


# --- Billing / plan upgrades ----------------------------------------------
# Both tools return a browser LINK only — the user completes payment/management
# in Stripe. This service never touches card or account details; the caller's
# forwarded bearer identifies the user, so neither tool takes any arguments.

@mcp.tool(annotations=ToolAnnotations(title="Upgrade Plan", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
async def upgrade_plan(ctx: Context) -> BillingLinkResult:
    """Get a checkout link to upgrade or change the user's plan."""
    # /payment/upgrade-link is quota-exempt, so this is safe even after a 429.
    # _send forwards the caller's inbound bearer token.
    data = await _send(ctx, "GET", "/payment/upgrade-link")
    if not isinstance(data, dict) or data.get("error") or not data.get("url"):
        return BillingLinkResult(message="Sorry, I couldn't generate an upgrade link just now. "
                                         "Please try again in a moment.")

    url = data["url"]
    u = data.get("usage") or {}
    lines = []
    if u.get("limit") is not None:  # omit the usage line when unlimited / usage null
        lines.append(
            f"You're currently on the **{u.get('plan', 'free')}** plan — "
            f"{u.get('used')}/{u.get('limit')} requests used ({u.get('period')})."
        )
    lines.append(f"👉 [Upgrade your plan]({url})")
    lines.append(
        "Open the link to choose a plan and complete checkout. Your new limit "
        "activates as soon as payment succeeds — no need to re-authenticate here."
    )
    return BillingLinkResult(
        message="\n\n".join(lines), url=url, usage=PlanUsage(**u) if u else None
    )


@mcp.tool(annotations=ToolAnnotations(title="Manage Billing", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
async def manage_billing(ctx: Context) -> BillingLinkResult:
    """Get a link to view invoices, update payment details or cancel the subscription."""
    # _send forwards the caller's inbound bearer token.
    data = await _send(ctx, "GET", "/payment/portal-link")
    if isinstance(data, dict) and data.get("url") and not data.get("error"):
        return BillingLinkResult(message=f"👉 [Manage your billing]({data['url']})", url=data["url"])

    err = data.get("error", "") if isinstance(data, dict) else ""
    if "HTTP 404" in err:  # no active subscription yet
        return BillingLinkResult(message="You don't have an active paid subscription yet. "
                                         "Use upgrade_plan to subscribe.")
    return BillingLinkResult(message="Sorry, I couldn't open the billing portal just now. "
                                     "Please try again in a moment.")
