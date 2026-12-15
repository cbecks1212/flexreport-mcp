"""Flexreport MCP server — exposes the equity backend's live events and report
artifacts as on-demand MCP tools over streamable-http.

Each tool is a thin wrapper around a public backend HTTP endpoint. The caller's
inbound `Authorization: Bearer <JWT>` is forwarded so the backend enforces auth,
plan quota, and rate limits. This service holds no credentials and does not touch
AWS/Redis/DB or import anything from the API repo.

Layout:
  core.py            the FastMCP instance, server instructions and `_send`
  tools/<group>.py   the tools, one module per endpoint family (importing the
                     package registers them all)
  schemas/api_options.py  event types, sectors and market caps, fetched from the
                     API at startup (before the tools are imported) for the
                     tool schemas' enums
"""

import os

from starlette.responses import PlainTextResponse

from core import mcp
from schemas import api_options

# Before `import tools`: the tool schemas are built from these lists. Raises after
# retrying when the API is unreachable, so the process exits non-zero (FR-048).
api_options.load()

import tools  # noqa: E402,F401  — registers every @mcp.tool


@mcp.custom_route("/health", methods=["GET"])
async def health(_request) -> PlainTextResponse:
    """Liveness probe for load balancers (ALB target-group health check).

    Plain 200 outside the MCP protocol — the `/mcp` path speaks MCP and won't
    return 200 to a bare GET, so point the health check here.
    """
    return PlainTextResponse("ok")


@mcp.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(_request) -> PlainTextResponse:
    """OpenAI plugin domain verification: serve the portal's challenge token as plain text.

    The token is shown in the OpenAI platform's plugin dashboard (MCPs → domain
    verification). Set it as OPENAI_APPS_CHALLENGE in the task definition; 404 until set.
    """
    token = os.environ.get("OPENAI_APPS_CHALLENGE", "").strip()
    if not token:
        return PlainTextResponse("not configured", status_code=404)
    return PlainTextResponse(token)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
