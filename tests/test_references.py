"""Routing text only names tools and workflows that exist.

The server instructions, the workflow documents and the tool descriptions steer the
model by tool name. Renaming or removing a tool without updating them leaves the model
calling something that is not there, and nothing else would catch it.
"""

import re
from pathlib import Path

import pytest

from core import CHATGPT_HIDDEN_TOOLS, CHATGPT_INSTRUCTIONS, mcp
from tools.workflows import WORKFLOWS

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_FILES = sorted((ROOT / "workflows").glob("*/*.md"))

SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
CALL = re.compile(r"\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\(")
GET_WORKFLOW = re.compile(r"""get_workflow\(\s*["']([^"']+)["']""")

# snake_case words in the instructions that are not tool names.
INSTRUCTION_WORDS_NOT_TOOLS: set[str] = set()


def test_instructions_name_only_real_tools(tools):
    """In the server instructions every snake_case word is a tool name."""
    unknown = sorted(set(SNAKE.findall(mcp.instructions)) - set(tools) - INSTRUCTION_WORDS_NOT_TOOLS)
    assert not unknown, (
        f"server instructions name tools that do not exist: {unknown} "
        "(rename them in instructions.json, or add a non-tool word to INSTRUCTION_WORDS_NOT_TOOLS)"
    )


def test_chatgpt_instructions_name_only_tools_chatgpt_sees(tools):
    """The ChatGPT plugin's instructions name real tools, none of them hidden from ChatGPT."""
    named = set(SNAKE.findall(CHATGPT_INSTRUCTIONS)) - INSTRUCTION_WORDS_NOT_TOOLS
    assert not sorted(named - set(tools)), f"unknown tools: {sorted(named - set(tools))}"
    assert not sorted(named & CHATGPT_HIDDEN_TOOLS), f"hidden tools: {sorted(named & CHATGPT_HIDDEN_TOOLS)}"
    assert set(GET_WORKFLOW.findall(CHATGPT_INSTRUCTIONS)) <= set(WORKFLOWS)


def test_chatgpt_workflows_name_no_hidden_tools():
    """get_workflow is visible to ChatGPT, so no workflow may lead it to a hidden tool."""
    for path in WORKFLOW_FILES:
        named = set(SNAKE.findall(path.read_text())) & CHATGPT_HIDDEN_TOOLS
        assert not named, f"{path.relative_to(ROOT)} names tools hidden from ChatGPT: {sorted(named)}"


def test_instructions_name_situate(tools):
    assert "situate" in tools
    assert "situate" in mcp.instructions


@pytest.mark.parametrize("path", WORKFLOW_FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_workflow_calls_name_real_tools(path, tools):
    """A call-shaped reference (`tool_name(`) in a workflow document must be a real tool."""
    unknown = sorted(set(CALL.findall(path.read_text())) - set(tools))
    assert not unknown, f"{path.relative_to(ROOT)} calls tools that do not exist: {unknown}"


def _get_workflow_sources(tools):
    yield "instructions.json", mcp.instructions
    for path in WORKFLOW_FILES:
        yield str(path.relative_to(ROOT)), path.read_text()
    for name, tool in tools.items():
        yield f"tool {name}", tool.description or ""


def test_get_workflow_references_exist(tools):
    problems = [
        f"{where}: get_workflow({name!r})"
        for where, text in _get_workflow_sources(tools)
        for name in GET_WORKFLOW.findall(text)
        if name not in WORKFLOWS
    ]
    assert not problems, "references to workflows that do not exist:\n" + "\n".join(problems)


@pytest.mark.parametrize("name", sorted(WORKFLOWS))
def test_workflow_has_metadata(name):
    workflow = WORKFLOWS[name]
    assert workflow["description"], f"workflows/{name}/workflow.md frontmatter needs a description"
    assert workflow["title"] != name, f"workflows/{name}/workflow.md frontmatter needs a title"
    assert workflow["document"].strip()


def test_every_workflow_file_is_served():
    """An appendix not listed in the frontmatter `appendices:` is never sent to the model."""
    import tools.workflows as wf

    unserved = []
    for folder in sorted(p for p in wf.WORKFLOWS_DIR.iterdir() if (p / "workflow.md").is_file()):
        meta, _ = wf._frontmatter((folder / "workflow.md").read_text())
        listed = {a.strip() for a in meta.get("appendices", "").split(",") if a.strip()}
        for md in folder.glob("*.md"):
            if md.name != "workflow.md" and md.name not in listed:
                unserved.append(str(md.relative_to(ROOT)))
    assert not unserved, f"workflow files not listed in their workflow.md `appendices:`: {unserved}"
