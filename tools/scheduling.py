"""Scheduling tools: recurring workflows the backend runs on the user's behalf."""

from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from core import mcp, _send, _ok, chatgpt_schedule_violations, client_is_chatgpt
from schemas.scheduling import (
    DeleteScheduledTaskResult,
    ScheduledTasksResult,
    ScheduleWorkflowResult,
)


@mcp.tool(annotations=ToolAnnotations(title="Schedule Recurring Workflow", readOnlyHint=False, destructiveHint=True, openWorldHint=False))
async def schedule_task(
    ctx: Context,
    name: Annotated[
        str,
        Field(description="Lowercase slug and upsert key (no spaces, colons, or uppercase); re-saving the "
                          "same name updates the workflow and re-attaches its schedule.",
              pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$"),
    ],
    steps: Annotated[
        list[dict],
        Field(description="Ordered 1-8 steps; the first must be a fetch. Fetch: {\"kind\": \"fetch\", "
                          "\"endpoint\": \"<allowlisted kebab-case path, no leading slash>\", \"params\": {...}, "
                          "\"label\": \"...\"}. Transform: {\"kind\": \"transform\", \"instruction\": "
                          "\"<=2000 chars, applied to all prior results>\", \"label\": \"...\"}. Tool: {\"kind\": \"tool\", "
                          "\"tool\": \"<allowlisted Flexreport tool name>\", \"params_instruction\": \"<=2000 chars: how "
                          "to build its arguments from prior results>\", \"max_calls\": 1-5, \"label\": \"...\"}. "
                          "`label` is an optional unique lowercase slug (default step_{i}). The last step's output "
                          "is delivered.",
              min_length=1, max_length=8),
    ],
    regular_cron: Annotated[
        str,
        Field(description="Raw 5-field cron expression for when the workflow fires, e.g. \"30 6 * * 1-5\" "
                          "(weekdays 06:30); validated server-side."),
    ],
    delivery: Annotated[
        Literal["email", "dashboard"],
        Field(description="Where each run's output goes."),
    ] = "email",
    description: Annotated[Optional[str], Field(description="Optional human-readable note saved with the workflow.", max_length=500)] = None,
) -> ScheduleWorkflowResult:
    """Save a 1-8 step workflow and a recurring cron that runs it on Flexreport's servers and EMAILS each run's output to the signed-in user (or keeps it for the dashboard). Upserts by `name`. Use it for platform calls delivered repeatedly ("every weekday morning pull 8-K releases, screen for cheap large-caps, and email me the overlaps"); one-off requests call the tools directly. Earnings tracking: get_workflow("earnings-tracker") first, which builds the steps and cron. A "feed" or recurring file is draft_custom_dataset, not this.

    Steps: `fetch` (an allowlisted endpoint), `transform` (an instruction over all prior results; end with one, since the last step's output is delivered), or `tool` (a pinned Flexreport tool whose arguments a model fills at fire time from prior results, up to `max_calls`, 1-5).

    Allowlisted tools: stream_events, situate, list_realtime_events, get_company_snapshot, get_event_ontology, get_latest_report, the market-data tools (technicals, intraday, after-hours, predict_earnings_move, is_market_open), the earnings, estimate, rating and insider tools, company_financials, company_s1, list_s1_sections, trace_data_sources, the transcript and IR-document tools, the 13F tools, sector price and volume performance, list_sub_industries, the strategy tools and list_options. Expensive (max_calls=1, at most 2 per workflow): explore_data_catalogue, explore_data_coverage, generate_report_for_stock, generate_research_report, optimize_portfolio, optimize_portfolio_default.

    Fetch endpoints, `params` as in the matching tool: POST get-realtime-events, list-upcoming-earnings-announcements, predict-earnings-announcement-move, data-catalogue-exploration; GET (scalar params) get-company-snapshot, get-stock-picks, get-strategy-performance-summary, get-strategy-track-record, get-strategy-swaps, list-tickers, list-realtime-event-options, get-sectors, get-sub-industries. Expensive (max 2; cron with a literal minute and at most 4 literal hours): generate-research-report, create-full-report (replaces the symbol's report each run), optimize-symbols, optimize-portfolio, list-optimized-stock-picks. Anything else is a 422 at save time.

    Max 10 active schedules per user. Returns 201 (created) or 200 (updated) with `workflow_id` and `task_name` ("wf:{email}:{name}"), the key list_scheduled_tasks shows and delete_scheduled_task takes.
    """

    if client_is_chatgpt() and (bad := chatgpt_schedule_violations(steps)):
        raise ToolError("Not available in ChatGPT: " + "; ".join(bad)
                        + ". Schedule only operations this app exposes as tools.")

    workflow: dict[str, Any] = {
        "name": name,
        "steps": steps,
        "delivery": delivery,
    }
    if description:
        workflow["description"] = description

    body: dict[str, Any] = {
        "workflow": workflow,
        "schedule": {"regular_cron": regular_cron},
    }

    return _ok(await _send(
        ctx, "POST", "/save-user-workflow", json=body
    ))


@mcp.tool(annotations=ToolAnnotations(title="List Scheduled Tasks", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def list_scheduled_tasks(
    ctx: Context,
) -> ScheduledTasksResult:
    """List the caller's scheduled tasks (cron jobs created via `schedule_task`).

    Returns `tasks`, only the authenticated user's jobs, each as
    {"name", "active", "schedule" (cron string), "args", "kwargs", "enabled",
     "last_run_at", "total_run_count"}. Workflow schedules are named
    "wf:{email}:{workflow-name}"; dataset builds (save_user_dataset) are
    "ds:{email}:{dataset-name}". Use `name` as the key to remove a job with
    `delete_scheduled_task`.
    """
    tasks = _ok(await _send(ctx, "GET", "/get-scheduled-tasks"))
    return ScheduledTasksResult(tasks=tasks)


@mcp.tool(annotations=ToolAnnotations(title="Delete Scheduled Task", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
async def delete_scheduled_task(
    ctx: Context,
    task_name: Annotated[
        str,
        Field(description="The task `name` from list_scheduled_tasks — for workflows the full "
                          "\"wf:{email}:{workflow-name}\", NOT the bare workflow name."),
    ],
) -> DeleteScheduledTaskResult:
    """Delete a scheduled task (cron job) by its name.

    For workflow schedules `task_name` is the value `schedule_task` returned as
    `task_name`. Deleting removes only
    the cron schedule; the saved workflow definition is kept and can be
    re-scheduled by re-saving it via `schedule_task`. For a "ds:" dataset schedule the
    dataset and its files stay (re-save via `save_user_dataset` to resume;
    `delete_user_data_feed` removes the dataset itself). Returns
    {"msg": "<task_name> deleted"} on success, or an error if no such task exists.
    """
    return _ok(await _send(
        ctx, "DELETE", "/delete-scheduled-task",
        params={"task_name": task_name},
    ))
