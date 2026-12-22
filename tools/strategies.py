"""Strategy tools: portfolio optimization, stock picks, strategy track records."""

from typing import Annotated, Literal, Optional

from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from pydantic import Field

from core import _ok, _send, guide, mcp
from schemas.strategies import (
    OptimizeAccepted,
    OptimizeResult,
    StockPicksResult,
    StrategyPerformanceSummaryResult,
    StrategySwapsResult,
    StrategyTrackRecordResult,
)

RiskTolerance = Annotated[
    Optional[Literal["conservative", "balanced", "aggressive"]],
    Field(description="Which risk profile is marked as recommended; omit for the optimizer default."),
]


@mcp.tool(annotations=ToolAnnotations(title="Optimize Portfolio (Fast)", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def optimize_portfolio_default(
    ctx: Context,
    symbols: Annotated[
        list[str],
        Field(description="Tickers to optimize, e.g. [\"AAPL\", \"MSFT\", \"JNJ\"] (see list_options(\"tickers\")).",
              min_length=1),
    ],
    risk_tolerance: RiskTolerance = None,
) -> OptimizeResult:
    """Suggest portfolio weights for a list of stocks. Instant. Not investment advice."""
    return OptimizeResult.model_validate(_ok(await _send(
        ctx, "POST", "/optimize-symbols-non-llm",
        json={
            "symbols": symbols,
            "risk_tolerance": risk_tolerance,
        },
        require_auth=False,
    )))


@mcp.tool(annotations=ToolAnnotations(title="Optimize Portfolio (LLM-Curated)", readOnlyHint=False, destructiveHint=False, openWorldHint=False))
async def optimize_portfolio(
    ctx: Context,
    symbols: Annotated[
        list[str], Field(description="Tickers to score and optimize, e.g. [\"AAPL\", \"MSFT\", \"JNJ\"].", min_length=1)
    ],
    risk_tolerance: RiskTolerance = None,
    delivery: Annotated[
        Optional[str],
        Field(description="Result channel: \"dashboard\" (returned via get_task_status) or \"email\"."),
    ] = "dashboard",
) -> OptimizeAccepted:
    """Suggest portfolio weights using an AI review of the stocks. Slower, limit 10 per hour. Not investment advice."""
    return _ok(await _send(
        ctx, "POST", "/optimize-symbols",
        json={
            "symbols": symbols,
            "risk_tolerance": risk_tolerance,
            "delivery": delivery,
        },
    ))


@mcp.tool(annotations=ToolAnnotations(title="Get Stock Picks", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns `picks`, the holdings selected for the most recent rebalance date — the names
the backend's strategies are currently positioned in. Each pick is a record (ticker,
strategy, weight, rebalance date, and related fields; values are strings).
Synchronous and read-only — no auth required.""")
async def get_stock_picks(
    ctx: Context,
    strategy_name: Annotated[
        Optional[str],
        Field(description="Narrow to one strategy (e.g. \"momentum\", \"multi_signal\", \"fundamentals_smid\", "
                          "\"value_quality\"); omit for picks across all strategies."),
    ] = None,
) -> StockPicksResult:
    """Flexreport's current model stock picks. Not investment advice."""
    params = {"strategy_name": strategy_name} if strategy_name else None
    picks = _ok(await _send(
        ctx, "GET", "/get-stock-picks", params=params, require_auth=False
    ))
    return StockPicksResult(picks=picks)


# The four strategy books plus the pooled optimized book — the valid `strategy_name`
# values for the track-record / swap-ledger tools (backend rejects anything else).
StrategyBook = Literal[
    "momentum", "multi_signal", "fundamentals_smid", "value_quality", "pooled"
]


@mcp.tool(annotations=ToolAnnotations(title="Get Strategy Performance Summary", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
async def get_strategy_performance_summary(
    ctx: Context,
    amount: Annotated[
        float,
        Field(description="Dollar amount assumed invested at inception; scales growth_strategy / growth_sp."),
    ] = 1.0,
) -> StrategyPerformanceSummaryResult:
    """How each Flexreport stock strategy has performed against the S&P 500. Not investment advice."""
    rows = _ok(await _send(
        ctx, "GET", "/get-strategy-performance-summary",
        params={"amount": amount},
    ))
    return StrategyPerformanceSummaryResult(strategies=rows)


@mcp.tool(annotations=ToolAnnotations(title="Get Strategy Track Record", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns the realized performance of the book as actually held — chartable series
plus headline stats: {strategy_name, book, inception_date, amount_invested,
summary: {since_inception_return, sp_since_inception, excess_since_inception,
annualized_return, max_drawdown, sharpe, sp_sharpe, ytd_return, growth_strategy,
growth_sp, days_tracked, last_date},
series: [{date, strategy_cumulative, benchmark_cumulative, excess, strategy_ytd,
growth_strategy, growth_sp, sharpe_expanding, holdings_count}, ...]}.""")
async def get_strategy_track_record(
    ctx: Context,
    strategy_name: Annotated[
        StrategyBook, Field(description="One of the four strategies, or \"pooled\" (the pooled optimized book).")
    ],
    book: Annotated[
        Literal["llm", "mechanical"],
        Field(description="\"llm\" (LLM-curated selections) or \"mechanical\" (the raw quantitative screen, "
                          "no LLM overlay)."),
    ] = "llm",
    amount: Annotated[
        float, Field(description="Dollar amount assumed invested at inception; scales the growth-of-$ fields.")
    ] = 1.0,
) -> StrategyTrackRecordResult:
    """Daily performance history of one strategy against the S&P 500. Not investment advice."""
    return StrategyTrackRecordResult.model_validate(_ok(await _send(
        ctx, "GET", "/get-strategy-track-record",
        params={"strategy_name": strategy_name, "book": book, "amount": amount},
    )))


@mcp.tool(annotations=ToolAnnotations(title="Get Strategy Swap Ledger", readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guide("""Returns {strategy_name,
trades: [{symbol, action, event_date, window_end, still_open, name_return,
sp_return, excess}, ...] (newest first),
summary: {n_adds, n_drops, avg_add_excess_vs_sp, avg_drop_foregone_excess_vs_sp,
net_swap_value_add}}.""")
async def get_strategy_swaps(
    ctx: Context,
    strategy_name: Annotated[
        StrategyBook, Field(description="One of the four strategies, or \"pooled\" (the pooled optimized book).")
    ],
) -> StrategySwapsResult:
    """Stocks a strategy added or dropped, and how each did afterwards. Not investment advice."""
    return StrategySwapsResult.model_validate(_ok(await _send(
        ctx, "GET", "/get-strategy-swaps",
        params={"strategy_name": strategy_name},
    )))
