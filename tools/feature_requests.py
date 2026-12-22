"""Feature-request tool: lets a signed-in user ask for an enhancement to Flexreport Finance
from their agent. The backend reviews the request, queues accepted ones for the feature
agent, and emails the user the outcome."""

from typing import Annotated

from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from pydantic import Field

from core import _ok, _send, guide, mcp
from schemas.feature_requests import FeatureRequestAccepted


@mcp.tool(annotations=ToolAnnotations(title="Submit Feature Request", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True))
@guide("""Returns {"task_id": ..., "status": "STARTED"}. The review result is NOT in this response:
the request is reviewed and the user is emailed the outcome. Accepted requests appear as
FR-U-<first 8 chars of task_id> at https://flexreportfinance.com/agent-activity.""")
async def submit_feature_request(
    ctx: Context,
    request: Annotated[
        str,
        Field(description="The user's own plain-English description of the enhancement, in their wording "
                          "(20-4000 characters).", min_length=20, max_length=4000),
    ],
) -> FeatureRequestAccepted:
    """Send a feature request, in the user's own words, only when they ask."""
    return _ok(await _send(ctx, "POST", "/feature-requests", json={"request": request}))
