"""Validate and zip the OpenAI plugin package (portable Agent Plugins format).

    .venv/bin/python openai-plugin/build.py      ->  dist/flexreport-finance-<version>.zip

Checks the listing limits from https://developers.openai.com/plugins/deploy/submission,
that every test case names real tools, and that every tool carries explicit
readOnlyHint / destructiveHint / openWorldHint (plugin guidelines). The ZIP holds
plugin.json, mcp.json and assets/ at its root.
"""

import asyncio
import json
import pathlib
import re
import struct
import sys
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def png_size(path: pathlib.Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    return struct.unpack(">II", head[16:24])


plugin = json.loads((HERE / "plugin.json").read_text())
mcp_cfg = json.loads((HERE / "mcp.json").read_text())
oa = plugin["extensions"]["com.openai"]
ui = oa["interface"]

# --- root manifest
check(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", plugin["name"]) and len(plugin["name"]) <= 64, "name must be kebab-case <= 64")
check(bool(plugin.get("version")), "version is required for submission")
check(len(plugin["description"]) <= 4000, "description > 4000")
check(len(plugin.get("keywords", [])) <= 25, "keywords > 25")

# --- listing
for field, limit in [("displayName", 30), ("shortDescription", 30), ("longDescription", 4000), ("developerName", 80)]:
    check(bool(ui.get(field)), f"interface.{field} is required")
    check(len(ui.get(field, "")) <= limit, f"interface.{field} is {len(ui.get(field, ''))} chars (max {limit})")
check(not re.search(r"\b(MCP|Plugin)\b", ui["displayName"], re.I), "displayName must not include MCP/Plugin")
check(bool(ui.get("category")), "interface.category is required")
caps = ui.get("capabilities", [])
check(len(caps) <= 20 and all(len(c) <= 120 for c in caps), "capabilities: max 20 items of 120 chars")
for field in ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL"):
    url = ui.get(field, "")
    check(url.startswith("https://") and len(url) <= 1024 and "@" not in url, f"interface.{field} must be an https URL")
prompts = ui.get("defaultPrompt", [])
prompts = [prompts] if isinstance(prompts, str) else prompts
check(len(prompts) <= 3 and len(set(prompts)) == len(prompts), "defaultPrompt: up to 3 unique")
check(all(len(p) <= 128 and "@" not in p for p in prompts), "defaultPrompt: 128 chars each, no @mentions")
for field in ("brandColor", "brandColorDark"):
    check(re.fullmatch(r"#[0-9A-Fa-f]{6}", ui.get(field, "")) is not None, f"interface.{field} must be #RRGGBB")
for field in ("logo", "logoDark", "composerIcon", "composerIconDark"):
    if field in ui:
        p = HERE / ui[field]
        check(p.is_file(), f"interface.{field} missing: {p}")
        if p.is_file():
            w, h = png_size(p)
            check(w == h and 48 <= w <= 4096, f"{field} must be square 48-4096 px, got {w}x{h}")
            check(p.stat().st_size <= 5 * 1024 * 1024, f"{field} > 5 MiB")

# --- MCP server
servers = mcp_cfg["mcpServers"]
check(len(servers) == 1, "submit exactly one MCP server")
for name, srv in servers.items():
    check(srv["url"].startswith("https://"), f"{name}: url must be https")
    check(not srv.get("headers"), f"{name}: headers must be empty")
    auth = srv.get("extensions", {}).get("com.openai", {}).get("auth", {})
    check(auth.get("type") == "oauth", f"{name}: protected server needs auth.type oauth")
    check("clientSecret" not in json.dumps(auth), f"{name}: no client secret in the package")

# --- review test cases vs the live tool list
import server  # noqa: E402  registers every tool
from core import CHATGPT_HIDDEN_TOOLS, mcp  # noqa: E402

tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
cases = oa["review"]["test_cases"]
check(len(cases["positive"]) == 5, "need exactly 5 positive test cases")
check(len(cases["negative"]) == 3, "need exactly 3 negative test cases")
for case in cases["positive"]:
    for key in ("description", "prompt", "tools_triggered", "expected_behavior"):
        check(bool(case.get(key)), f"positive case missing {key}: {case.get('description')}")
    for tool in (t.strip() for t in case["tools_triggered"].split(",")):
        check(tool in tools, f"test case names unknown tool {tool!r}")
        check(tool not in CHATGPT_HIDDEN_TOOLS, f"test case uses {tool!r}, which ChatGPT does not see")
check("test_credentials" not in json.dumps(oa) and "reviewer_instructions" not in json.dumps(oa),
      "credentials / reviewer instructions belong in the dashboard, not the ZIP")
for t in tools.values():
    a = t.annotations
    check(a is not None and all(getattr(a, k) is not None for k in ("readOnlyHint", "destructiveHint", "openWorldHint")),
          f"tool {t.name} lacks explicit readOnly/destructive/openWorld hints")
    check(bool((t.description or "").strip()), f"tool {t.name} has no description")

if errors:
    print("\n".join(f"FAIL {e}" for e in errors))
    sys.exit(1)

# --- zip: plugin.json, mcp.json, assets/ at the archive root
out = REPO / "dist" / f"{plugin['name']}-{plugin['version']}.zip"
out.parent.mkdir(exist_ok=True)
files = [HERE / "plugin.json", HERE / "mcp.json", *sorted((HERE / "assets").iterdir())]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        if f.name.startswith("."):
            continue
        z.write(f, f.relative_to(HERE).as_posix())
print(f"OK  {len(tools)} tools checked, {len(cases['positive'])}+{len(cases['negative'])} test cases")
print(f"ZIP {out}")
for n in zipfile.ZipFile(out).namelist():
    print("    ", n)
