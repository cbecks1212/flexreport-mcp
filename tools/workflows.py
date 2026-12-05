"""Workflow tools: multistep research procedures served by the server itself.

A workflow is a folder under `workflows/<name>/`: `workflow.md` (frontmatter + the
procedure) plus the appendix files its frontmatter lists. Each one is served two ways,
so no client install is ever needed:

- `get_workflow(name)`, a tool the model calls when an ask matches (routed from the
  server instructions), returning the procedure and its appendices as one markdown
  document;
- an MCP prompt of the same name, for clients that let the user invoke it directly.

To ship a new workflow, add a folder and redeploy: the tool's enum and description and
the prompt list are built from the folders at startup.
"""

from pathlib import Path
from typing import Annotated, Literal, Optional

from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.prompts import Prompt
from mcp.types import ToolAnnotations
from pydantic import Field

from core import mcp

WORKFLOWS_DIR = Path(__file__).resolve().parent.parent / "workflows"
_LETTERS = "ABCDEFGHIJ"


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Split `key: value` frontmatter between leading `---` lines from the body."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.index("\n---\n", 4)
    meta = {}
    for line in text[4:end].splitlines():
        key, _, value = line.partition(":")
        if key.strip():
            meta[key.strip()] = value.strip()
    return meta, text[end + 5:].lstrip()


def _as_appendix(letter: str, text: str) -> str:
    """Nest an appendix file under an `Appendix X:` heading: its `# ` title names
    the appendix, and every heading in the body moves below it (level 3 or
    deeper). Lines inside code fences are left alone."""
    first, _, rest = text.strip().partition("\n")
    title = first.lstrip("# ").strip() if first.startswith("# ") else f"Appendix {letter}"
    body = rest if first.startswith("# ") else text.strip()
    lines, fenced = [], False
    for line in body.split("\n"):
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("#"):
            hashes = len(line) - len(line.lstrip("#"))
            if line[hashes:hashes + 1] == " ":
                line = "#" * max(hashes + 1, 3) + line[hashes:]
        lines.append(line)
    return f"## Appendix {letter}: {title}\n" + "\n".join(lines)


def _load() -> dict[str, dict[str, str]]:
    workflows = {}
    for folder in sorted(p for p in WORKFLOWS_DIR.iterdir() if (p / "workflow.md").is_file()):
        meta, body = _frontmatter((folder / "workflow.md").read_text())
        name = meta.get("name") or folder.name
        parts = [body.strip()]
        appendices = [a.strip() for a in meta.get("appendices", "").split(",") if a.strip()]
        for letter, filename in zip(_LETTERS, appendices):
            parts.append(_as_appendix(letter, (folder / filename).read_text()))
        workflows[name] = {
            "title": meta.get("title", name),
            "description": meta.get("description", ""),
            "document": "\n\n---\n\n".join(parts) + "\n",
        }
    return workflows


WORKFLOWS = _load()
WorkflowName = Literal[tuple(WORKFLOWS)]  # type: ignore[valid-type]

_CATALOGUE = "\n".join(f'- "{name}": {wf["description"]}' for name, wf in WORKFLOWS.items())

GET_WORKFLOW_DESCRIPTION = f"""Fetch a Flexreport WORKFLOW: a tested, multistep procedure that chains the other Flexreport tools for one kind of task. Call it FIRST when the ask matches one below, then follow the returned steps in order.

Available workflows:
{_CATALOGUE}

Returns one markdown document: the procedure (sources, decision rules, output format), then lettered appendices it refers to. One appendix may be a brief written for subagents: when your client can run subagents, hand it to each one verbatim, as the procedure says; otherwise follow it yourself.

Static text served by this server: no backend call, no quota, instant.
"""


@mcp.tool(
    description=GET_WORKFLOW_DESCRIPTION,
    annotations=ToolAnnotations(title="Get Workflow", readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    structured_output=False,
)
async def get_workflow(
    name: Annotated[WorkflowName, Field(description="The workflow to fetch (see the list above).")],
) -> str:
    workflow = WORKFLOWS.get(name)
    if workflow is None:  # unreachable through the enum; kept for direct calls
        raise ToolError(f"Unknown workflow {name!r}. Available: {', '.join(WORKFLOWS)}")
    return workflow["document"]


def _register_prompt(name: str, workflow: dict[str, str]) -> None:
    def render(request: Optional[str] = None) -> str:
        ask = f"\n\n---\n\nThe user's request: {request.strip()}" if request and request.strip() else ""
        return f"Follow this Flexreport workflow for the user's request.\n\n{workflow['document']}{ask}"

    mcp.add_prompt(Prompt.from_function(render, name=name, title=workflow["title"], description=workflow["description"]))


for _name, _workflow in WORKFLOWS.items():
    _register_prompt(_name, _workflow)
