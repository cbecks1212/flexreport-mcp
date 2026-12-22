"""Scheduling tools: recurring workflows the backend runs on the user's behalf."""

from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from pydantic import Field

from core import _ok, _send, guide, mcp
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
        Field(description='Lowercase name. Saving the same name updates it.',
              pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$"),
    ],
    steps: Annotated[
        list[dict],
        Field(description='1 to 8 steps, the first a fetch. Fetch: {"kind":"fetch","endpoint":"get-realtime-events","params":{...}}. Transform: {"kind":"transform","instruction":"..."}. Tool: {"kind":"tool","tool":"situate","params_instruction":"...","max_calls":1}.',
              min_length=1, max_length=8),
    ],
    regular_cron: Annotated[
        str,
        Field(description='5-field cron schedule.'),
    ],
    delivery: Annotated[
        Literal["email", "dashboard"],
        Field(description="Where each run's output goes."),
    ] = "email",
    description: Annotated[Optional[str], Field(description="Optional human-readable note saved with the workflow.", max_length=500)] = None,
) -> ScheduleWorkflowResult:
    """Run a multi-step task on a schedule and email the results. Not for data feeds: use draft_custom_dataset."""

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
@guide("""Returns `tasks`, only the authenticated user's jobs, each as
{"name", "active", "schedule" (cron string), "args", "kwargs", "enabled",
 "last_run_at", "total_run_count"}. Workflow schedules are named
"wf:{email}:{workflow-name}"; dataset builds (save_user_dataset) are
"ds:{email}:{dataset-name}". Use `name` as the key to remove a job with
`delete_scheduled_task`.""")
async def list_scheduled_tasks(
    ctx: Context,
) -> ScheduledTasksResult:
    """List the user's scheduled tasks."""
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
    """Delete a scheduled task."""
    return _ok(await _send(
        ctx, "DELETE", "/delete-scheduled-task",
        params={"task_name": task_name},
    ))
