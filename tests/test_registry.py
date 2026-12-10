"""The server loads and advertises a well-formed tool set.

Catches the breakages an edit most often causes: a tool module that fails to import or
is never imported in tools/__init__.py, two tools with the same name (FastMCP keeps the
first and only logs a warning), and a tool missing the annotations the connector
directories require.
"""

import ast
import importlib
import re
from pathlib import Path

import anyio
import pytest

from core import CHATGPT_HIDDEN_TOOLS, mcp

ROOT = Path(__file__).resolve().parent.parent
TOOL_MODULES = sorted(p.stem for p in (ROOT / "tools").glob("*.py") if p.stem != "__init__")
SCHEMA_MODULES = sorted(p.stem for p in (ROOT / "schemas").glob("*.py") if p.stem != "__init__")
TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _declared_tools() -> list[tuple[str, str]]:
    """(module, tool name) for every @mcp.tool(...) function in tools/*.py, read from source."""
    declared = []
    for module in TOOL_MODULES:
        tree = ast.parse((ROOT / "tools" / f"{module}.py").read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                call = dec if isinstance(dec, ast.Call) else None
                target = call.func if call else dec
                if isinstance(target, ast.Attribute) and target.attr == "tool" and getattr(target.value, "id", None) == "mcp":
                    name = node.name
                    for kw in call.keywords if call else []:
                        if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                            name = kw.value.value
                    declared.append((module, name))
    return declared


@pytest.mark.parametrize("module", TOOL_MODULES)
def test_tool_module_imports(module):
    importlib.import_module(f"tools.{module}")


@pytest.mark.parametrize("module", SCHEMA_MODULES)
def test_schema_module_imports(module):
    importlib.import_module(f"schemas.{module}")


def test_every_tool_module_is_registered_in_package():
    """A module left out of tools/__init__.py never registers its tools in production."""
    import tools

    assert sorted(tools.__all__) == TOOL_MODULES, "list every tools/*.py module in tools/__init__.py (import and __all__)"


def test_tool_names_are_unique():
    names = [name for _, name in _declared_tools()]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    assert not duplicates, f"tool names declared more than once: {duplicates}"


def test_every_declared_tool_is_advertised(tools):
    declared = {name for _, name in _declared_tools()}
    assert declared == set(tools), (
        f"declared but not advertised: {sorted(declared - set(tools))}; "
        f"advertised but not found in tools/*.py: {sorted(set(tools) - declared)}"
    )


def test_tool_names_are_valid(tools):
    bad = [name for name in tools if not TOOL_NAME.match(name)]
    assert not bad, f"tool names must match {TOOL_NAME.pattern}: {bad}"


def test_every_tool_has_description_and_annotations(tools):
    """Connector directories reject tools without a title and read-only/destructive hints."""
    problems = []
    for name, tool in tools.items():
        if not (tool.description or "").strip():
            problems.append(f"{name}: no description")
        a = tool.annotations
        if a is None:
            problems.append(f"{name}: no annotations")
            continue
        for field in ("title", "readOnlyHint", "destructiveHint"):
            if getattr(a, field) is None:
                problems.append(f"{name}: annotations.{field} not set")
        if a.readOnlyHint and a.destructiveHint:
            problems.append(f"{name}: readOnlyHint and destructiveHint both true")
    assert not problems, "\n".join(problems)


def test_input_schemas_are_objects(tools):
    bad = [name for name, t in tools.items() if t.inputSchema.get("type") != "object"]
    assert not bad, f"inputSchema must be a JSON object schema: {bad}"


def test_chatgpt_hidden_tools_exist(tools):
    """A renamed tool would silently drop out of the hidden set and reach ChatGPT users."""
    missing = sorted(CHATGPT_HIDDEN_TOOLS - set(tools))
    assert not missing, f"CHATGPT_HIDDEN_TOOLS names tools that no longer exist: {missing}"


def test_situate_is_advertised_first(tools):
    """tools/__init__.py import order is the advertised order; situate routes everything else."""
    assert next(iter(tools)) == "situate"


def test_instructions_are_rendered():
    assert mcp.instructions
    assert "{auth_block}" not in mcp.instructions


def test_workflow_prompts_registered():
    from tools.workflows import WORKFLOWS

    prompts = {p.name for p in anyio.run(mcp.list_prompts)}
    assert set(WORKFLOWS) <= prompts
