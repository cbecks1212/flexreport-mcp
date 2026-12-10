"""Feature-request tool: lets a signed-in user ask for an enhancement to Flexreport Finance
from their agent. The backend reviews the request, queues accepted ones for the feature
agent, and emails the user the outcome."""

from typing import Annotated

from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from pydantic import Field

from core import mcp, _send, _ok
from schemas.feature_requests import FeatureRequestAccepted


@mcp.tool(annotations=ToolAnnotations(title="Submit Feature Request", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
async def submit_feature_request(
    ctx: Context,
    request: Annotated[
        str,
        Field(description="The user's own plain-English description of the enhancement, in their wording "
                          "(20-4000 characters).", min_length=20, max_length=4000),
    ],
) -> FeatureRequestAccepted:
    """Submit a feature or enhancement request for Flexreport Finance on the user's behalf (mutating, authenticated).

    Submit ONLY when the user explicitly asks for a feature or enhancement ("I wish Flexreport
    could...", "can you add...", "feature request"). Put the user's own wording in `request`;
    do not invent, expand or embellish the scope.

    Returns {"task_id": ..., "status": "STARTED"}. The review result is NOT in this response:
    the request is reviewed and the user is emailed the outcome. Accepted requests appear as
    FR-U-<first 8 chars of task_id> at https://flexreportfinance.com/agent-activity.

    Each user can submit 5 per hour; a 429 means that limit was hit. A 422 means `request`
    failed validation (20-4000 characters). A 401 means the sign-in expired (your MCP client
    re-runs OAuth). Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    return _ok(await _send(ctx, "POST", "/feature-requests", json={"request": request}))
