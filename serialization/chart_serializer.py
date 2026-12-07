"""
Chart Serializer

Builds backend-driven chart specifications from simulation and
analytics results.  Each chart is a dictionary of semantic traces
that the frontend maps to Plotly styles.

Trace types
-----------
line              Primary data line (e.g. Close price)
indicator_line    Technical indicator overlay (SMA, EMA, …)
benchmark_line    Buy & Hold reference line
area              Filled area chart (drawdown)
execution_marker  Trade entry / exit marker (buy, sell_signal,
                  stop_loss, take_profit)
"""

import math

import pandas as pd

from strategy import STRATEGY_CLASS_REGISTRY
from utils.logger import get_logger

logger = get_logger(__name__)


def _safe_tolist(series: pd.Series) -> list:
    """Convert a Series to a list, replacing NaN/Inf with None."""
    return [
        None if isinstance(v, float) and (math.isnan(v) or math.isinf(v)) else v
        for v in series
    ]

_NON_INDICATOR_COLUMNS = frozenset([
    "Date", "Open", "High", "Low", "Close", "Volume",
    "Signal", "Cash", "Shares", "Holdings Value",
    "Portfolio Value", "Position",
])

_INDICATOR_PREFIXES = (
    "SMA",
    "EMA",
    "RSI",
    "MACD",
    "BB",
)


def build_charts(
    portfolio_history: pd.DataFrame,
    trade_history: pd.DataFrame,
    analytics_history: pd.DataFrame,
    indicator_metadata: list = None,
) -> dict:
    """
    Build chart specifications for the backtest dashboard.

    Returns a dict with keys ``price_chart``, ``equity_chart``,
    and ``drawdown_chart``, each containing a list of traces.
    """

    if indicator_metadata is None:
        indicator_metadata = []

    return {
        "price_chart": _build_price_chart(
            portfolio_history, trade_history, indicator_metadata
        ),
        "equity_chart": _build_equity_chart(analytics_history),
        "drawdown_chart": _build_drawdown_chart(analytics_history),
    }


# ── Price Chart ──────────────────────────────────────────────


def _build_price_chart(
    portfolio_history: pd.DataFrame,
    trade_history: pd.DataFrame,
    indicator_metadata: list,
) -> dict:
    """
    Build the price chart specification.

    Includes close price, indicator overlays, execution markers,
    and subplot layout for indicators that need separate y-axes.
    """

    history = portfolio_history.reset_index()
    date_column = _resolve_date_column(history)
    dates = _dates_to_strings(history[date_column])

    traces = []

    ohlc_columns = {"Open", "High", "Low", "Close"}
    if ohlc_columns.issubset(history.columns):
        traces.append({
            "id": "ohlc",
            "type": "candlestick",
            "name": "Price",
            "subplot": "main",
            "x": dates,
            "open": _safe_tolist(history["Open"]),
            "high": _safe_tolist(history["High"]),
            "low": _safe_tolist(history["Low"]),
            "close": _safe_tolist(history["Close"]),
        })
    elif "Close" in history.columns:
        traces.append({
            "id": "close",
            "type": "line",
            "name": "Close",
            "subplot": "main",
            "x": dates,
            "y": _safe_tolist(history["Close"]),
        })

    traces.extend(
        _build_indicator_traces(history, dates, indicator_metadata)
    )

    traces.extend(
        _build_signal_markers(history, date_column)
    )

    traces.extend(
        _build_execution_markers(trade_history, history)
    )

    subplots = _build_subplot_layout(indicator_metadata)

    return {"traces": traces, "subplots": subplots}


def _build_subplot_layout(indicator_metadata: list) -> list:
    """
    Build subplot layout from indicator metadata.

    Returns a list of subplot definitions with id, height_ratio,
    and optional y_range.
    """

    subplots = [{"id": "main", "height_ratio": 3}]

    seen_subplot_ids = set()

    for indicator in indicator_metadata:
        if indicator.display != "subplot":
            continue

        subplot_id = indicator.subplot_id or indicator.column.lower()

        if subplot_id in seen_subplot_ids:
            continue

        seen_subplot_ids.add(subplot_id)

        subplot_def = {
            "id": subplot_id,
            "height_ratio": 1,
        }

        if indicator.y_range:
            subplot_def["y_range"] = indicator.y_range

        subplots.append(subplot_def)

    return subplots


def _build_indicator_traces(
    history: pd.DataFrame,
    dates: list,
    indicator_metadata: list,
) -> list[dict]:
    """
    Build indicator traces from metadata or fallback to prefix detection.
    """

    traces = []

    if indicator_metadata:
        for indicator in indicator_metadata:
            column = indicator.column
            if column not in history.columns:
                continue

            values = _safe_tolist(history[column])

            if indicator.display == "subplot":
                subplot = indicator.subplot_id or column.lower()
            else:
                subplot = "main"

            trace = {
                "id": column.lower().replace(" ", "_"),
                "type": "indicator_line",
                "name": indicator.name,
                "subplot": subplot,
                "x": dates,
                "y": values,
                "display": indicator.display,
            }

            if indicator.y_range:
                trace["y_range"] = indicator.y_range

            traces.append(trace)

    else:
        for column in history.columns:
            if _is_indicator_column(column):
                values = _safe_tolist(history[column])
                traces.append({
                    "id": column.lower().replace(" ", "_"),
                    "type": "indicator_line",
                    "name": column,
                    "subplot": "main",
                    "x": dates,
                    "y": values,
                    "display": "overlay",
                })

    return traces


def _is_indicator_column(column: str) -> bool:
    """Return True if the column is a technical indicator."""

    if column in _NON_INDICATOR_COLUMNS:
        return False

    return any(column.startswith(prefix) for prefix in _INDICATOR_PREFIXES)


def _build_signal_markers(
    portfolio_history: pd.DataFrame,
    date_column: str,
) -> list[dict]:
    """
    Build signal marker traces from the portfolio history.

    These show every BUY / SELL signal the strategy generated,
    regardless of whether the signal was actually executed.
    """

    if "Signal" not in portfolio_history.columns:
        return []

    markers = []

    buy_rows = portfolio_history[portfolio_history["Signal"] == "BUY"]
    if not buy_rows.empty:
        markers.append({
            "id": "buy_signal",
            "type": "signal_marker",
            "category": "buy",
            "subplot": "main",
            "group": "signals",
            "name": "BUY Signal",
            "x": _dates_to_strings(buy_rows[date_column]),
            "y": _safe_tolist(buy_rows["Close"]),
        })

    sell_rows = portfolio_history[portfolio_history["Signal"] == "SELL"]
    if not sell_rows.empty:
        markers.append({
            "id": "sell_signal",
            "type": "signal_marker",
            "category": "sell",
            "subplot": "main",
            "group": "signals",
            "name": "SELL Signal",
            "x": _dates_to_strings(sell_rows[date_column]),
            "y": _safe_tolist(sell_rows["Close"]),
        })

    return markers


def _build_execution_markers(
    trade_history: pd.DataFrame,
    portfolio_history: pd.DataFrame,
) -> list[dict]:
    """
    Build execution marker traces from the completed trade history.

    Returns up to four marker traces: buy executions, sell-signal
    exits, stop-loss exits, and take-profit exits.
    """

    required_columns = {"entry_date", "entry_price", "exit_date", "exit_price", "exit_reason"}

    if trade_history.empty or not required_columns.issubset(trade_history.columns):
        return []

    markers = []

    entry_dates = _dates_to_strings(trade_history["entry_date"])
    entry_prices = _safe_tolist(trade_history["entry_price"])

    if entry_dates:
        markers.append({
            "id": "buy_executed",
            "type": "execution_marker",
            "category": "buy",
            "subplot": "main",
            "group": "executions",
            "name": "BUY Executed",
            "x": entry_dates,
            "y": entry_prices,
        })

    exit_categories = {
        "signal": ("sell_signal_exit", "sell_signal", "SELL (Signal)"),
        "stop_loss": ("stop_loss_exit", "stop_loss", "Stop Loss"),
        "take_profit": ("take_profit_exit", "take_profit", "Take Profit"),
    }

    for reason, (trace_id, category, label) in exit_categories.items():
        subset = trade_history[trade_history["exit_reason"] == reason]

        if subset.empty:
            continue

        markers.append({
            "id": trace_id,
            "type": "execution_marker",
            "category": category,
            "subplot": "main",
            "group": "executions",
            "name": label,
            "x": _dates_to_strings(subset["exit_date"]),
            "y": _safe_tolist(subset["exit_price"]),
        })

    return markers


# ── Equity Chart ─────────────────────────────────────────────


def _build_equity_chart(
    analytics_history: pd.DataFrame,
) -> dict:
    """
    Build the equity chart specification.

    Includes strategy equity curve and buy-and-hold benchmark.
    """

    history = analytics_history.reset_index()
    date_column = _resolve_date_column(history)
    dates = _dates_to_strings(history[date_column])

    traces = [
        {
            "id": "strategy",
            "type": "line",
            "name": "Strategy",
            "x": dates,
            "y": _safe_tolist(history["Portfolio Value"]),
        },
        {
            "id": "benchmark",
            "type": "benchmark_line",
            "name": "Buy & Hold",
            "x": dates,
            "y": _safe_tolist(history["Buy & Hold Value"]),
        },
    ]

    return {"traces": traces}


# ── Drawdown Chart ───────────────────────────────────────────


def _build_drawdown_chart(
    analytics_history: pd.DataFrame,
) -> dict:
    """
    Build the drawdown chart specification.
    """

    history = analytics_history.reset_index()
    date_column = _resolve_date_column(history)
    dates = _dates_to_strings(history[date_column])

    drawdown_column = _resolve_drawdown_column(history)
    drawdown_values = _safe_tolist(history[drawdown_column]) if drawdown_column else []

    traces = [
        {
            "id": "drawdown",
            "type": "area",
            "name": "Drawdown",
            "x": dates,
            "y": drawdown_values,
        },
    ]

    return {"traces": traces}


# ── Helpers ──────────────────────────────────────────────────


def _resolve_date_column(df: pd.DataFrame) -> str:
    """
    Find the date column name after a reset_index.

    The production DataFrames use an index named "Date".
    Fallback to the first column for test fixtures that
    have an unnamed index (reset_index creates "index").
    """

    if "Date" in df.columns:
        return "Date"

    return df.columns[0]


def _resolve_drawdown_column(df: pd.DataFrame) -> str | None:
    """
    Find the drawdown column after a reset_index.

    Production analytics DataFrames have both "Drawdown" (absolute)
    and "Drawdown %" columns.  Return "Drawdown" when available,
    fall back to "Drawdown %", or None.
    """

    if "Drawdown" in df.columns:
        return "Drawdown"

    if "Drawdown %" in df.columns:
        return "Drawdown %"

    return None


def _dates_to_strings(series: pd.Series) -> list[str]:
    """Convert a datetime series to ISO-format strings."""

    return [
        d.isoformat() if hasattr(d, "isoformat") else str(d)
        for d in series
    ]


# ── Comparison Charts ────────────────────────────────────────


_COMPARISON_COLORS = [
    "#2196F3",  # Blue
    "#FF9800",  # Orange
    "#4CAF50",  # Green
    "#F44336",  # Red
    "#9C27B0",  # Purple
    "#009688",  # Teal
]


def _strategy_label(strategy_dict: dict) -> str:
    """
    Build a human-readable label from a strategy echo dict.

    Mirrors the frontend's ``getStrategyLabel()`` logic so that
    backend-driven chart legends match the compare matrix headers.
    """

    strategy_type = strategy_dict["type"]
    cls = STRATEGY_CLASS_REGISTRY.get(strategy_type)
    label = cls.ui_metadata()["label"] if cls else strategy_type
    param_values = "/".join(str(v) for v in strategy_dict["parameters"].values())
    return f"{label} ({param_values})"


def build_comparison_charts(
    strategy_results: list,
    benchmark: dict | None = None,
) -> dict:
    """
    Build chart specs for the comparison dashboard.

    Returns ``equity_chart`` and ``drawdown_chart`` with
    all strategies overlaid as separate traces.

    Parameters
    ----------
    strategy_results : list[dict]
        Serialized per-strategy results (each with ``success``,
        ``strategy``, and ``analytics_history`` keys).
    benchmark : dict | None
        Top-level benchmark dict with ``portfolio_history``.
    """

    return {
        "equity_chart": _build_compare_equity_chart(
            strategy_results, benchmark
        ),
        "drawdown_chart": _build_compare_drawdown_chart(
            strategy_results
        ),
    }


def _build_compare_equity_chart(strategy_results, benchmark):
    """Build an overlay equity chart with one line per strategy."""

    traces = []
    color_index = 0

    for i, result in enumerate(strategy_results):
        if not result["success"] or not result.get("analytics_history"):
            continue

        history = result["analytics_history"]
        traces.append({
            "id": f"strategy_{i}",
            "type": "line",
            "name": _strategy_label(result["strategy"]),
            "color": _COMPARISON_COLORS[color_index % len(_COMPARISON_COLORS)],
            "x": [r["Date"] for r in history],
            "y": [r.get("Portfolio Value") for r in history],
        })
        color_index += 1

    if benchmark and benchmark.get("portfolio_history"):
        bh = benchmark["portfolio_history"]
        traces.append({
            "id": "benchmark",
            "type": "benchmark_line",
            "name": "Buy & Hold",
            "x": [r["Date"] for r in bh],
            "y": [r.get("Buy & Hold Value") for r in bh],
        })

    return {"traces": traces}


def _build_compare_drawdown_chart(strategy_results):
    """Build an overlay drawdown chart with one area per strategy."""

    traces = []
    color_index = 0

    for i, result in enumerate(strategy_results):
        if not result["success"] or not result.get("analytics_history"):
            continue

        history = result["analytics_history"]

        # Support both column names used in production.
        drawdown_key = "Drawdown"
        if drawdown_key not in history[0]:
            drawdown_key = "Drawdown %"

        traces.append({
            "id": f"drawdown_{i}",
            "type": "area",
            "name": _strategy_label(result["strategy"]),
            "color": _COMPARISON_COLORS[color_index % len(_COMPARISON_COLORS)],
            "x": [r["Date"] for r in history],
            "y": [r.get(drawdown_key) for r in history],
        })
        color_index += 1

    return {"traces": traces}
