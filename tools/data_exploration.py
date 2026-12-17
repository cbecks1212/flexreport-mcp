"""Data exploration tools: catalogue exploration, coverage, signed drilldowns, source tracing, saved queries."""

import json
from typing import Annotated, Any, Literal, Optional
from urllib.parse import parse_qs, urlsplit

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import guide, mcp, _send, _ok
from schemas.data_exploration import (
    CompanyFinancialsResult,
    CompanyS1Result,
    DeleteSavedQueryResult,
    DocumentSectionResult,
    QueryRowsResult,
    S1SectionsResult,
    SavedQueriesResult,
    SavedQueryReplayResult,
    SaveQueryResult,
    TaskDispatch,
    TraceSourcesResult,
    TranscriptAnalysisResult,
    TranscriptGuidanceResult,
)


FinancialType = Literal["edgar_quarterly_financials", "edgar_annual_financials", "edgar_10q_financials",
                        "edgar_10k_financials", "edgar_eight_k", "edgar_financials_yoy_change_m",
                        "ratios_ttm_latest_v", "ratios_ttm"]


@mcp.tool(annotations=ToolAnnotations(title="Get Company Financial Statements", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    TABLES (`financial_type`): edgar_quarterly_financials (default, standardized quarterly), edgar_annual_financials, edgar_10q_financials / edgar_10k_financials (as filed, XBRL concepts with accession and filing_url), edgar_eight_k (8-K tables), edgar_financials_yoy_change_m (YoY change per line item), ratios_ttm_latest_v (latest TTM ratios and key metrics, one row per ratio, with peer_avg and industry_avg), ratios_ttm (daily history of the same values). In a situate result, these tables' relation cards list company_financials in `read_by`: when one refreshed for the event, call this with financial_type=<that table>.

    Rows come back newest period first. A standardized row is {date, fiscal_year, period, reported_currency, filing_date, accepted_date, symbol, statement, line_item, value, mapping, last_updated}; `mapping` holds the accession, filing date, XBRL inputs and formula. netIncome appears TWICE per quarter (income statement and cash flow statement): read the `statement` column.

    RATIO TABLES: rows are {symbol, ratio, value, as_of_date, last_updated} (+ peer_avg, industry_avg on ratios_ttm_latest_v). About 99 ratios per symbol: pass line_items with ratio names. They are not read from a filing, so trace_data_sources does not cite them. Compare with the sector via get_sector_valuation.

    STALE YoY: treat edgar_financials_yoy_change_m as stale unless its current_period matches the latest date in edgar_quarterly_financials; otherwise compute the change from the 5 quarters there.

    CITE A ROW: trace_data_sources(relation=<this financial_type>, keys=[{"symbol": "MAR", "date": "2026-09-30", "statement": "income statement", "line_item": "epsDiluted"}]) returns the 10-Q / 10-K and its sec.gov link. For the YoY table the keys are symbol, line_item and current_period. Never pull unfiltered as-filed rows "for provenance". A non-filer has no EDGAR rows: situate's `source_routing` says which side a company is on.
""")
async def company_financials(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"MAR\".")],
    financial_type: Annotated[
        FinancialType,
        Field(description="The table to read (default edgar_quarterly_financials). Standardized statements: "
                          "edgar_quarterly_financials / edgar_annual_financials. As filed (XBRL facts with accession "
                          "and filing_url): edgar_10q_financials / edgar_10k_financials — pass line_items. "
                          "edgar_eight_k: financial tables from 8-Ks. edgar_financials_yoy_change_m: year-over-year "
                          "change per line item. ratios_ttm_latest_v: the latest trailing-twelve-month ratios and "
                          "key metrics, one row per ratio, with peer_avg and industry_avg. ratios_ttm: the daily "
                          "history of the same values."),
    ] = "edgar_quarterly_financials",
    limit: Annotated[
        int,
        Field(description="Most recent periods to return (1-12, default 5). 5 quarters include the same quarter "
                          "last year; lower it only when the year-ago comparison is not wanted. For ratios_ttm it "
                          "counts daily snapshots; for ratios_ttm_latest_v it is ignored and every ratio comes back.",
              ge=1, le=12),
    ] = 5,
    line_items: Annotated[
        Optional[list[str]],
        Field(description="Only these line items (max 50). Standardized camelCase names for the standardized and "
                          "growth tables, e.g. [\"revenue\", \"operatingIncome\", \"netIncome\", \"epsDiluted\", "
                          "\"operatingCashFlow\", \"freeCashFlow\"]; XBRL concepts for the as-filed tables, e.g. "
                          "[\"us-gaap_Revenues\"]. The ratio tables (ratios_ttm_latest_v, ratios_ttm) take ratio "
                          "names, e.g. [\"priceToEarningsRatio\", \"evToEBITDA\", \"freeCashFlowYield\", "
                          "\"grossProfitMargin\"]; pass line_items for both, since a symbol has about 99 ratios. "
                          "Not allowed for edgar_eight_k.", max_length=50),
    ] = None,
) -> CompanyFinancialsResult:
    """One company's EDGAR financial statements, read directly and synchronously: standardized quarterly or annual statements, the facts as filed in 10-Qs and 10-Ks (with accession and filing link), 8-K financial tables, year-over-year change, and trailing-twelve-month ratios (latest, with peer and industry averages, or daily history). The tool for "what did X report" and the tables a financials_release refreshes; prefer it over explore_data_catalogue for one company.

    Always pass `line_items`: unfiltered as-filed pulls cost 28K-108K tokens. `limit` counts periods (1-12, default 5, which includes the year-ago quarter). The YoY table refreshes after the call transcript and at 19:00 ET, so on a print's evening it can still show the prior quarter.

    US SEC filers only (ratios also cover non-filers). 404 = symbol not covered (see onboard_symbol), 422 = bad argument. The result carries a `guide`: row shape, the stale-YoY check and how to cite a row.
    """
    body: dict[str, Any] = {"symbol": symbol.strip().upper(), "financial_type": financial_type, "limit": limit}
    items = [i.strip() for i in line_items or [] if i and i.strip()]
    if items:
        if financial_type == "edgar_eight_k":
            raise ToolError("edgar_eight_k has no line items to filter — omit line_items.")
        body["line_items"] = items
    rows = _ok(await _send(ctx, "POST", "/company-financials", json=body))
    if not isinstance(rows, list):
        raise ToolError(f"Unexpected /company-financials response: {str(rows)[:500]}")
    for row in rows:
        if not isinstance(row, dict):
            continue
        row.pop("period_rank", None)  # the endpoint's internal DENSE_RANK
        if isinstance(row.get("mapping"), str):
            try:
                row["mapping"] = json.loads(row["mapping"])
            except ValueError:
                pass
    note = None
    if not rows:
        # Seen 2026-11-02: RYAAY (a foreign filer) came back as a bare count 0. The endpoint
        # cannot say which reason applies, so name both and where to check.
        note = (f"No rows for {body['symbol']} in {financial_type}"
                + (" with those line_items" if items else "") + ". Either it is not a US SEC filer — "
                "situate(symbols=[...]) says so in `edgar_filer` / `source_routing`, and its statements are in the "
                "FMP tables (quarterly_financials, annual_financials) via explore_data_catalogue — or this table has no "
                "filing for it yet" + (", or the line_items names do not match this table's" if items else "") + ".")
    return CompanyFinancialsResult(symbol=body["symbol"], financial_type=financial_type, count=len(rows), rows=rows,
                                   note=note)


S1TableName = Literal["s1_significant_passages", "s1_raw_tables"]


@mcp.tool(annotations=ToolAnnotations(title="Get Company S-1 Passages And Tables", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def company_s1(
    ctx: Context,
    symbol: Annotated[str, Field(description="Ticker of the S-1 filer, e.g. \"ANT\".")],
    table_names: Annotated[
        Optional[list[S1TableName]],
        Field(description="What to read (default [\"s1_significant_passages\"]): s1_significant_passages = the key "
                          "passages, verbatim, with why each matters; s1_raw_tables = the filing's tables as text."),
    ] = None,
    limit: Annotated[
        int,
        Field(description="Most recent S-1 / S-1/A filings to read (1-5, default 1). 1 is the latest filing; raise "
                          "it only to compare an amendment with the original.", ge=1, le=5),
    ] = 1,
    sections: Annotated[
        Optional[list[str]],
        Field(description="Only passages in these sections (case-insensitive), named exactly as list_s1_sections "
                          "returns them, e.g. [\"Risk Factors\"]. Filters s1_significant_passages only."),
    ] = None,
) -> CompanyS1Result:
    """A company's S-1 registration statement (IPO prospectus) read directly — its key passages, verbatim, and its tables. The targeted tool for "what does X's S-1 say about ...", risk factors, use of proceeds, dilution, the business and its numbers before listing.

    ===> CALL list_s1_sections(symbol) FIRST and pass `sections`. An unfiltered passages
    read of one filing runs to about 390 KB — more than most contexts take in one
    result. list_s1_sections is small: each section that holds key passages, its pages,
    and how many passages it holds. Pick the sections the question needs, then call
    this with sections=[...]. Read s1_raw_tables only when the question needs a table's
    numbers, and keep limit=1 unless comparing filings.

    `situate` web nodes for an S-1 carry a fetch hint that calls this tool with
    {symbol, table_names, limit}; add `sections` to it rather than running it bare.

    Returns {"symbol", "s1_significant_passages": [...], "s1_raw_tables": [...]}.
      passage rows  passage_id, section, anchor, page_number, type, passage (VERBATIM
                    filing text — quote it as is), why_significant (a model's note on
                    why it matters: attribute it to the analysis, never to the filing)
      table rows    page_number, table_number, table_context, table_text
    Every row carries accession_no, form ("S-1" or "S-1/A"), filing_date and source_url
    (the filing on sec.gov): cite the filing with them. With limit > 1 the rows of
    several filings arrive together; tell them apart by accession_no / filing_date.

    Errors: a 404 means no S-1 is stored for the symbol; a 422 a bad argument.
    Requires auth (your MCP client attaches the OAuth bearer automatically).
    """
    symbol = symbol.strip().upper()
    tables = list(dict.fromkeys(table_names or ["s1_significant_passages"]))
    body: dict[str, Any] = {"symbol": symbol, "table_names": tables, "limit": limit}
    wanted = [s.strip() for s in sections or [] if s and s.strip()]
    if wanted:
        if "s1_significant_passages" not in tables:
            raise ToolError("`sections` filters s1_significant_passages only — add it to table_names or omit sections.")
        body["sections"] = wanted
    resp = _ok(await _send(ctx, "POST", "/company-s1", json=body))
    if not isinstance(resp, dict):
        raise ToolError(f"Unexpected /company-s1 response: {str(resp)[:500]}")
    passages = resp.get("s1_significant_passages") or []
    raw_tables = resp.get("s1_raw_tables") or []
    note = None
    if not passages and not raw_tables:
        note = (f"An S-1 is stored for {symbol}, but nothing came back for {', '.join(tables)}"
                + (" in those sections — check the names against list_s1_sections" if wanted else "") + ".")
    return CompanyS1Result(**{**resp, "symbol": resp.get("symbol") or symbol,
                              "s1_significant_passages": passages, "s1_raw_tables": raw_tables, "note": note})


@mcp.tool(annotations=ToolAnnotations(title="List S-1 Sections", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def list_s1_sections(
    ctx: Context,
    symbol: Annotated[str, Field(description="Ticker of the S-1 filer, e.g. \"ANT\".")],
) -> S1SectionsResult:
    """The sections of a company's latest S-1 that hold key passages, in document order — the table of contents to read before company_s1.

    ===> Call this BEFORE company_s1 and pass the section names you need as
    company_s1(symbol, sections=[...]). A full passages read runs to about 390 KB;
    this is a few KB.

    Returns {"symbol", "count", "sections": [{section, start_page, end_page, passages,
    accession_no, form, filing_date}]}. `passages` counts the key passages in the
    section, so it also says how large a sections-filtered read will be. Only the
    LATEST S-1 / S-1/A is listed; accession_no / form / filing_date say which one.

    Errors: a 404 means no S-1 is stored for the symbol. Public, no auth.
    """
    symbol = symbol.strip().upper()
    resp = _ok(await _send(ctx, "GET", "/list-s1-sections", params={"ticker": symbol}, require_auth=False))
    if isinstance(resp, dict) and isinstance(resp.get("sections"), list):
        rows, extra = resp["sections"], {k: v for k, v in resp.items() if k not in ("sections", "count", "note")}
    elif isinstance(resp, list):
        rows, extra = resp, {}
    else:
        raise ToolError(f"Unexpected /list-s1-sections response: {str(resp)[:500]}")
    note = (f"No S-1 sections with key passages for {symbol}: its latest S-1 has none extracted yet. "
            "company_s1(symbol, table_names=[\"s1_raw_tables\"]) may still have its tables.") if not rows else None
    return S1SectionsResult(**{**extra, "symbol": extra.get("symbol") or symbol, "count": len(rows),
                               "sections": rows, "note": note})


@mcp.tool(annotations=ToolAnnotations(title="Explore Data Catalogue", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
@guide("""
    Poll the single task_id with get_task_status until SUCCESS (the result is a plain dict; there is NO nested task to chase). A task still PENDING after a couple of minutes is normal: keep polling. On SUCCESS, `result` is:
      {"user_query": "...", "delivery": "dashboard", "results": {"<query name>": {"description": "...", "columns": [...], "rows": [...the FULL result set...], "row_count": N}, ...}}
    `rows` is NOT sampled or truncated (`row_count` matches len(rows)), so totals are the real ones. Render each entry as a chart or table. If the request can't be served from the platform's data, `result` carries a `validation_status` of "REJECTED" with a reason: relay that rather than retrying blindly.

    Each entry ALSO carries `query_token`: the planned SQL sealed into an opaque token. Never display it; its one use is save_user_query, which stores the tokens so run_saved_query can replay this exact request in seconds, or re-ask it for another company, filer or window through the placeholder twin the backend authors on save.

    CITE WHAT YOU PUBLISH: rows may carry `_source_*` columns (`_source_url`, `_source_filed_at`, `_source_document_id`, `_source_citations`) and the response a `sources` block naming each relation, its grain, and whether it is `traceable` per "row" or only as a "cohort". That is the provenance of the numbers: quote `_source_url` when the user asks where a figure came from. For anything you are about to publish, or the moment they ask for the filing, the quote or "how do you know", pass `sources.relations[].relation` plus each row's identifying columns (the grain AND its date) to trace_data_sources, which resolves them to the source document, section or verified quote. get_document_section then opens the exact speaker turn a transcript citation points at.

    EVENT-DRIVEN QUESTIONS (a print, a 13F move, a downgrade, a news item): consult get_event_ontology(event_type=...) or situate's table cards before writing the query, and name the relations from `entails.<layer>` in the query text (prefer gold / analysis relations over base tables). Skip any relation whose refreshed_by[].schedule[].next_run_at is after the event: it does not hold the event yet and would show the prior period as if it were the reaction.
""")
async def explore_data_catalogue(
    ctx: Context,
    query: Annotated[
        str,
        Field(description="The exploration question in natural language, e.g. \"how have semiconductor "
                          "margins trended over the past 8 quarters?\"."),
    ],
) -> TaskDispatch:
    """Open-ended research over Flexreport's data platform: plans and runs queries against the data catalogue from a plain-English question, and returns full result sets to render as charts and tables. Asynchronous: returns a task_id; poll get_task_status (usually about a minute, up to ~5). 20 runs per hour per user.

    Before running it:
    - One company's reported statements: company_financials (synchronous, seconds).
    - Check list_saved_queries. A saved row of the same shape (match on `metadata`, skip `stale` rows) replays with run_saved_query in seconds, without using this budget.
    - Event-driven questions: call situate(symbols=[...]) first, and name only tables that have refreshed since the event.
    - Enumerations: list_options. Coverage counts: explore_data_coverage.

    Run it on its own. generate_research_report is a separate, later step, only when the user explicitly asks for a full report. Once the results are shown, offer once to save the request with save_user_query.

    The result carries a `guide`: the result shape, citing sources with trace_data_sources, and what a REJECTED validation means.
    """
    return _ok(await _send(
        ctx, "POST", "/data-catalogue-exploration",
        json={"query": query},
    ))


@mcp.tool(annotations=ToolAnnotations(title="Explore Data Coverage", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
@guide("""
    Poll the single task_id with get_task_status until SUCCESS (the result is a plain dict; there is NO nested task to chase). A task still PENDING after a couple of minutes is normal: keep polling. On SUCCESS, `result` is:
      {"user_query": "...", "delivery": "dashboard", "results": {"<query name>": {"description": "...", "columns": [...], "rows": [...the FULL result set...], "row_count": N}, ...}}
    `rows` is NOT sampled or truncated (`row_count` matches len(rows)), so totals are the real ones. Render each entry as a chart or table. If the request can't be served from the platform's data, `result` carries a `validation_status` of "REJECTED" with a reason: relay that rather than retrying blindly.
""")
async def explore_data_coverage(
    ctx: Context,
    query: Annotated[
        str,
        Field(description="The coverage question in natural language, as asked — e.g. \"count the distinct "
                          "symbols in the investor relations dataset, broken out by sector\"."),
    ],
) -> TaskDispatch:
    """What the platform covers: counts and breakdowns of which symbols carry a dataset (IR decks, transcripts, 13F, insider trades, estimates...), by sector, industry, country, market cap or year, and how far history goes. Public at the backend: coverage questions are never plan- or quota-gated, so never tell the user one needs an upgrade.

    Use it for coverage COUNTS ("how many companies have transcripts?", "UK coverage by sector?"). A LIST of what exists ("which sectors are available?", "is X covered?") is list_options; the DATA itself is explore_data_catalogue. Never answer a coverage count from memory, from the headline universe figures, or by counting a list_options payload.

    Asynchronous: returns a task_id; poll get_task_status (about 1-5 minutes). Results go to the dashboard. 20 runs per hour.
    """
    return _ok(await _send(
        ctx, "POST", "/data-coverage-exploration",
        json={"query": query}, require_auth=False,
    ))


def _query_token(reference: str) -> str:
    """Normalise a server-minted query reference to its bare `t` token.

    Accepts either the bare token or a full signed URL (`signed_query_url`,
    `source_url`). Fernet tokens never contain "?", so a query string reliably
    marks the URL form.
    """
    token = reference.strip()
    if "?" in token:
        token = parse_qs(urlsplit(token).query).get("t", [token])[0]
    return token


def _replay_args(values: Any = None, max_rows: Any = None) -> tuple[dict[str, Any], Optional[str]]:
    """Normalise the optional replay arguments the two /query-data tools share.

    Returns (extra query params, error message). `values` travels as a JSON object
    string keyed by slot name: a dict is serialized here, and a client that already
    serialized it is passed through once it parses back to an object. `max_rows` must
    be a positive integer. Neither is ever allowed to carry SQL — they only fill the
    typed slots the backend minted into the token.
    """
    extra: dict[str, Any] = {}

    if values not in (None, "", {}):
        payload: Any = values
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                return {}, ('`values` must be a JSON object of {slot name: value} built from the row\'s '
                            '`metadata.parameters` — e.g. {"symbol": "KSS", "quarters": 8}.')
        if not isinstance(payload, dict):
            return {}, ('`values` must be a JSON object keyed by slot name — e.g. '
                        '{"symbol": "KSS", "managers": [{"id": "0001454027", "name": "Verition Fund Management LLC"}]}.')
        if payload:
            extra["values"] = json.dumps(payload)

    if max_rows is not None:
        try:
            cap = int(max_rows)
        except (TypeError, ValueError):
            return {}, "`max_rows` must be a positive integer, e.g. 500."
        if cap < 1:
            return {}, "`max_rows` must be a positive integer, e.g. 500."
        extra["max_rows"] = cap

    return extra, None


@mcp.tool(annotations=ToolAnnotations(title="Run Signed Drilldown Query", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    Returns {"format": "table", "count": N, "rows": [...]}. The node's `signed_query_context` describes what the context rows are. A re-aimed call also returns `parameters` (what was substituted): echo those to the user. The full slot vocabulary of a SAVED row lives in list_saved_queries -> metadata.parameters.

    CITE WHAT YOU PUBLISH: rows may carry `_source_*` columns (`_source_url`, `_source_filed_at`, `_source_document_id`, `_source_citations`) and the response a `sources` block naming each relation, its grain, and whether it is `traceable` per "row" or only as a "cohort". That is the provenance of the numbers: quote `_source_url` when the user asks where a figure came from. For anything you are about to publish, or the moment they ask for the filing, the quote or "how do you know", pass `sources.relations[].relation` plus each row's identifying columns (the grain AND its date) to trace_data_sources, which resolves them to the source document, section or verified quote. get_document_section then opens the exact speaker turn a transcript citation points at.
""")
async def get_signed_sql_drilldown(
    ctx: Context,
    encrypted_query_token: Annotated[
        str,
        Field(description="A situate web node's `signed_query_url`, or just its `t` "
                          "parameter — verbatim. Never construct or edit one; never pass SQL."),
    ],
    prompt: Annotated[
        Optional[str],
        Field(description="Placeholder-twin tokens only: natural-language fill for slots `values` did not "
                          "cover, e.g. \"the same rows for KSS\". Omit for a plain event-web link.",
              max_length=2000),
    ] = None,
    values: Annotated[
        Optional[dict],
        Field(description="Placeholder-twin tokens only (preferred over prompt): {slot name: typed value}, "
                          "filled deterministically, e.g. {\"symbol\": \"KSS\"}. Omit for a plain link."),
    ] = None,
    max_rows: Annotated[
        Optional[int],
        Field(description="Cap on rows returned, e.g. 500; the response then carries row_count and "
                          "truncated: true. Pass it on any drilldown that can fan out to constituents.",
              ge=1, le=100000),
    ] = None,
) -> QueryRowsResult:
    """Fetch the rows behind a situate event-web node from its server-minted query token: pass the node's `signed_query_url` (or just its `t` parameter) and the rows come back directly, with no query to compose. Rows only, never SQL. In contextual drilldowns the new record is flagged `is_new_record: true` and the other rows are the context to read it against.

    `values` (typed slot fill) and `prompt` (plain language) re-aim a placeholder-twin token at other entities. Always pass `max_rows`: a drilldown that fans out to constituents can return tens of thousands of rows.

    A token from a saved request belongs to run_saved_query instead. Tokens are minted by the server only: never construct or edit one. 403 = invalid or tampered token (re-run situate for a fresh link); 422 = the request could not be mapped onto the token's slots. Requires sign-in.
    """
    extra, err = _replay_args(values, max_rows)
    if err:
        raise ToolError(err)
    params: dict[str, Any] = {"t": _query_token(encrypted_query_token), **extra}
    if prompt and prompt.strip():
        params["prompt"] = prompt.strip()
    return _ok(await _send(ctx, "GET", "/query-data", params=params))


_KEYS_ERROR = ('`keys` must be a JSON array of row objects carrying that relation\'s GRAIN '
               'columns — e.g. [{"symbol": "SNOW", "cik": "0001273087", "date": "2026-06-30"}]. '
               'The grain is named in the result\'s `sources.relations[].grain`.')


def _trace_keys(keys: Any) -> tuple[Optional[str], Optional[str]]:
    """Normalise `keys` to the JSON array of grain objects /trace-sources expects.

    Returns (serialized keys, error message). A single row object is accepted and
    wrapped; a client that already serialized the array is passed through once it
    parses back to a list of objects. Nothing here is SQL — every value is a grain
    column read off a row this server already returned.
    """
    if keys in (None, "", [], {}):
        return None, None

    payload: Any = keys
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return None, _KEYS_ERROR
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not all(isinstance(k, dict) for k in payload):
        return None, _KEYS_ERROR
    if not payload:
        return None, None

    encoded = json.dumps(payload, default=str)
    if len(encoded) > 20_000:
        return None, (f"`keys` is too large ({len(encoded)} chars; the backend limit is 20,000). "
                      "Trace the rows you are actually going to cite — a few dozen — rather "
                      "than the whole result set.")
    return encoded, None


@mcp.tool(annotations=ToolAnnotations(title="Trace Numbers To Their Sources", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    KEYS: pass EVERY identifying column the row carries, the reported grain AND the period/date, e.g. [{"symbol": "SNOW", "cik": "0001273087", "date": "2026-06-30"}]. Extra columns are ignored; a missing one is fatal. Grain alone is not always enough: current_institutional_holders_v reports grain [symbol, cik] but joins on `date` too. relation + keys works when you assembled a table across several calls or filtered rows yourself (a token only ever describes one fragment).

    THREE CITATION GRAINS, finest first (you do not choose; the relation decides):
      - `citations` carrying `quotes`: the passages an analysis row was WRITTEN from, machine-verified against the section text. Quote them verbatim.
      - `citations` of kind `transcript_section`: a link to ONE numbered speaker turn; get_document_section fetches its text.
      - `documents`: the whole source document (13F / Form 4 / 8-K / 10-Q / 10-K, a transcript, an IR PDF). The fallback.
    `providers` names which answered; traceability is derived from the live data model, so trust this response over anything remembered.

    TRACEABLE: "cohort" means the number is a sum over a SET of filings; the response carries `cohort` instead of `documents`, and writing "per this filing, hedge funds own 4.1%" off a cohort row is exactly the failure this field prevents. A `reason` of "no_keys" means a column the join needs was missing from every key object (nearly always the date), not that the number is unsourced: add it and call again.

    company_financials rows: relation = the row's financial_type; keys = symbol, date, statement, line_item for the standardized tables; symbol, line_item, current_period for edgar_financials_yoy_change_m. The as-filed edgar_10q / edgar_10k / edgar_eight_k keys are unresolved (no_keys): cite the standardized row instead, or the as-filed row's own filing_url.

    `column` is needed for a YoY or change relation, where each value column resolves to a different filing (`sources.relations[].per_column` says which). `values` / `prompt` re-aim a placeholder-twin token but cannot change which documents come back for a given set of rows.
""")
async def trace_data_sources(
    ctx: Context,
    relation: Annotated[
        Optional[str],
        Field(description="Preferred form: a relation name from the result's `sources.relations[].relation`. "
                          "Pass with `keys`."),
    ] = None,
    keys: Annotated[
        Optional[list[dict]],
        Field(description="With `relation`: one object per row to trace, carrying EVERY identifying column "
                          "(the grain AND the period/date), e.g. [{\"symbol\": \"SNOW\", \"cik\": "
                          "\"0001273087\", \"date\": \"2026-06-30\"}]. A few dozen rows, not the whole set."),
    ] = None,
    column: Annotated[
        Optional[str],
        Field(description="With `relation`: trace ONE value column instead of the row — needed for YoY/change "
                          "relations (see `sources.relations[].per_column`)."),
    ] = None,
    encrypted_query_token: Annotated[
        Optional[str],
        Field(description="Fallback form: a `trace_token` from a sources block, or the original `query_token` / "
                          "`signed_query_url`, verbatim. Never construct or edit one; never pass SQL."),
    ] = None,
    prompt: Annotated[
        Optional[str],
        Field(description="Token form, placeholder twins only: natural-language fill for slots `values` did "
                          "not cover.", max_length=2000),
    ] = None,
    values: Annotated[
        Optional[dict],
        Field(description="Token form, placeholder twins only: {slot name: typed value} that re-aims the token "
                          "deterministically."),
    ] = None,
    max_documents: Annotated[
        Optional[int],
        Field(description="Cap on documents returned (server default 50).", ge=1, le=500),
    ] = None,
    resolve_passages: Annotated[
        bool,
        Field(description="relation+keys form: also fetch the passage TEXT behind each citation (capped at "
                          "20). Ask for it when you intend to quote, not by reflex."),
    ] = False,
) -> TraceSourcesResult:
    """Citations: resolve numbers from explore_data_catalogue, run_saved_query, get_signed_sql_drilldown or company_financials rows back to the document they were read from — the filing, the section, or a verified quote. Use it when the user asks "where does that come from?" or "can you cite that?", and before publishing a figure they will act on.

    Preferred input: `relation` (from the result's `sources.relations[].relation`) plus `keys`, one object per row to trace, with every identifying column including the period/date. Alternative: an `encrypted_query_token` (a `trace_token`, `query_token` or `signed_query_url`); tokens are server-minted only, never constructed, and never pass SQL. Trace the rows you will cite, not a whole result set.

    Read `traceable` before writing: "row" = cite per row, "cohort" = only the set of filings can be cited, "none" = say the number cannot be sourced. `column` traces one column (needed for YoY tables); `resolve_passages` returns the passage text. 403 = bad token, 422 = unusable input. The result carries a `guide` to its citation grains.
    """
    token = _query_token(encrypted_query_token) if encrypted_query_token else None
    if not relation and not token:
        raise ToolError("Pass either `relation` + `keys` (preferred — take both from the "
                        "result's `sources` block), or `encrypted_query_token`.")

    params: dict[str, Any] = {}
    if relation:
        params["relation"] = relation.strip()
        encoded, err = _trace_keys(keys)
        if err:
            raise ToolError(err)
        if encoded:
            params["keys"] = encoded
        if column and column.strip():
            params["column"] = column.strip()
        if resolve_passages:
            params["resolve_passages"] = True
    if token:
        params["t"] = token
        extra, err = _replay_args(values)
        if err:
            raise ToolError(err)
        params.update(extra)
    if prompt and prompt.strip():
        params["prompt"] = prompt.strip()
    if max_documents is not None:
        try:
            cap = int(max_documents)
        except (TypeError, ValueError):
            raise ToolError("`max_documents` must be an integer between 1 and 500, e.g. 50.")
        if not 1 <= cap <= 500:
            raise ToolError("`max_documents` must be between 1 and 500, e.g. 50.")
        params["max_documents"] = cap

    # An unknown relation comes back as HTTP 200 {"error": ...}; _ok raises that too.
    return _ok(await _send(ctx, "GET", "/trace-sources", params=params))


@mcp.tool(annotations=ToolAnnotations(title="Get Source Document Section", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    Returns {"name", "symbol", "year", "quarter", "n", "format": "paragraph", "count", "rows": [{symbol, year, quarter, call_date, section_no, speaker, content}], "highlights": [...], "total_sections": N, "transcript_url": ...}.
    `content` is the turn's text and `speaker` who said it: attribute the quote to that speaker, never to "the company". `total_sections` bounds `n`; read neighbouring turns (n-1, n+1) when a passage starts mid-answer. `highlights` are quotes the platform's analysis verified against this section; they mark evidence but are not necessarily your passage, so verify your own quote against `content`. `transcript_url` is often null: offer "view the full call" only when it is present.
""")
async def get_document_section(
    ctx: Context,
    symbol: Annotated[str, Field(description="Ticker the cited call belongs to, read off the citation.")],
    year: Annotated[
        int,
        Field(description="FISCAL year of the call (never the calendar year a report covers), read off the "
                          "citation URL or transcript record."),
    ],
    quarter: Annotated[
        int,
        Field(description="FISCAL quarter of the call, read off the citation URL or transcript record."),
    ],
    n: Annotated[int, Field(description="1-based section number (the speaker turn), e.g. the citation's `n` or `section_no`.")],
    name: Annotated[
        str,
        Field(description="Whitelisted section source; \"earnings_transcript\" is the only one today."),
    ] = "earnings_transcript",
) -> DocumentSectionResult:
    """Open ONE numbered section of a source document: the exact earnings-call speaker turn a trace_data_sources or get_transcript_analysis citation points at. Use it to read the passage behind a number before quoting it, and to quote a speaker verbatim.

    Read all four values off the citation URL (/query-section?name=...&symbol=...&year=...&quarter=...&n=...). `year` and `quarter` are the FISCAL period of the call, never the calendar quarter: the call everyone calls "Q2 2026" can be FY2026 Q4 for one company and FY2027 Q1 for another. A 404 ("no section N") almost always means the wrong period, not a missing call. Requires sign-in.
    """
    symbol = (symbol or "").strip().upper()
    if not symbol:
        raise ToolError("`symbol` is required — the ticker the cited call belongs to.")
    return _ok(await _send(ctx, "GET", "/query-section", params={
        "name": (name or "earnings_transcript").strip(),
        "symbol": symbol, "year": year, "quarter": quarter, "n": n,
    }))


@mcp.tool(annotations=ToolAnnotations(title="Save Data Request For Replay", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
async def save_user_query(
    ctx: Context,
    user_request: Annotated[
        str,
        Field(description="The request being saved, in the user's own words — the row's only human-readable "
                          "label, so make it specific (\"weekly EPS-revision check on my semis basket\")."),
    ],
    query_tokens: Annotated[
        list[str],
        Field(description="The `query_token` of each exploration `results` entry, passed through EXACTLY as "
                          "returned (a signed URL is unwrapped). Skip entries with no token. Never write SQL."),
    ],
) -> SaveQueryResult:
    """Save the query tokens an explore_data_catalogue result produced, under the user's own wording, so the request can be replayed with run_saved_query in seconds instead of re-planned (~1-5 min, 20/hour). The backend also authors a placeholder twin of each query, so the same request can later be re-asked for another company, filer or window.

    Offer it once an exploration is done and shown, and save only when the user says yes or clearly wants it again; never by reflex, never for a one-off. Pass the tokens unchanged: never write or edit one.

    Owner-scoped. No upsert: saving twice creates a second row, so check list_saved_queries first and delete the stale one. Returns `id` (the delete key) and `placeholder_status`: PENDING (twins and `metadata` arrive in ~10 s to 5 min; exact replay works meanwhile) or NOT_DISPATCHED (exact replay only). 100/min. Requires sign-in.
    """
    tokens = [_query_token(t) for t in query_tokens if t and t.strip()]
    if not tokens:
        raise ToolError("query_tokens is required — pass the `query_token` values from the exploration result.")
    return _ok(await _send(
        ctx, "POST", "/save-user-query",
        json={"user_request": user_request, "queries": tokens},
    ))


@mcp.tool(annotations=ToolAnnotations(title="List Saved Data Requests", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    Returns {"count": N, "saved_queries": [{"id", "user_request", "queries", "query_placeholder", "metadata", "created_at", "updated_at"}, ...]}, the caller's rows only.
    `metadata`:
      summary        one line with the slots in braces, e.g. "13F positions of {managers} in {symbol}, {date_prior} vs {date_latest}"
      parameters     [{name, type, description, example}]: the slot schema; these names are the keys of run_saved_query(values=...)
      entities       {slot: resolved example}: what the row was saved for
      datasets       the public dataset names the row reads
      topics         classifier topics
      result_schema  [{index, summary, slots, columns}]: per query, what its result set holds
      stale          true when a query no longer plans (checked nightly)
      run_count, last_run_at
    Having picked a row:
      - EXACT repeat (same entities, same window): run_saved_query(query_tokens=<the row's `queries`>).
      - SAME SHAPE, other values (saved "the past 8 quarters of sales for TGT", asked "KSS's last 8 quarters of sales"): run_saved_query(query_tokens=<the row's `query_placeholder`>, values={...}) keyed by metadata.parameters; add a `prompt` only for slots you cannot type.
      - Pick WHICH queries to run from `result_schema`, leaving out the `_constituents` companion (7,000-35,000 rows). Always pass `max_rows` (e.g. 500).
    `query_placeholder` is index-aligned with `queries`. `id` is what delete_saved_query takes. Duplicate `user_request` values are possible (no upsert).
""")
async def list_saved_queries(
    ctx: Context,
    limit: Annotated[int, Field(description="Max rows to return, newest first.", ge=1, le=500)] = 50,
) -> SavedQueriesResult:
    """The user's saved data requests, newest first. Check here BEFORE running explore_data_catalogue: a row that matches the question, exactly or in shape, answers it in seconds through run_saved_query.

    Match on each row's `metadata` (`summary`, `parameters`, `datasets`), not on the `user_request` label, and skip rows marked `stale`. `metadata` and `query_placeholder` are null until the backend has authored them (~10 s to 5 min after saving): fall back to the label and an exact replay. Tell the user which saved row is reused and which values were substituted. A row close in topic but asking something different is a different question: confirm first.

    Never show a token to the user. A 503 means the saved-queries table is not created yet, NOT that nothing is saved. 100/min. Requires sign-in. The result carries a `guide` to the fields and the replay choices.
    """
    resp = _ok(await _send(ctx, "GET", "/get-saved-queries", params={"limit": limit}))
    # The backend returns the bare row list (with `metadata` JSONB as a JSON string);
    # shape it into the {count, saved_queries} envelope documented above.
    rows = resp.get("saved_queries", []) if isinstance(resp, dict) else resp
    for row in rows:
        meta = row.get("metadata")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except ValueError:
                meta = None
            row["metadata"] = meta if isinstance(meta, dict) else None
    return SavedQueriesResult(count=len(rows), saved_queries=rows)


@mcp.tool(annotations=ToolAnnotations(title="Run Saved Data Request", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    Returns {"queries_run": N, "results": [{"index": i, "format": "table", "count": <rows returned>, "rows": [...], ...}, ...]} in the SAME ORDER as query_tokens. A sliced result carries `row_count` (the full count) and `truncated: true`: say the user is seeing a slice. A re-aimed replay adds, per result:
      parameters            the values actually substituted (resolved ids and canonical names)
      defaulted_parameters  slots that kept the saved example
      ignored_values        keys in `values` this twin does not use
    Surface all three. Never infer the substituted values from your wording: a prompt-only fill can drift (a slot the wording never mentions can come back re-aimed), so read them out of `parameters` and say them back. Describe results from the row's metadata.summary, the parameters and the columns, never by asserting what the query does internally.

    VALUES: entity-set slots (cik_rows / symbol_rows) take a LIST of {"id", "name"} objects; a name-only entry is resolved server-side, and an unresolvable name is a 422, never a guess. Pass the SAME dict to every token of a row: each twin picks out the slots it uses.

    Each token runs independently: one failure carries an "error" key instead of rows and does not stop the rest. A 422 on a re-aimed replay is a mapping failure (unknown entity, wrong shape), not a dead row. Different rows than at save time is normal: it hits live data; never reconcile against remembered numbers.

    CITE WHAT YOU PUBLISH: rows may carry `_source_*` columns (`_source_url`, `_source_filed_at`, `_source_document_id`, `_source_citations`) and the response a `sources` block naming each relation, its grain, and whether it is `traceable` per "row" or only as a "cohort". That is the provenance of the numbers: quote `_source_url` when the user asks where a figure came from. For anything you are about to publish, or the moment they ask for the filing, the quote or "how do you know", pass `sources.relations[].relation` plus each row's identifying columns (the grain AND its date) to trace_data_sources, which resolves them to the source document, section or verified quote. get_document_section then opens the exact speaker turn a transcript citation points at.
""")
async def run_saved_query(
    ctx: Context,
    query_tokens: Annotated[
        list[str],
        Field(description="A saved row's `queries` list (exact replay) or its `query_placeholder` list "
                          "(re-aiming with values/prompt), verbatim. Max 25. Never construct or edit a token."),
    ],
    prompt: Annotated[
        Optional[str],
        Field(description="Natural-language fill for slots `values` did not cover, e.g. \"the past 8 quarters "
                          "of sales for KSS\". Placeholder tokens only.", max_length=2000),
    ] = None,
    values: Annotated[
        Optional[dict],
        Field(description="PREFERRED way to re-aim: {slot name: typed value}, keys from the row's "
                          "`metadata.parameters`, e.g. {\"symbol\": \"KSS\"}. Entity-set slots take "
                          "[{\"id\", \"name\"}] lists. Pass the same dict for every token."),
    ] = None,
    max_rows: Annotated[
        Optional[int],
        Field(description="Row cap per query, e.g. 500 — PASS IT ON EVERY REPLAY.", ge=1, le=100000),
    ] = None,
) -> SavedQueryReplayResult:
    """Replay a saved request against live data, synchronously and without planning: each token from a list_saved_queries row runs in order (max 25), returning rows only, never SQL. Use it instead of explore_data_catalogue whenever a saved row covers the question; it does not draw on the 20/hour exploration budget.

    Pass the row's `queries` for an exact replay, or its `query_placeholder` tokens plus `values` (keyed by `metadata.parameters`, filled deterministically with no language model) to re-aim it at other entities. `prompt` fills only what `values` left out; a 422 means the request could not be mapped, so fall back to explore_data_catalogue. Always pass `max_rows` (e.g. 500): a `_constituents` companion query returns 7,000-35,000 rows uncapped.

    A token from a situate web node belongs to get_signed_sql_drilldown. 403 = invalid token (the saved row is dead: re-explore, save afresh, delete the old row). Requires sign-in. The result carries a `guide`: the per-result fields to surface and how to cite.
    """
    tokens = [_query_token(t) for t in query_tokens if t and t.strip()]
    if not tokens:
        raise ToolError("query_tokens is required — pass the `queries` (or `query_placeholder`) array from list_saved_queries.")
    if len(tokens) > 25:
        raise ToolError(f"Too many query tokens ({len(tokens)}); a saved request holds a handful. Max 25 per call.")
    extra, err = _replay_args(values, max_rows)
    if err:
        raise ToolError(err)
    prompt = prompt.strip() if prompt else None

    # Sequential, not fanned out: a saved request holds a few queries, each one is a
    # metered backend call, and keeping the order means `results[i]` always lines up
    # with `query_tokens[i]`. A failed token yields its error entry and the rest run.
    # `values`, `prompt` and `max_rows` ride along on every call: each placeholder twin
    # takes the slots it uses (reporting the rest as `ignored_values`), and a plain
    # token ignores the fill arguments entirely.
    results: list[dict[str, Any]] = []
    for i, token in enumerate(tokens):
        params: dict[str, Any] = {"t": token, **({"prompt": prompt} if prompt else {}), **extra}
        payload = await _send(ctx, "GET", "/query-data", params=params)
        results.append({"index": i, **(payload if isinstance(payload, dict) else {"result": payload})})
    return SavedQueryReplayResult(queries_run=len(results), results=results)


@mcp.tool(annotations=ToolAnnotations(title="Delete Saved Data Request", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
async def delete_saved_query(
    ctx: Context,
    query_id: Annotated[
        int,
        Field(description="The row's `id` from list_saved_queries — not a list position, not the user_request."),
    ],
) -> DeleteSavedQueryResult:
    """Delete one of your saved data requests by id.

    Deletion is permanent and touches no data, but the query
    tokens go with the row and cannot be reconstructed: re-creating it means running
    `explore_data_catalogue` again and re-saving. When more than one row looks like a
    match, confirm WHICH one with the user before calling.

    Ownership is enforced server-side. A 404 ("No saved query with id N") means the id
    does not exist OR is not yours — the backend deliberately does not distinguish the
    two, so never tell the user the row belongs to someone else.

    Returns {"msg": "Deleted saved query <id>"}.

    Requires auth (your MCP client attaches the OAuth bearer automatically).
    Rate-limited 100/min.
    """
    return _ok(await _send(
        ctx, "DELETE", "/delete-saved-query",
        params={"query_id": query_id},
    ))


@mcp.tool(annotations=ToolAnnotations(title="Get Transcript Guidance", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    LABELS: RAISED = explicitly raised the outlook or signalled stronger forward expectations. INLINE = reaffirmed or maintained the prior outlook, or fresh guidance consistent with consensus or the prior trajectory; also the label when signals balance out. REVISED DOWNWARDS = cut, lowered, walked down to the low end, or signalled weaker expectations. NOT_PROVIDED = no forward guidance, withdrawn with no replacement, or the analysis is silent on the outlook.
    Returns {"symbol", "count", "rows": [{"symbol", "date", "guidance_outlook", "last_updated"}]}. Check the newest row's date before calling it current. A re-analyzed call can rarely hold two labels a few days apart: treat them as one call and say so if they differ. `note` is set only on an empty result.
""")
async def get_transcript_guidance(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AAPL\".")],
    limit: Annotated[
        int,
        Field(description="Most recent calls to return (1-20, default 4, about a year of calls).", ge=1, le=20),
    ] = 4,
) -> TranscriptGuidanceResult:
    """One company's guidance label call by call, newest first: RAISED, INLINE, REVISED DOWNWARDS or NOT_PROVIDED. The direct read for "did X cut guidance?" and how its guidance posture has moved; synchronous. One symbol only: market-wide questions ("who raised guidance this season?") belong in explore_data_catalogue.

    A label is a model's judgment of the call's narrative, not a comparison of guidance numbers, and it is the dominant signal when a company raised one metric and cut another: read the same call's get_transcript_analysis before publishing one. `date` is the CALL date, and the newest row may be last quarter's call. `limit` 1-20 (default 4, about a year). 404 = ticker outside coverage. Requires sign-in.
    """
    symbol = symbol.strip().upper()
    rows = _ok(await _send(ctx, "POST", "/transcript-guidance", json={"symbol": symbol, "limit": limit}))
    if not isinstance(rows, list):
        raise ToolError(f"Unexpected /transcript-guidance response: {str(rows)[:500]}")
    note = f"{symbol} is covered, but has no classified earnings call yet." if not rows else None
    return TranscriptGuidanceResult(symbol=symbol, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get Transcript Analysis", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""
    FIELDS per row: `summary`, then `added`, `removed`, `strengthened`, `weakened` and `unchanged_but_reinforced`, each against the PRIOR call. Attribute them to the analysis. `date` is the CALL date, not a fiscal period.
    CITATIONS: an `[n]` marker resolves to the `source_urls` entry with the same n: {n, url, title, quotes, node_id}. `quotes` are verbatim passages; the url's symbol, year, quarter and n are the arguments to get_document_section. Year and quarter there are FISCAL: take them from the url, never from `date`. Where `source_urls` is null the text has no markers: say it is uncited analysis (trace_data_sources has no link for those calls either).
    Two rows on the same date or a day apart with near-identical text are one re-analyzed call. Returns {"symbol", "count", "rows"}; `note` is set only on an empty result.
""")
async def get_transcript_analysis(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AAPL\".")],
    limit: Annotated[
        int,
        Field(description="Most recent analyses to return (1-8, default 1). 1 is the latest call; raise it to compare calls.",
              ge=1, le=8),
    ] = 1,
) -> TranscriptAnalysisResult:
    """One company's call-over-call earnings transcript analysis, newest first: each call's summary and what it added, removed, strengthened, weakened or reinforced against the prior call. The direct read for "what changed on X's call?"; prefer it over explore_data_catalogue or reading the transcript turn by turn. For the guidance label alone, use get_transcript_guidance.

    The fields are a model's analysis, not quotes: quote only from `source_urls[].quotes` or the transcript itself. `[n]` markers resolve to `source_urls` entries whose url gives get_document_section's arguments (fiscal year and quarter). Calls before May 2026 have no stored citations. `limit` counts rows, not calls (a re-analyzed call can appear twice); cited rows run ~15 KB each, so keep the default unless comparing calls. 404 = ticker outside coverage. Requires sign-in.
    """
    symbol = symbol.strip().upper()
    rows = _ok(await _send(ctx, "POST", "/transcript-analysis", json={"symbol": symbol, "limit": limit}))
    if not isinstance(rows, list):
        raise ToolError(f"Unexpected /transcript-analysis response: {str(rows)[:500]}")
    for row in rows:
        # A jsonb column the endpoint hands back as a JSON string.
        if isinstance(row, dict) and isinstance(row.get("source_urls"), str):
            try:
                row["source_urls"] = json.loads(row["source_urls"])
            except ValueError:
                row["source_urls"] = None
    note = f"{symbol} is covered, but has no analyzed earnings call yet." if not rows else None
    return TranscriptAnalysisResult(symbol=symbol, count=len(rows), rows=rows, note=note)
