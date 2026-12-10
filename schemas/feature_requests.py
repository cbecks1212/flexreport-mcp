"""Output schemas for tools/feature_requests.py.

Each model is a tool's return type, so FastMCP advertises it as the tool's
`outputSchema` and validates every result against it. Models carrying backend
data use extra="allow" so a new backend field passes through instead of failing
validation.
"""

from pydantic import BaseModel, ConfigDict, Field


class FeatureRequestAccepted(BaseModel):
    model_config = ConfigDict(extra="allow")

    task_id: str = Field(description="Feature-request id. If the review accepts it, it appears as "
                                     "FR-U-<first 8 chars of task_id> at https://flexreportfinance.com/agent-activity.")
    status: str = Field(description="STARTED on submission; the review outcome is emailed to the user.")
