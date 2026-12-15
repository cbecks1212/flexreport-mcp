"""The value lists the API owns, loaded from the API when the server starts (FR-048).

Realtime event types, sectors and market-cap buckets are validated by the API, so the
tool schemas must offer exactly what it accepts. No copy of them lives in this repo:
`load()` GETs three public, unauthenticated endpoints from API_BASE_URL and builds
Literal types from the values, in the order the API returns them:

    EventType / EVENT_TYPES   GET /list-realtime-event-options  (each item's `event_type`)
    Sector    / SECTORS       GET /get-sectors
    MarketCap / MARKET_CAPS   GET /list-marketcap-options

server.py calls `load()` BEFORE importing the tools package; tool modules then do
`from schemas.api_options import EventType, Sector, MarketCap`. Reading those names
before `load()` has run raises, so no tool can be built against a missing list.

There is no fallback: a failed fetch is retried with backoff (5 tries over about a
minute) and then raised, so the container exits non-zero and ECS keeps the previous
task serving. A change to the API's lists reaches the MCP on its next restart.

Lives in schemas/ rather than tools/ so importing it registers no tool.
"""

import logging
import time
from typing import Any, Callable, Literal, Optional

import httpx

from client import API_BASE_URL

log = logging.getLogger(__name__)

# Per-request timeout for the startup fetch: short, so 5 tries stay near a minute.
FETCH_TIMEOUT = 10.0
# Sleeps between the 5 tries (4 + 8 + 16 + 32 = 60s).
RETRY_DELAYS = (4, 8, 16, 32)

# (key, endpoint, the value of one item of the response list)
_SOURCES: tuple[tuple[str, str, Callable[[Any], Any]], ...] = (
    ("event_types", "/list-realtime-event-options", lambda item: item["event_type"]),
    ("sectors", "/get-sectors", lambda item: item),
    ("market_caps", "/list-marketcap-options", lambda item: item),
)

# Filled once by load(); served by __getattr__ below.
_loaded: dict[str, Any] = {}
_NAMES = ("EVENT_TYPES", "SECTORS", "MARKET_CAPS", "EventType", "Sector", "MarketCap")


class ApiOptionsError(RuntimeError):
    """The option lists could not be loaded from the API (the server must not start)."""


def _values(client: httpx.Client, path: str, pick: Callable[[Any], Any]) -> tuple[str, ...]:
    resp = client.get(path)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list) or not data:
        raise ValueError(f"GET {path}: expected a non-empty list, got {str(data)[:200]}")
    values = [pick(item) for item in data]
    if not all(isinstance(v, str) and v for v in values):
        raise ValueError(f"GET {path}: expected non-empty strings, got {str(values)[:200]}")
    return tuple(dict.fromkeys(values))  # API order, duplicates dropped


def fetch_options(
    *,
    transport: Optional[httpx.BaseTransport] = None,
    delays: tuple[float, ...] = RETRY_DELAYS,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, tuple[str, ...]]:
    """GET the three lists: {"event_types", "sectors", "market_caps"} -> values in API order.

    Tries len(delays) + 1 times, sleeping delays[i] after failure i, then raises
    ApiOptionsError. `transport` and `sleep` are for tests.
    """
    attempts = len(delays) + 1
    for attempt in range(1, attempts + 1):
        try:
            with httpx.Client(base_url=API_BASE_URL, timeout=FETCH_TIMEOUT, transport=transport) as client:
                return {key: _values(client, path, pick) for key, path, pick in _SOURCES}
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            if attempt == attempts:
                raise ApiOptionsError(
                    f"Could not load event types / sectors / market caps from {API_BASE_URL} "
                    f"after {attempts} tries: {e}"
                ) from e
            delay = delays[attempt - 1]
            log.warning("API options fetch failed (try %d/%d): %s; retrying in %ss", attempt, attempts, e, delay)
            sleep(delay)
    raise AssertionError("unreachable")


def load(
    *,
    transport: Optional[httpx.BaseTransport] = None,
    delays: tuple[float, ...] = RETRY_DELAYS,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Fetch the lists and build the Literal types. Runs once; later calls are no-ops."""
    if _loaded:
        return
    fetched = fetch_options(transport=transport, delays=delays, sleep=sleep)
    event_types, sectors, market_caps = fetched["event_types"], fetched["sectors"], fetched["market_caps"]
    _loaded.update({
        "EVENT_TYPES": event_types,
        "SECTORS": sectors,
        "MARKET_CAPS": market_caps,
        "EventType": Literal[event_types],
        "Sector": Literal[sectors],
        "MarketCap": Literal[market_caps],
    })
    log.info("Loaded from %s: %d event types %s", API_BASE_URL, len(event_types), list(event_types))
    log.info("Loaded from %s: %d sectors %s", API_BASE_URL, len(sectors), list(sectors))
    log.info("Loaded from %s: %d market caps %s", API_BASE_URL, len(market_caps), list(market_caps))


def __getattr__(name: str) -> Any:
    if name in _NAMES:
        if not _loaded:
            raise ApiOptionsError(
                f"schemas.api_options.{name} read before load(): server.py must call "
                "api_options.load() before importing the tools package."
            )
        return _loaded[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
