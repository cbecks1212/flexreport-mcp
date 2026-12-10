"""Feature-request tools: forward a signed-in user's enhancement request for Flexreport Finance
to the backend, which reviews it, queues accepted requests for the feature agent and emails
the user the outcome."""

from typing import Annotated

from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from pydantic import Field

from core import mcp, _send, _ok
from schemas.feature_requests import FeatureRequestAccepted

REQUEST_MIN_CHARS = 20
REQUEST_MAX_CHARS = 4000


@mcp.tool(annotations=ToolAnnotations(title="Submit Feature Request", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
async def submit_feature_request(
    ctx: Context,
    request: Annotated[
        str,
        Field(
            description="The user's own plain-English description of the enhancement, in their wording "
                        f"({REQUEST_MIN_CHARS}-{REQUEST_MAX_CHARS} characters). Do not add scope they did not ask for.",
            min_length=REQUEST_MIN_CHARS,
            max_length=REQUEST_MAX_CHARS,
        ),
    ],
) -> FeatureRequestAccepted:
    """Submit a feature or enhancement request for Flexreport Finance on the user's behalf (mutating, authenticated).

    Call this ONLY when the user explicitly asks for a feature or enhancement ("I wish
    Flexreport could...", "can you add...", "feature request"). Never submit one on your own
    initiative, e.g. because a tool lacked something. Put the user's own wording in
    `request`; do not invent, broaden or embellish the scope. If the ask is too short or
    vague, ask the user for more detail first.

    Returns {"task_id": ..., "status": "STARTED"}. The request is then reviewed; the review
    result is emailed to the user and is NOT in this response, so do not tell the user it
    was accepted. Accepted requests appear as FR-U-<first 8 chars of task_id> at
    https://flexreportfinance.com/agent-activity.

    Each user can submit 5 per hour; a 429 means that limit was hit. A 401 means the sign-in
    expired (your MCP client re-runs OAuth). Requires auth (your MCP client attaches the
    OAuth bearer automatically).
    """
    return _ok(await _send(ctx, "POST", "/feature-requests", json={"request": request}))
