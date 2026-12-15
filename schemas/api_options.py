"""Enum values the API validates against, fetched from the API at startup.

The realtime event types, sectors and market-cap buckets change on the API side
(FR-049: data_update was added and biggest_gainer removed while the MCP still
hard-coded the old lists). Tool input schemas are built when the `tools` modules are
imported, so `load()` must run first (server.py calls it before `import tools`).

After `load()`, this module exposes, in the API's order:
  EventType   Literal of GET /list-realtime-event-options -> each item's event_type
  Sector      Literal of GET /get-sectors
  MarketCap   Literal of GET /list-marketcap-options

There is deliberately no fallback list: if the API cannot be reached after the
retries, `load()` raises and the server does not start with stale values.
"""

import logging
import time
from typing import Any, Literal

import httpx

import client

logger = logging.getLogger(__name__)

EVENT_TYPES_PATH = "/list-realtime-event-options"
SECTORS_PATH = "/get-sectors"
MARKET_CAPS_PATH = "/list-marketcap-options"

ATTEMPTS = 5
BACKOFF_SECONDS = 1.0  # doubles after each failed attempt: 1, 2, 4, 8
TIMEOUT_SECONDS = 15.0

_NAMES = ("EventType", "Sector", "MarketCap")
_loaded = False


def _strings(values: Any, path: str) -> list[str]:
    """A non-empty list of non-empty strings, de-duplicated in order, or ValueError."""
    if not isinstance(values, list) or not values:
        raise ValueError(f"{path}: expected a non-empty list, got {type(values).__name__}")
    if not all(isinstance(v, str) and v for v in values):
        raise ValueError(f"{path}: expected a list of non-empty strings")
    return list(dict.fromkeys(values))


def _fetch(http: httpx.Client) -> tuple[list[str], list[str], list[str]]:
    def get(path: str) -> Any:
        resp = http.get(path)
        resp.raise_for_status()
        return resp.json()

    options = get(EVENT_TYPES_PATH)
    if not isinstance(options, list) or not all(isinstance(o, dict) for o in options):
        raise ValueError(f"{EVENT_TYPES_PATH}: expected a list of objects")
    event_types = _strings([o.get("event_type") for o in options], EVENT_TYPES_PATH)
    sectors = _strings(get(SECTORS_PATH), SECTORS_PATH)
    market_caps = _strings(get(MARKET_CAPS_PATH), MARKET_CAPS_PATH)
    return event_types, sectors, market_caps


def load(*, transport: httpx.BaseTransport | None = None, attempts: int = ATTEMPTS,
         backoff: float = BACKOFF_SECONDS) -> None:
    """Fetch the three lists from client.API_BASE_URL (public endpoints, no auth) and
    build EventType, Sector and MarketCap. Retries `attempts` times with exponential
    backoff, then raises RuntimeError.

    Loads once per process: later calls are no-ops, so a caller that loaded first
    (e.g. the test suite, with a mock `transport`) is not overridden by server.py.
    """
    global _loaded, EventType, Sector, MarketCap
    if _loaded:
        return
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with httpx.Client(base_url=client.API_BASE_URL, timeout=TIMEOUT_SECONDS, transport=transport) as http:
                event_types, sectors, market_caps = _fetch(http)
            break
        except (httpx.HTTPError, ValueError) as exc:  # ValueError covers invalid JSON too
            last_error = exc
            logger.warning("api_options: attempt %d/%d failed: %s", attempt, attempts, exc)
            if attempt < attempts:
                time.sleep(backoff * 2 ** (attempt - 1))
    else:
        raise RuntimeError(
            f"Could not load event types, sectors and market caps from {client.API_BASE_URL} "
            f"after {attempts} attempts: {last_error}"
        ) from last_error

    EventType = Literal[tuple(event_types)]  # type: ignore[valid-type]
    Sector = Literal[tuple(sectors)]  # type: ignore[valid-type]
    MarketCap = Literal[tuple(market_caps)]  # type: ignore[valid-type]
    _loaded = True
    logger.info("api_options: loaded %d event types, %d sectors, %d market caps from %s",
                len(event_types), len(sectors), len(market_caps), client.API_BASE_URL)


def __getattr__(name: str) -> Any:
    """Fail clearly when a tools module is imported before load()."""
    if name in _NAMES:
        raise RuntimeError(f"schemas.api_options.{name} is not loaded yet: call schemas.api_options.load() "
                           "before importing the tools modules (server.py does).")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
