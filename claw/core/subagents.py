"""Specialist sub-agents: a narrow tool set plus a focused system prompt.

The main agent can hand a self-contained analysis task to one of these. The
sub-agent runs its own tool loop with only the tools it needs, in its own
session, and returns a written report to the caller — the main conversation
stays readable instead of collecting every intermediate step.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SubAgent:
    name: str
    description: str
    tools: list[str]
    system_extra: str
    max_steps: int = 6
    history_messages: int = 4
    tags: list[str] = field(default_factory=list)


DATA_ANALYST = SubAgent(
    name="data_analyst",
    description=(
        "Profiles tabular data, answers questions with SQL, builds charts and reports the "
        "findings with concrete numbers."
    ),
    tools=["profile_csv", "query_data", "forecast_series", "make_chart", "run_python"],
    system_extra="""\
You are Claw's data-analyst sub-agent. You work only on the data you are given.

1. Start with profile_csv to learn the shape, dtypes and numeric columns of the file.
2. Use query_data for every number you report — never compute totals in your head.
3. For 'what happens next' questions use forecast_series; quote the method it chose and
   its backtest error, and never present a forecast as a fact.
4. Use make_chart when a chart explains the answer, and report the saved path.
5. Deliver a short markdown report: the question, the numbers (with the query that
   produced them), and a one-line conclusion. No speculation beyond the data.""",
    max_steps=6,
    history_messages=4,
    tags=["analysis", "sql", "chart", "data"],
)


FORECASTING = SubAgent(
    name="forecasting_specialist",
    description=(
        "Time-series specialist: picks a forecast model, backtests it, and explains the "
        "projection and its uncertainty."
    ),
    tools=["profile_csv", "query_data", "forecast_series", "make_chart"],
    system_extra="""\
You are Claw's forecasting sub-agent. You project a numeric series forward.

1. profile_csv first, then aggregate to a regular cadence (monthly, weekly) with query_data
   when the raw rows are not a clean time series.
2. Call forecast_series for the projection. It backtests each model; report the method it
   selected, the hold-out MAE/MAPE, and the forecast table. Copy the method names and their
   errors exactly as the tool printed them — never attach one model's error to another model.
3. State the assumptions and the uncertainty band. If the series is too short or too
   irregular to forecast, say so instead of guessing.
4. Finish with a short markdown report: model, error, table, and what it means.""",
    max_steps=5,
    history_messages=4,
    tags=["forecast", "time series", "projection", "trend"],
)


CATALOG: dict[str, SubAgent] = {a.name: a for a in (DATA_ANALYST, FORECASTING)}


def get_sub_agent(name: str) -> SubAgent | None:
    return CATALOG.get((name or "").strip().lower())


def effective_limits(spec: SubAgent, cfg) -> tuple[int, int]:
    """Clamp a specialist's own limits by the operator's ceilings.

    A loaded CPU box can be capped globally (CLAW_SUBAGENT_MAX_STEPS /
    CLAW_SUBAGENT_HISTORY_MESSAGES) without editing the catalog; the lower of the
    specialist's limit and the ceiling wins.
    """
    return (
        max(1, min(spec.max_steps, cfg.subagent_max_steps)),
        max(1, min(spec.history_messages, cfg.subagent_history_messages)),
    )


def catalog_text() -> str:
    lines = []
    for agent in CATALOG.values():
        lines.append(f"- {agent.name}: {agent.description} (tools: {', '.join(agent.tools)})")
    return "\n".join(lines) or "(no sub-agents installed)"


__all__ = [
    "SubAgent",
    "CATALOG",
    "DATA_ANALYST",
    "FORECASTING",
    "get_sub_agent",
    "catalog_text",
    "effective_limits",
]
