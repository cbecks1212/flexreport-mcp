# OpenAI plugin package

Portable Agent Plugins package for submitting Flexreport Finance at
https://platform.openai.com/plugins ("Upload plugin").

    .venv/bin/python openai-plugin/build.py   # validates, writes dist/flexreport-finance-<version>.zip

- `plugin.json`: listing (`extensions.com.openai.interface`), review test cases, publication.
- `mcp.json`: the one remote server, OAuth via Dynamic Client Registration (our AS has no client secrets).
  The URL carries `?client=chatgpt`, which hides `CHATGPT_HIDDEN_TOOLS` (core.py): billing links break
  OpenAI's plugin rules, and its review read the portfolio optimizers as personalized advice. Scheduling
  is offered, but a workflow saved from ChatGPT may only run tools ChatGPT sees (guideline 6.2(b): no
  executor reaching operations not exposed for review). `/mcp` without the marker is unchanged.
- `assets/`: logo (512 px) and composer icon (128 px), from the frontend's `fr3.png`.

Entered in the dashboard, never in the ZIP: reviewer test-account credentials (no MFA),
demo video URL, attestations.

Domain verification: copy the token the portal shows into the MCP task definition as
`OPENAI_APPS_CHALLENGE` and redeploy; the server serves it at
`https://mcp.flexreportfinapi.com/.well-known/openai-apps-challenge`.

Updates: tool changes on the live server are rescanned daily (or hit "Rescan"); listing
or test-case changes need a version bump and a new ZIP.
