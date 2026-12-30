"""Data feed tools: Flexreport's versioned daily dataset files (/download-flexreport-dataset) and the
user's own scheduled datasets (/draft-custom-dataset, /save-user-dataset, /list-user-datasets,
/apply-dataset-password, /delete-user-data-feed) and the rows of their published files
(get_user_dataset_file)."""

import csv
import html
import io
import json
import re
import xml.etree.ElementTree as ET
from typing import Annotated, Any, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import guide, mcp, _send, _ok, _is_error, _request_capped, MAX_RESPONSE_BYTES, compact_output
from schemas.data_feeds import (
    ApplyDatasetPasswordResult,
    DatasetFormat,
    DeleteUserDataFeedResult,
    DownloadDatasetResult,
    DraftCustomDatasetDispatch,
    ListUserDatasetsResult,
    SaveUserDatasetResult,
    UserDatasetFileResult,
)


# Per-page columns of a document feed (rows carrying a `document_url` and a
# `page_number`). Dropped when pages are collapsed to one row per document; every
# other column is document-level and kept as the backend sends it.
_PAGE_FIELDS = ("content", "page_number")


def _collapse_documents(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per document from its page rows, keeping first-seen (API sort) order."""
    docs: dict[Any, dict[str, Any]] = {}
    for page in pages:
        key = page.get("document_url")
        doc = docs.get(key)
        if doc is None:
            doc = {k: v for k, v in page.items() if k not in _PAGE_FIELDS}
            doc["pages_with_text"] = 0
            docs[key] = doc
        if page.get("content"):
            doc["pages_with_text"] += 1
        if (page.get("published_at") or "") > (doc.get("published_at") or ""):
            doc["published_at"] = page.get("published_at")
    return list(docs.values())


def _limit_detail(resp: dict) -> str:
    """Retry-After and the backend detail of `_send`'s 429 error, for a per-tool limit message."""
    text = ""
    if resp.get("retry_after"):
        text += f" Retry-After: {resp['retry_after']}."
    detail = resp.get("detail")
    if detail not in (None, ""):
        detail = detail if isinstance(detail, str) else json.dumps(detail, default=str)
        text += f" Backend detail: {detail[:1000]}"
    return text


# A feed password: 8 to 72 plain ASCII characters (the backend's rule). Advertised in the
# input schema only; _check_password enforces it, because a pydantic validation error
# would echo the rejected value back to the agent.
_PASSWORD_PATTERN = r"^[ -~]{8,72}$"
_PASSWORD_SCHEMA = {"pattern": _PASSWORD_PATTERN, "minLength": 8, "maxLength": 72}


def _check_password(password: str) -> None:
    """Refuse a password outside the backend's rule, without repeating it."""
    if not isinstance(password, str) or not re.fullmatch(_PASSWORD_PATTERN, password):
        raise ToolError("The password must be 8 to 72 plain ASCII characters (letters, digits, spaces and "
                        "symbols on a US keyboard). Nothing was sent. Ask the user to choose another one; "
                        "do not make one up.")


def _scrub(text: str, password: str) -> str:
    """`text` with every form of `password` a backend error could echo (raw, JSON- or repr-escaped) masked."""
    for form in sorted({password, json.dumps(password)[1:-1], repr(password)[1:-1]}, key=len, reverse=True):
        text = text.replace(form, "[password]")
    return text


def _ok_secret(resp: Any, password: Optional[str]) -> Any:
    """`_ok` for a request whose body carried `password`.

    A successful response passes through unchanged (the backend never returns the
    password). An error's detail can echo the request body (a 422 lists the rejected
    input), so the password is masked in it before the error is raised. The detail is
    masked before `_ok` truncates it, so a cut cannot leave part of the password.
    """
    if password and _is_error(resp):
        detail = resp.get("detail")
        if detail not in (None, ""):
            text = detail if isinstance(detail, str) else json.dumps(detail, default=str)
            resp = {**resp, "detail": _scrub(text, password)}
        resp = {**resp, "error": _scrub(str(resp["error"]), password)}
    return _ok(resp)


@mcp.tool(
    annotations=ToolAnnotations(title="Download Dataset Feed", readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    # structured_output=False: with include_page_text a document feed carries a full page
    # of text per row, and structured output would send it twice (text + structuredContent).
    structured_output=False,
)
@compact_output
@guide("""
    Returns {dataset, start_date, end_date, bulk_download, latest_file_version, shape, rows, row_count, truncated, published_at, notes}. `notes` lists what was left out (pages collapsed, symbols filtered, rows truncated): tell the user in one line. Quote `published_at` (UTC time the file version was published) as the data's as-of.
    Catalogue entries are {dataset, description, returns, date_field, event_types}: `returns` is "rows" or "download_links", `date_field` is the column the dates filter on, `event_types` the valid filter values (null = unsupported).
    Sizing: the week ahead for forward-looking predictions; the most recent completed date for "how did it do"; one business day for documents (nightly files land after the 22:00 ET build, so before then the latest complete day is the previous business day). Widen only when the user asks. A range with nothing published returns no rows, not an error.
    Document feeds (rows with document_url + page_number) come back one row per document (page columns dropped, `pages_with_text` added); include_page_text=true returns the page rows with full `content`. `download_links` feeds return links valid 12 HOURS: hand each url to the user as a link, never store it or inline the file. Also counts once against the plan's daily request quota.
""")
async def download_dataset(
    ctx: Context,
    dataset: Annotated[
        str,
        Field(description='Feed name from list_options("data_feeds").'),
    ],
    start_date: Annotated[
        str,
        Field(description='First date (YYYY-MM-DD, New York time).',
              pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ],
    end_date: Annotated[
        Optional[str],
        Field(description='Last date. Omit for one day.',
              pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ] = None,
    latest_file_version: Annotated[
        bool,
        Field(description='false returns every past version.'),
    ] = True,
    bulk_download: Annotated[
        bool,
        Field(description='Return all dates. Only if the user asks for full history.'),
    ] = False,
    event_types: Annotated[
        Optional[list[str]],
        Field(description='Only these event types.'),
    ] = None,
    symbols: Annotated[
        Optional[list[str]],
        Field(description='Only these tickers.'),
    ] = None,
    include_page_text: Annotated[
        bool,
        Field(description='Include the full text of documents.'),
    ] = False,
    document_urls: Annotated[
        Optional[list[str]],
        Field(description='Only these documents.'),
    ] = None,
    max_rows: Annotated[
        int,
        Field(description='Maximum rows (default 500).', ge=1, le=100000),
    ] = 500,
) -> DownloadDatasetResult:
    """Download one of Flexreport's daily data feeds. Limit 3 calls per week, including failed ones, so pick dates carefully."""
    end_date = end_date or start_date
    if end_date < start_date:
        raise ToolError(f"end_date {end_date} is before start_date {start_date}.")

    # Validate against the live catalogue (public, unmetered) so a bad name never
    # spends one of the 3 weekly calls.
    feeds = _ok(await _send(ctx, "GET", "/list-data-feed-options", require_auth=False))
    feed = next((f for f in feeds if f.get("dataset") == dataset), None)
    if feed is None:
        raise ToolError(f"Unknown dataset {dataset!r}; valid: {', '.join(f['dataset'] for f in feeds)}. "
                        "No download call was made.")

    notes: list[str] = []
    body: dict[str, Any] = {
        "dataset": dataset,
        "bulk_download": bulk_download,
        "latest_file_version": latest_file_version,
    }
    if bulk_download:
        start_date = end_date = None
    else:
        # Always send explicit dates: the API's default is the server's UTC date, which
        # is already tomorrow after ~20:00 ET.
        body["start_date"] = start_date
        body["end_date"] = end_date

    if event_types:
        valid_types = feed.get("event_types")
        if not valid_types:
            notes.append(f"{dataset} has no event_types filter; it was ignored.")
        elif unknown := sorted(set(event_types) - set(valid_types)):
            raise ToolError(f"Unknown event_types {unknown} for {dataset}; valid: {', '.join(valid_types)}. "
                            "No download call was made.")
        else:
            body["event_types"] = list(event_types)

    resp = await _send(ctx, "POST", "/download-flexreport-dataset", json=body)
    if _is_error(resp) and resp.get("limit") == "rate_limit":  # a quota 429 is raised by _ok
        raise ToolError(
            "download_dataset's limit is 3 calls per week per user and it has been used up. Do not retry: "
            "answer from rows already fetched or use explore_data_catalogue for the same data."
            + _limit_detail(resp)
        )
    rows = _ok(resp)
    if not isinstance(rows, list):
        raise ToolError(f"Unexpected /download-flexreport-dataset response: {str(rows)[:500]}")

    if feed.get("returns") == "download_links":
        shape = "download_links"
        if symbols:
            notes.append("symbols cannot filter download links (each file covers every name it holds).")
    else:
        shape = "rows"
        if symbols:
            wanted = {s.strip().upper() for s in symbols}
            rows = [r for r in rows if str(r.get("symbol") or "").upper() in wanted]
            notes.append(f"Filtered to {', '.join(sorted(wanted))}.")
        if any("document_url" in r and "page_number" in r for r in rows):
            if document_urls:
                urls = set(document_urls)
                rows = [r for r in rows if r.get("document_url") in urls]
                notes.append(f"Filtered to {len(urls)} requested document(s).")
            if include_page_text:
                shape = "pages"
            else:
                shape = "documents"
                page_rows = len(rows)
                rows = _collapse_documents(rows)
                notes.append(f"Showing {len(rows)} documents ({page_rows} page rows collapsed); page text "
                             "omitted — ask for a specific document's text.")
        elif rows and (include_page_text or document_urls):
            notes.append("include_page_text / document_urls only apply to document feeds; ignored.")

    row_count = len(rows)
    truncated = row_count > max_rows
    if truncated:
        rows = rows[:max_rows]
        notes.append(f"Truncated to the first {max_rows} of {row_count} rows — narrow the dates or symbols next "
                     "time; do not re-call for the rest (3 calls/week).")
    if not row_count:
        window = "every published date" if bulk_download else f"{start_date}..{end_date}"
        notes.append(f"Nothing published for {dataset} in {window} (after filters). Not an error; don't re-call "
                     "the same window.")

    published = [str(r["published_at"]) for r in rows if r.get("published_at")]
    return DownloadDatasetResult(
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        bulk_download=bulk_download,
        latest_file_version=latest_file_version,
        shape=shape,
        rows=rows,
        row_count=row_count,
        truncated=truncated,
        published_at=max(published) if published else None,
        notes=notes,
    )


@mcp.tool(annotations=ToolAnnotations(title="Draft Custom Dataset", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
@guide("""
    On SUCCESS `result` is {draft_id, validation_status: "OK" | "REJECTED", reason?, suggested_alternative?, user_request, candidates: [{name, description, columns, row_count, sample_rows, query_token, has_fixed_dates, suggested_date_mode}]}. REJECTED -> relay `reason` and `suggested_alternative`; don't retry blindly.
    Show each candidate's description, columns, row_count and a few sample_rows and let the user pick. NEVER show `query_token` (an opaque sealed query whose only use is save_user_dataset), but keep the chosen candidate's for the save. Samples show datetime columns as dates only; the built file keeps full timestamps. Near-identical candidates: compare descriptions, not just samples. A column named `published_at` can't be saved (reserved): refine with feedback to rename it. Ask for "ONE candidate" when variants don't matter. Before saving, confirm the name, schedule and (if not the suggestion) date mode.
    EVENT/NEWS FEED RECIPE: 1) situate(event_types=[...]) or situate(question=<the user's words>), then get_event_ontology(event_type=...) for where each persists (`persisted_in`); 2) agree the universe, window and what any loose term means; 3) ONE scoped explore_data_catalogue census of company_event_node for the universe and window (tickers, dates, a row limit in the wording); 4) draft naming each field's source, e.g. title from `earnings` figures, body from eight_k_timeseries_analysis.summary, link sec_link, guid company_event_node.node_id, pub_date occurred_at, ticker symbol_metadata.exchange || ':' || symbol.
    RESEARCH LINKS: keep a bare `symbol` (or `ticker`) column; a company_symbol / EXCHANGE:TICKER column alone gets no research link. `research_url` is ONLY for the feed's readers: never call it, build one, or offer it as a way to download a report (the user gets reports through get_latest_report). New written analysis generated fresh each run is not a dataset.
""")
async def draft_custom_dataset(
    ctx: Context,
    request: Annotated[
        str,
        Field(description='The rows, columns, stocks and time range wanted, in plain English.'),
    ],
    previous_draft_id: Annotated[
        Optional[str],
        Field(description='Earlier draft to change.'),
    ] = None,
    feedback: Annotated[
        Optional[str],
        Field(description='What to change in that draft.'),
    ] = None,
    sample_rows: Annotated[
        int,
        Field(description="Rows of each candidate returned as a sample (at most 5).", ge=1, le=5),
    ] = 5,
    target_format: Annotated[
        Optional[DatasetFormat],
        Field(description='File format the user wants.'),
    ] = None,
) -> DraftCustomDatasetDispatch:
    """Draft the user's own recurring data feed from a plain English description. Nothing is published until save_user_dataset."""
    if feedback and not previous_draft_id:
        raise ToolError("feedback refines an earlier draft: pass previous_draft_id with it.")
    body: dict[str, Any] = {"request": request, "sample_rows": sample_rows}
    if target_format:
        body["target_format"] = target_format
    if previous_draft_id:
        body["previous_draft_id"] = previous_draft_id
    if feedback:
        body["feedback"] = feedback

    resp = await _send(ctx, "POST", "/draft-custom-dataset", json=body)
    if _is_error(resp) and resp.get("limit") == "rate_limit":  # a quota 429 is raised by _ok
        raise ToolError(
            "draft_custom_dataset's limit is 20 drafts per hour per user and it has been used up. Work from "
            "a draft already returned." + _limit_detail(resp)
        )
    return _ok(resp)


@mcp.tool(annotations=ToolAnnotations(title="Save User Dataset", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True))
@guide("""
    Returns {dataset_id, dataset_name, saved_query_id, task_name ("ds:{email}:{name}"), cron, format, date_mode, schema: [{name, pg_type}], feed_fields, latest_url, placeholder_id_to_poll, build_task_id}.
    `latest_url` is THE feed URL to give the user (RSS reader, syndication poller, Excel / Google Sheets web import). Without a password anyone with the link can read it. With one, readers send it with HTTP Basic auth (any username) and get a 401 without it; Google Sheets import functions can't send a password, and research report links inside the feed still open without it. Saving again without a password keeps the current one; apply_dataset_password sets or changes it later. Never invent a password, repeat it, or put it in a URL: the user chooses it and tells their readers. latest_url returns 404 until the first build writes a file; with build_now that usually takes minutes. A dashboard reads the published file through get_user_dataset_file, never a replay of saved_query_id. `feed_fields` (rss/atom) shows which column fills each item field {title, link, description, pub_date, guid}: tell the user if one fell back (null). list_user_datasets(dataset_name=...) shows last_build_status.
    Cron: any valid expression (hourly, every 30 minutes, ranges), but one expression can't give each hour a different minute: for 9:30 and 20:00 offer "0,30 9,20 * * *" or two datasets.
    RSS items carry <company:symbol>EXCHANGE:TICKER</company:symbol> (from company_symbol / ticker_exchange, else symbol plus its exchange; BARC.L -> LSE:BARC), up to 10 <category> tags (from categories, category, event_type, document_type, doc_type, sector, industry), one item per guid, a "Research" link to research_url (atom: rel="related" too), and a "Source: Flexreport Finance" line; the channel title is "Flexreport Finance: <name>". `research_url` exists only for the feed's readers: never call it, build one, or offer it as a download route.
    New items are reviewed before publishing, up to 40 per build (on a large first build the rest publish as queried and are reviewed on later builds; a failed review publishes the items as queried). The review can correct text from stored sources (a cut-off sentence, a missing fiscal period), add a one-line caveat, or hold an item out (junk, misattributed, off-topic, materially wrong). Links, GUIDs, tickers and dates are never changed, and no figure is published that isn't in the stored data. So a file can hold fewer rows than the query returns, and an item published unreviewed can later be corrected or withdrawn.
    The build schedule appears in the scheduled-task list as `task_name`; removing that schedule stops the builds but keeps the files; delete_user_data_feed removes the dataset entirely.
""")
async def save_user_dataset(
    ctx: Context,
    draft_id: Annotated[str, Field(description="draft_id from draft_custom_dataset.")],
    query_token: Annotated[
        str,
        Field(description='Token of the draft option the user chose.'),
    ],
    dataset_name: Annotated[
        str,
        Field(description='3 to 64 lowercase letters, digits, _ or -.',
              pattern=r"^[a-z0-9][a-z0-9_-]{2,63}$"),
    ],
    date_mode: Annotated[
        Literal["rolling", "snapshot"],
        Field(description='rolling moves the dates forward each run; snapshot keeps them.'),
    ],
    cron: Annotated[
        str,
        Field(description='Schedule as a 5-field cron, New York time.'),
    ],
    format: Annotated[
        DatasetFormat,
        Field(description='File format.'),
    ] = "parquet",
    build_now: Annotated[
        bool,
        Field(description="Build the first file right away (default) instead of waiting for the cron."),
    ] = True,
    password: Annotated[
        Optional[str],
        Field(description="Password the user chose for the feed's readers (8 to 72 plain ASCII characters). "
                          "Only if the user gives one; never make one up. Omit to keep the current one.",
              json_schema_extra=_PASSWORD_SCHEMA),
    ] = None,
) -> SaveUserDatasetResult:
    """Schedule a drafted data feed and publish it. Without a password anyone with the feed link can read it; with one, readers must send it. Its report links open without signing in either way. Confirm first."""
    body: dict[str, Any] = {
        "draft_id": draft_id,
        "query_token": query_token,
        "dataset_name": dataset_name,
        "date_mode": date_mode,
        "cron": cron,
        "format": format,
        "build_now": build_now,
    }
    if password is not None:
        _check_password(password)
        body["password"] = password
    return _ok_secret(await _send(ctx, "POST", "/save-user-dataset", json=body), password)


@mcp.tool(annotations=ToolAnnotations(title="List User Datasets", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {count, datasets: [{name, user_request, output_schema, file_format, date_mode, cron, task_name, last_built_at, last_build_status, last_row_count, latest_url, password_protected, files: [{run_date, published_at, url}]}]}.
`password_protected`: false = anyone with latest_url can read the feed. true = readers send the feed's password with HTTP Basic auth (any username) and get a 401 without it; Google Sheets import functions can't send one. The password is never shown: the user has it.
New items are reviewed before publishing, up to 40 per build (on a large first build the rest publish as queried and are reviewed on later builds; a failed review publishes the items as queried). The review can correct text from stored sources (a cut-off sentence, a missing fiscal period), add a one-line caveat, or hold an item out (junk, misattributed, off-topic, materially wrong). Links, GUIDs, tickers and dates are never changed, and no figure is published that isn't in the stored data. So a file can hold fewer rows than the query returns, and an item published unreviewed can later be corrected or withdrawn.
Rows with a symbol or ticker carry `research_url`, the feed readers' sign-in-free research link (it opens without the feed password too): never call it or offer it as a download (the user's own reports come from get_latest_report).

`last_build_status`: written, unchanged (same rows, no new file), empty, too_large (over 500k rows), schema_drift (columns no longer match: re-draft and re-save under the same name) or failed. The result carries a `guide`.""")
async def list_user_datasets(
    ctx: Context,
    dataset_name: Annotated[
        Optional[str],
        Field(description="One dataset by name; all of the user's when omitted."),
    ] = None,
    start_date: Annotated[
        Optional[str],
        Field(description="First build date (YYYY-MM-DD, ET) of the files to list.", pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ] = None,
    end_date: Annotated[
        Optional[str],
        Field(description="Last build date (YYYY-MM-DD, ET) of the files to list.", pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ] = None,
    latest_only: Annotated[
        bool,
        Field(description="True (default) = newest file per build date; false = every version."),
    ] = True,
) -> ListUserDatasetsResult:
    """List the user's data feeds, their status and file links."""
    if start_date and end_date and end_date < start_date:
        raise ToolError(f"end_date {end_date} is before start_date {start_date}.")
    params: dict[str, Any] = {"latest_only": latest_only}
    if dataset_name:
        params["dataset_name"] = dataset_name
    if start_date:
        params["start_date"] = start_date
    if end_date:
        params["end_date"] = end_date
    return _ok(await _send(ctx, "GET", "/list-user-datasets", params=params))


# Formats get_user_dataset_file can turn into rows; parquet and xlsx are binary and go to
# the user as a link instead.
_READABLE_FORMATS = ("json", "jsonl", "csv", "tsv", "xml", "rss", "atom")
_RSS_COMPANY_NS = "{http://purl.org/rss/1.0/modules/company}"
_ATOM_NS = "{http://www.w3.org/2005/Atom}"


# the writer's "<p>Research: <a href="...">...</a></p>" line in an rss item's description
_RSS_RESEARCH_LINK = re.compile(r'Research:\s*<a href="([^"]+)"')


def _rss_research_url(description: Optional[str]) -> Optional[str]:
    match = _RSS_RESEARCH_LINK.search(description or "")
    return html.unescape(match.group(1)) if match else None


def _parse_dataset_file(fmt: str, body: bytes) -> tuple[list[dict[str, Any]], Optional[str]]:
    """(rows, published_at) from a published dataset file, as the backend's writers lay it out."""
    text = body.decode("utf-8")
    if fmt == "json":
        rows = json.loads(text)
    elif fmt == "jsonl":
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    elif fmt in ("csv", "tsv"):
        rows = list(csv.DictReader(io.StringIO(text), delimiter="," if fmt == "csv" else "\t"))
    elif fmt == "xml":
        root = ET.fromstring(body)
        return [{child.tag: child.text for child in row} for row in root.findall("row")], root.get("published_at")
    elif fmt == "rss":
        channel = ET.fromstring(body).find("channel")
        rows = [{
            "title": item.findtext("title"),
            "link": item.findtext("link"),
            "description": item.findtext("description"),
            "pub_date": item.findtext("pubDate"),
            "guid": item.findtext("guid"),
            "categories": [c.text for c in item.findall("category")],
            "company_symbols": [s.text for s in item.findall(f"{_RSS_COMPANY_NS}symbol")],
            "research_url": _rss_research_url(item.findtext("description")),
        } for item in channel.findall("item")]
        return rows, channel.findtext("lastBuildDate")
    else:  # atom
        root = ET.fromstring(body)
        rows = []
        for entry in root.findall(f"{_ATOM_NS}entry"):
            links = {l.get("rel", "alternate"): l.get("href") for l in entry.findall(f"{_ATOM_NS}link")}
            rows.append({
                "title": entry.findtext(f"{_ATOM_NS}title"),
                "link": links.get("alternate"),
                "description": entry.findtext(f"{_ATOM_NS}content") or entry.findtext(f"{_ATOM_NS}summary"),
                "pub_date": entry.findtext(f"{_ATOM_NS}updated"),
                "guid": entry.findtext(f"{_ATOM_NS}id"),
                "categories": [c.get("term") for c in entry.findall(f"{_ATOM_NS}category")],
                "company_symbols": [],
                "research_url": links.get("related"),
            })
        return rows, root.findtext(f"{_ATOM_NS}updated")
    # json / jsonl / csv / tsv rows carry the build's published_at column
    stamps = [str(r["published_at"]) for r in rows if isinstance(r, dict) and r.get("published_at")]
    return rows, max(stamps) if stamps else None


@mcp.tool(
    annotations=ToolAnnotations(title="Get User Dataset File", readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    # structured_output=False: a whole file of rows would be sent twice (text + structuredContent).
    structured_output=False,
)
@compact_output
@guide("""Returns {dataset_name, format, version, published_at, row_count, rows}. Quote
`published_at` as the data's as-of. A file over the server's size cap errors instead
of returning — use the user's own reader on latest_url for that one (sending the
feed's password if it has one). A password-protected feed's newest file is read through
its presigned file link, since latest_url needs the password.""")
async def get_user_dataset_file(
    ctx: Context,
    dataset_name: Annotated[str, Field(description="The dataset's `name`, as list_user_datasets shows it.")],
    version: Annotated[
        Optional[str],
        Field(description="Omit for the newest file. Else a build date (YYYY-MM-DD, its newest file) or a file's "
                          "exact `published_at` from list_user_datasets."),
    ] = None,
) -> UserDatasetFileResult:
    """Read the rows of one of the user's published data feeds."""
    params: dict[str, Any] = {"dataset_name": dataset_name, "latest_only": True}
    if version:
        params.update(start_date=version[:10], end_date=version[:10], latest_only=len(version) == 10)
    listing = _ok(await _send(ctx, "GET", "/list-user-datasets", params=params))
    dataset = next((d for d in listing.get("datasets") or [] if d.get("name") == dataset_name), None)
    if dataset is None:
        raise ToolError(f"No dataset named {dataset_name!r}; list_user_datasets shows the user's datasets.")
    fmt = dataset.get("file_format")
    protected = bool(dataset.get("password_protected"))
    # what the user's own reader needs to open latest_url
    reader_note = " (it needs the feed's password, sent with HTTP Basic auth, any username)" if protected else ""
    if fmt not in _READABLE_FORMATS:
        raise ToolError(f"{dataset_name} is published as {fmt}, which can't be parsed here; give the user its "
                        f"latest_url: {dataset.get('latest_url')}{reader_note}")

    files = dataset.get("files") or []
    if version:
        match = next((f for f in files if version in (f.get("published_at"), f.get("run_date"))), None)
        if match is None:
            raise ToolError(f"{dataset_name} has no file for version {version!r}; list_user_datasets(dataset_name=..., "
                            "latest_only=false) lists its versions.")
        url = match["url"]
    elif protected:
        # latest_url answers 401 without the feed's password, which is never sent here:
        # read the newest published file through its presigned link instead.
        newest = max((f for f in files if f.get("url")), key=lambda f: str(f.get("published_at") or ""), default=None)
        if newest is None:
            raise ToolError(f"{dataset_name} has no published file yet (last_build_status: "
                            f"{dataset.get('last_build_status')}); the first build writes it.")
        url = newest["url"]
    else:
        url = dataset.get("latest_url")
        if not url:
            raise ToolError(f"{dataset_name} has no latest_url yet.")

    # No Authorization header: latest_url is keyed by its own signature, and a presigned S3
    # link rejects a second auth mechanism.
    try:
        resp = await _request_capped("GET", url, {}, MAX_RESPONSE_BYTES)
    except Exception as e:
        raise ToolError(f"Could not fetch {dataset_name}'s file: {e}")
    if isinstance(resp, int):
        raise ToolError(f"{dataset_name}'s file is over {MAX_RESPONSE_BYTES // 1_000_000} MB, too large to return "
                        f"here; give the user its latest_url for their own reader{reader_note}.")
    if resp.status_code == 404:
        raise ToolError(f"{dataset_name} has no published file yet (last_build_status: "
                        f"{dataset.get('last_build_status')}); the first build writes it.")
    if resp.status_code >= 400:
        raise ToolError(f"Fetching {dataset_name}'s file returned HTTP {resp.status_code}.")

    try:
        rows, published_at = _parse_dataset_file(fmt, resp.content)
    except Exception as e:
        raise ToolError(f"Could not parse {dataset_name}'s {fmt} file: {e}")
    return UserDatasetFileResult(
        dataset_name=dataset_name,
        format=fmt,
        version=version or "latest",
        published_at=published_at,
        row_count=len(rows),
        rows=rows,
    )


@mcp.tool(annotations=ToolAnnotations(title="Apply Dataset Password", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
@guide("""Returns {msg, dataset_id, password_protected}.
The feed's latest_url, schedule and files stay the same. Its readers now send the password
with HTTP Basic auth (any username); without it latest_url answers 401, so existing readers
stop updating until the user gives them the password. Google Sheets import functions can't
send a password; RSS readers and Excel / Power Query with Basic auth can. Research report
links inside the feed still open without the password.
The password is the user's choice: never make one up, repeat it, store it or put it in a
URL. Changing it is another apply_dataset_password call. A password can't be removed: the
only way back to an open feed is delete_user_data_feed and save_user_dataset again, which
gives the feed a new latest_url.
Errors: 404 = the user has no dataset of that name; 422 = the password was refused (8 to 72
plain ASCII characters): ask the user for another; 503 = not saved, call again with the same
arguments.""")
async def apply_dataset_password(
    ctx: Context,
    dataset_name: Annotated[str, Field(description="The dataset's `name`, as list_user_datasets shows it.")],
    password: Annotated[
        str,
        Field(description="Password the user chose (8 to 72 plain ASCII characters). Never make one up.",
              json_schema_extra=_PASSWORD_SCHEMA),
    ],
) -> ApplyDatasetPasswordResult:
    """Set or change the password readers of one of the user's data feeds must send. Current readers get a 401 until they send it. Confirm first."""
    _check_password(password)
    return _ok_secret(await _send(ctx, "PATCH", "/apply-dataset-password", params={"dataset_name": dataset_name},
                                  json={"password": password}), password)


@mcp.tool(annotations=ToolAnnotations(title="Delete User Data Feed", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
@guide("""Returns {msg, dataset_id, schedule_deleted, files_deleted, saved_query_deleted}.
Errors: 404 = the user has no dataset of that name; 503 = a step failed partway —
call again with the same name (every step is safe to repeat).""")
async def delete_user_data_feed(
    ctx: Context,
    dataset_name: Annotated[str, Field(description="The dataset's `name`, as list_user_datasets shows it.")],
) -> DeleteUserDataFeedResult:
    """Permanently delete a data feed, its files and its links. Confirm first."""
    return _ok(await _send(ctx, "DELETE", "/delete-user-data-feed", params={"dataset_name": dataset_name}))
