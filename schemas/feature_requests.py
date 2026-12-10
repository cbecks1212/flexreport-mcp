"""Output schemas for tools/feature_requests.py.

The model is the tool's return type, so FastMCP advertises it as the tool's
`outputSchema` and validates every result against it. extra="allow" lets a new
backend field pass through instead of failing validation.
"""

from pydantic import BaseModel, ConfigDict, Field


class FeatureRequestAccepted(BaseModel):
    model_config = ConfigDict(extra="allow")

    task_id: str = Field(description="Feature-request id. If the review accepts it, it appears as "
                                     "FR-U-<first 8 chars of task_id> at https://flexreportfinance.com/agent-activity.")
    status: str = Field(description="STARTED on submission. The review result is emailed to the user.")
