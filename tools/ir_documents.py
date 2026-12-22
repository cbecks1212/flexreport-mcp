"""Investor-relations document tools: list a company's IR decks, read the analyst's take on them, read a deck's pages,
read the financial tables extracted from its decks."""

import re
from typing import Annotated, Any, Optional

from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from core import _error_text, _is_error, _ok, _send, compact_output, guide, mcp
from schemas.ir_documents import IrContentResult, IrDocumentAnalysisResult, IrDocumentsResult


# A ticker: letters and digits, with "." or "-" for share classes (BRK.B, BF-B). Surrounding
# whitespace is allowed here and stripped before the call.
_TICKER_PATTERN = r"^\s*[A-Za-z0-9][A-Za-z0-9.\-]{0,14}\s*$"
# Matches the API: an http(s) URL with no whitespace, at most 2048 characters.
_URL_PATTERN = r"^https?://\S+$"
_URL_MAX_LENGTH = 2048
# page_number_url is document_url + "#page=N"; the backend keys content on document_url.
_PAGE_FRAGMENT = re.compile(r"#page=\d+$")


def _payload(resp: Any, path: str) -> Any:
    """The backend's JSON, with a per-minute 429 (and, via _ok, a quota 429, 401 and every other
    error) raised as a ToolError."""
    if _is_error(resp) and resp.get("limit") == "rate_limit":
        raise ToolError(f"{path} is rate-limited to 100 requests/minute per user. " + _error_text(resp))
    return _ok(resp)


def _rows(resp: Any, path: str) -> list:
    """The backend's list, with 429 (and, via _ok, 401 and every other error) raised as a ToolError."""
    rows = _payload(resp, path)
    if not isinstance(rows, list):
        raise ToolError(f"Unexpected {path} response: {str(rows)[:500]}")
    return rows


@mcp.tool(annotations=ToolAnnotations(title="List IR Documents", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "count", "rows", "note"}, newest first. A row is {document_url,
symbol, title, doc_type, fiscal_year, fiscal_period, published_date, page_count,
content_type, source_url, last_updated}. `document_url` is the stored copy that
get_ir_document_content takes; `source_url` is where the company published it. They are
not interchangeable.

An empty result means no stored documents, not necessarily that the company publishes
none: `note` is set only then.""")
async def list_ir_documents(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AVNW\".", pattern=_TICKER_PATTERN)],
    limit: Annotated[
        int,
        Field(description="Most recent documents to return (1-100, default 10).", ge=1, le=100),
    ] = 10,
) -> IrDocumentsResult:
    """List a company's investor presentations."""
    symbol = symbol.strip().upper()
    rows = _rows(await _send(ctx, "POST", "/ir-document", json={"symbol": symbol, "limit": limit}), "/ir-document")
    note = None
    if not rows:
        note = (f"No IR documents stored for {symbol}. That is not proof the company publishes none: the symbol "
                "may be outside coverage or its decks not yet collected.")
    return IrDocumentsResult(symbol=symbol, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get IR Document Analysis", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"symbol", "count", "rows", "note"}, one row per deck. A row is {symbol,
document_url, source_url, title, doc_type, document_date, summary, key_takeaways,
reported_metrics, guidance_commentary, flags, cited_pages, page_number_url,
last_updated}.

These fields are a model's analysis of the deck, not quotes, so attribute them to the
analysis.

PROVENANCE: `cited_pages` lists the page numbers the analysis relied on, and
`page_number_url` gives a `document_url#page=N` link for each, in the same cited order.
Those links are the provenance for the analysis: WHEN YOU REPEAT A FIGURE OR CLAIM FROM
IT, CITE THE page_number_url link it came from. Both lists are empty when no pages were
cited, so say that analysis is uncited. To check a figure against the deck, call
get_ir_document_content(url=document_url) and read the matching `page_number`.

An empty result means no analyzed decks, not necessarily no decks: try
list_ir_documents. `note` is set only then.""")
async def get_ir_document_analysis(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AVNW\".", pattern=_TICKER_PATTERN)],
    limit: Annotated[
        int,
        Field(description="Most recent decks to return an analysis for (1-50, default 5).", ge=1, le=50),
    ] = 5,
) -> IrDocumentAnalysisResult:
    """Analysis of a company's recent investor presentations, with page links."""
    symbol = symbol.strip().upper()
    rows = _rows(
        await _send(ctx, "POST", "/ir-document-analysis", json={"symbol": symbol, "limit": limit}),
        "/ir-document-analysis",
    )
    note = None
    if not rows:
        note = (f"No analyzed IR decks for {symbol}. That is not proof it has no decks: list_ir_documents shows "
                "what is stored, and get_ir_document_content reads one directly.")
    return IrDocumentAnalysisResult(symbol=symbol, count=len(rows), rows=rows, note=note)


@mcp.tool(annotations=ToolAnnotations(title="Get IR Document Content", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {"url", "count", "pages", "note"}. A page is {page_number, page_number_url,
char_count, content}. Cite a page's `page_number_url` when you repeat anything from its
`content`.

An empty result usually means the url is not a stored document_url (a `source_url`
will not match): `note` is set only then.""")
async def get_ir_document_content(
    ctx: Context,
    url: Annotated[
        str,
        Field(description="A document_url returned by list_ir_documents or get_ir_document_analysis (an http(s) URL "
                          "with no whitespace, at most 2048 characters). Not the source_url.",
              pattern=_URL_PATTERN, max_length=_URL_MAX_LENGTH),
    ],
) -> IrContentResult:
    """Read the text of an investor presentation, page by page."""
    url = _PAGE_FRAGMENT.sub("", url)
    pages = _rows(await _send(ctx, "POST", "/ir-content", json={"url": url}), "/ir-content")
    note = None
    if not pages:
        note = ("No extracted pages for this url. Pass a document_url exactly as list_ir_documents or "
                "get_ir_document_analysis returned it, not the source_url.")
    return IrContentResult(url=url, count=len(pages), pages=pages, note=note)


@mcp.tool(
    annotations=ToolAnnotations(title="Get IR Financial Tables", readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    # Several decks of cell records; structured output would send the response twice.
    structured_output=False,
)
@compact_output
@guide("""Returns the backend response as is, nested symbol -> document -> page:
{SYMBOL: {"documents": [{document_url, fiscal_year, fiscal_period,
fiscal_reporting_period, pages: {page_number: [cell, ...]}}]}}. Each cell record
carries a `page_url` (the deck page it was read from) and a `column_label`. Values come
back as strings, exactly as extracted from the slide.

PERIODS: the period a cell refers to is in its `column_label`, NOT the document's
fiscal_year / fiscal_period, which only date the deck. One deck can show prior-period
comparisons and forward guidance side by side.

PROVENANCE: WHEN YOU REPEAT A FIGURE, CITE ITS `page_url`. To read the surrounding
slide text, call get_ir_document_content(url=document_url) and open that page.

An empty result means no extracted tables for those decks, not that the company
published none: try list_ir_documents.""")
async def get_ir_financial_tables(
    ctx: Context,
    symbol: Annotated[str, Field(description="Covered ticker, e.g. \"AVNW\".", pattern=_TICKER_PATTERN)],
    limit: Annotated[
        int,
        Field(description="Most recent documents to return tables for (1-50, default 5).", ge=1, le=50),
    ] = 5,
    fiscal_year: Annotated[
        Optional[list[int]],
        Field(description="Only documents for these fiscal years, e.g. [2026]. Omit for the most recent documents "
                          "of any year."),
    ] = None,
) -> dict:
    """Financial tables from a company's investor presentations. These are management's unaudited figures."""
    symbol = symbol.strip().upper()
    body: dict[str, Any] = {"symbol": symbol, "limit": limit}
    if fiscal_year is not None:
        body["fiscal_year"] = fiscal_year
    data = _payload(await _send(ctx, "POST", "/ir-financial-tables", json=body), "/ir-financial-tables")
    if not isinstance(data, dict):
        raise ToolError(f"Unexpected /ir-financial-tables response: {str(data)[:500]}")
    return data
