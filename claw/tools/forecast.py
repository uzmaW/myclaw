"""Forecasting tool: extrapolate a numeric series with simple, backtested models.

Deliberately dependency-light (numpy + pandas only, both already required by the
data tools) so the forecasts run on the same laptop that runs the agent. Every
model is scored on a hold-out window before it is reported, and the winner is
stated together with its error so the model can quote real numbers.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from .base import ToolContext, ToolResult, tool
from .data import load_frame

METHODS = ("naive", "drift", "linear", "holt", "seasonal_naive")
BACKTEST_MIN_POINTS = 6


# ------------------------------------------------------------------ models
def _naive(series: list[float], horizon: int, period: int) -> list[float]:
    last = series[-1]
    return [last] * horizon


def _drift(series: list[float], horizon: int, period: int) -> list[float]:
    if len(series) < 2:
        return _naive(series, horizon, period)
    diffs = np.diff(np.asarray(series, dtype=float))
    slope = float(diffs.mean())
    last = series[-1]
    return [last + slope * (i + 1) for i in range(horizon)]


def _linear_fit(series: list[float], horizon: int, period: int):
    x = np.arange(len(series), dtype=float)
    y = np.asarray(series, dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    fitted = slope * x + intercept
    resid = y - fitted
    dof = max(len(series) - 2, 1)
    sigma = float(np.sqrt(float((resid**2).sum()) / dof))
    xbar = float(x.mean())
    sxx = float(((x - xbar) ** 2).sum()) or 1.0
    n = len(series)
    future = np.arange(n, n + horizon, dtype=float)
    preds = [float(slope * fx + intercept) for fx in future]
    bands = []
    for fx in future:
        se = sigma * math.sqrt(1.0 + 1.0 / n + (fx - xbar) ** 2 / sxx)
        bands.append(1.96 * se)
    return preds, bands, slope, intercept, sigma


def _linear(series: list[float], horizon: int, period: int) -> list[float]:
    return _linear_fit(series, horizon, period)[0]


def _holt(series: list[float], horizon: int, period: int) -> list[float]:
    alpha, beta = 0.3, 0.1
    level = series[0]
    trend = (series[1] - series[0]) if len(series) > 1 else 0.0
    for value in series[1:]:
        previous = level
        level = alpha * value + (1.0 - alpha) * (level + trend)
        trend = beta * (level - previous) + (1.0 - beta) * trend
    return [level + (i + 1) * trend for i in range(horizon)]


def _seasonal_naive(series: list[float], horizon: int, period: int) -> list[float]:
    if period < 2 or len(series) < period:
        return _naive(series, horizon, period)
    return [series[len(series) - period + (i % period)] for i in range(horizon)]


MODELS: dict[str, Callable[[list[float], int, int], list[float]]] = {
    "naive": _naive,
    "drift": _drift,
    "linear": _linear,
    "holt": _holt,
    "seasonal_naive": _seasonal_naive,
}


# ------------------------------------------------------------------ scoring
def _errors(actual: list[float], predicted: list[float]) -> tuple[float, float]:
    pairs = [(a, p) for a, p in zip(actual, predicted) if p is not None]
    if not pairs:
        return float("inf"), float("inf")
    mae = sum(abs(a - p) for a, p in pairs) / len(pairs)
    ratios = [abs(a - p) / abs(a) for a, p in pairs if abs(a) > 1e-9]
    mape = (sum(ratios) / len(ratios) * 100.0) if ratios else float("inf")
    return mae, mape


def _backtest(series: list[float], horizon: int, period: int) -> dict[str, dict[str, float]]:
    n = len(series)
    if n < BACKTEST_MIN_POINTS:
        return {}
    window = min(horizon, max(2, n // 4))
    train, actual = series[:-window], series[-window:]
    scores: dict[str, dict[str, float]] = {}
    for name, model in MODELS.items():
        try:
            preds = model(train, window, period)
        except Exception:  # noqa: BLE001 - a broken model must not kill the run
            continue
        mae, mape = _errors(actual, preds)
        scores[name] = {"mae": mae, "mape": mape}
    return scores


def _format_number(value: float) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    if abs(value) >= 1000:
        return f"{value:,.2f}"
    if abs(value) >= 1:
        return f"{value:,.2f}"
    return f"{value:,.4f}"


def _project_labels(labels: list[str], horizon: int) -> list[str]:
    """Extend a label column forward: '2026-01' -> 2026-02, ISO dates -> next dates."""
    if not labels:
        return []
    last = labels[-1]
    if all(len(lbl) == 7 and lbl[4] == "-" and lbl[:4].isdigit() for lbl in labels):
        try:
            year, month = int(last[:4]), int(last[5:7])
        except ValueError:
            return [f"step {i + 1}" for i in range(horizon)]
        out = []
        for i in range(horizon):
            total = (year * 12 + (month - 1)) + i + 1
            out.append(f"{total // 12:04d}-{total % 12 + 1:02d}")
        return out
    try:
        parsed = pd.to_datetime(pd.Series(labels), errors="coerce")
    except Exception:  # noqa: BLE001 - unparseable labels are fine
        return [f"step {i + 1}" for i in range(horizon)]
    if parsed.isna().any():
        return [f"step {i + 1}" for i in range(horizon)]
    deltas = parsed.diff().dropna()
    if deltas.empty:
        return [f"step {i + 1}" for i in range(horizon)]
    step = deltas.median()
    last_ts = parsed.iloc[-1]
    return [str((last_ts + step * (i + 1)).date()) for i in range(horizon)]


@tool(
    name="forecast_series",
    description=(
        "Forecast a numeric column forward with simple, backtested models (naive, drift, "
        "linear trend, Holt, seasonal naive) and report the error of each model on a hold-out "
        "window. Use it for 'what will X look like next quarter/month', trend questions and "
        "projections; it returns the forecast table, the winning method with its error, and "
        "saves a history+forecast chart to outputs/."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "CSV/Excel file in the workspace."},
            "column": {
                "type": "string",
                "description": "Numeric column to forecast, or a pandas expression, e.g. 'units * unit_price'.",
            },
            "horizon": {
                "type": "integer",
                "default": 6,
                "description": "How many steps to predict (rows to forecast).",
            },
            "method": {
                "type": "string",
                "enum": ["auto", *METHODS],
                "default": "auto",
                "description": "'auto' picks the model with the lowest backtest error.",
            },
            "period": {
                "type": "integer",
                "default": 12,
                "description": "Season length for seasonal_naive (12 = monthly, 7 = weekly, 4 = quarterly).",
            },
            "date_column": {
                "type": "string",
                "description": "Optional column used to label the forecast steps.",
            },
            "title": {"type": "string", "description": "Optional chart title."},
            "chart": {"type": "boolean", "default": True, "description": "Save a PNG of history + forecast."},
        },
        "required": ["path", "column"],
    },
)
def forecast_series(
    ctx: ToolContext,
    path: str,
    column: str,
    horizon: int = 6,
    method: str = "auto",
    period: int = 12,
    date_column: str | None = None,
    title: str | None = None,
    chart: bool = True,
) -> ToolResult:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    target, df = load_frame(ctx, path)
    horizon = max(1, min(int(horizon or 6), 120))
    method = (method or "auto").lower()
    if method not in {"auto", *METHODS}:
        return ToolResult(f"method must be one of auto, {', '.join(METHODS)}", ok=False)
    period = max(2, int(period or 12))

    # column, or a pandas expression for a derived metric
    if column in df.columns:
        values = df[column]
    else:
        try:
            values = df.eval(column, engine="python")
        except Exception:
            return ToolResult(
                f"column '{column}' does not exist. Columns: {list(df.columns)}. "
                "Pass an existing numeric column, or a pandas expression, e.g. "
                "'units * unit_price'.",
                ok=False,
            )
    numeric = pd.to_numeric(values, errors="coerce").dropna()
    if len(numeric) < BACKTEST_MIN_POINTS:
        return ToolResult(
            f"'{column}' has only {len(numeric)} numeric values; need at least "
            f"{BACKTEST_MIN_POINTS} to forecast.",
            ok=False,
        )
    series = [float(v) for v in numeric.tolist()]

    labels: list[str] = []
    if date_column and date_column in df.columns:
        labels = [str(v) for v in df[date_column].dropna().tolist()[: len(series)]]
    if len(labels) != len(series):
        labels = []
    future_labels = _project_labels(labels, horizon)

    scores = _backtest(series, horizon, period)
    if method == "auto":
        usable = {k: v for k, v in scores.items() if math.isfinite(v["mape"])}
        chosen = min(usable, key=lambda k: usable[k]["mape"]) if usable else "linear"
    else:
        chosen = method
    predictions = MODELS[chosen](series, horizon, period)
    bands: list[float | None] = [None] * horizon
    if chosen == "linear":
        _, bands, _, _, _ = _linear_fit(series, horizon, period)

    rows = []
    for i, value in enumerate(predictions):
        label = future_labels[i] if future_labels else f"step {i + 1}"
        step_label = f"step {i + 1}"
        band = bands[i]
        band_text = f"  ±{_format_number(band)}" if band is not None else ""
        rows.append(f"{step_label:>7} | {label:<16} | {_format_number(value)}{band_text}")

    lines = [
        f"Forecast for '{column}' in {target.name} — method={chosen}, horizon={horizon}, "
        f"n={len(series)}"
    ]
    if scores:
        best = min(
            (k for k, v in scores.items() if math.isfinite(v["mape"])),
            key=lambda k: scores[k]["mape"],
            default="",
        )
        detail = "; ".join(
            f"{name}: MAE {_format_number(v['mae'])} / MAPE {v['mape']:.1f}%"
            for name, v in sorted(scores.items(), key=lambda kv: kv[1]["mape"])
        )
        lines.append(f"Backtest on the last {min(horizon, max(2, len(series) // 4))} points — {detail}")
        if best and best != chosen:
            lines.append(f"Note: '{best}' scored better on the hold-out window.")
    lines.append("")
    lines.append("step   | label        | forecast")
    lines.append("-------+--------------+---------")
    lines.extend(rows)

    chart_path: str | None = None
    if chart:
        try:
            fig, ax = plt.subplots(figsize=(9, 5))
            hist_x = list(range(len(series)))
            ax.plot(hist_x, series, color="#4f8cff", label="history")
            fut_x = [len(series) + i for i in range(horizon)]
            ax.plot(fut_x, predictions, color="#ff9f43", linestyle="--", label=f"forecast ({chosen})")
            if any(b is not None for b in bands):
                lower = [p - b if b is not None else p for p, b in zip(predictions, bands)]
                upper = [p + b if b is not None else p for p, b in zip(predictions, bands)]
                ax.fill_between(fut_x, lower, upper, color="#ff9f43", alpha=0.15, label="95% band")
            ax.axvline(len(series) - 0.5, color="#5b647a", linewidth=0.8)
            ax.set_title(title or f"Forecast: {column} ({chosen})")
            ax.set_xlabel("step")
            ax.set_ylabel(column)
            ax.legend(loc="upper left", fontsize=8)
            fig.tight_layout()
            out_dir = ctx.workspace / "outputs"
            out_dir.mkdir(parents=True, exist_ok=True)
            safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in column)[:40]
            chart_path = out_dir / f"forecast_{safe}.png"
            fig.savefig(chart_path, dpi=140)
            plt.close(fig)
        except Exception as exc:  # noqa: BLE001 - the forecast itself is still useful
            chart_path = None
            lines.append(f"(chart not saved: {exc})")

    if chart_path:
        lines.append(f"Chart saved to {chart_path.relative_to(ctx.workspace)}")

    return ToolResult(
        "\n".join(lines),
        data={
            "column": column,
            "method": chosen,
            "horizon": horizon,
            "forecast": predictions,
            "backtest": scores,
            "chart": str(chart_path) if chart_path else None,
        },
    )
