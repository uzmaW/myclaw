from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import pandas as pd

from .base import ToolContext, ToolResult, tool

MAX_PREVIEW_ROWS = 15
MAX_CELLS = 40


def _sheet_names(path: Path) -> list[str]:
    if path.suffix.lower() in {".xlsx", ".xlsm", ".xls"}:
        try:
            return list(pd.ExcelFile(path).sheet_names)
        except Exception:
            return []
    return []


def load_frame(ctx: ToolContext, path: str, sheet: str | int | None = None) -> tuple[Path, pd.DataFrame]:
    return load_frame_path(ctx.resolve(path), sheet)


def load_frame_path(target: Path, sheet: str | int | None = None) -> tuple[Path, pd.DataFrame]:
    if not target.exists():
        raise FileNotFoundError(f"No such file: {target}")
    suffix = target.suffix.lower()
    if suffix in {".csv", ".txt"}:
        try:
            df = pd.read_csv(target)
        except UnicodeDecodeError:
            df = pd.read_csv(target, encoding="latin-1")
        except pd.errors.ParserError:
            df = pd.read_csv(target, sep="\t")
    elif suffix == ".tsv":
        df = pd.read_csv(target, sep="\t")
    elif suffix == ".json":
        df = pd.read_json(target)
    elif suffix == ".parquet":
        df = pd.read_parquet(target)
    elif suffix in {".xlsx", ".xlsm", ".xls"}:
        df = pd.read_excel(target, sheet_name=sheet if sheet is not None else 0)
    else:
        raise ValueError(f"Unsupported data file type: {suffix}")
    if isinstance(df, dict):
        df = next(iter(df.values()))
    return target, df


def _format_value(v: Any) -> str:
    if pd.isna(v):
        return "NaN"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e15:
            return f"{int(v):,}"
        return f"{v:,.2f}" if 1e-4 <= abs(v) < 1e12 else f"{v:.6g}"
    return str(v)


def _frame_summary(df: pd.DataFrame) -> str:
    lines: list[str] = []
    lines.append(f"shape: {df.shape[0]:,} rows x {df.shape[1]} columns")
    dupes = int(df.duplicated().sum())
    lines.append(f"duplicate rows: {dupes:,}")
    lines.append("")
    lines.append(f"{'column':<28}{'dtype':<12}{'nulls':>8}{'unique':>9}  example")
    lines.append("-" * 90)
    for col in df.columns:
        s = df[col]
        nulls = int(s.isna().sum())
        try:
            nunique = int(s.nunique(dropna=True))
        except TypeError:
            nunique = -1
        example = _format_value(s.dropna().iloc[0]) if s.notna().any() else ""
        lines.append(
            f"{str(col)[:27]:<28}{str(s.dtype):<12}{nulls:>8,}{nunique:>9}  {example[:34]}"
        )
    return "\n".join(lines)


@tool(
    name="profile_csv",
    description=(
        "Profile a CSV/TSV/Excel/Parquet file: shape, per-column dtype, null counts, "
        "uniqueness, numeric statistics and a row sample. Call this before analyzing any table."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path to the data file inside the workspace."},
            "sheet": {"type": ["string", "integer"], "description": "Excel sheet name or index (default first sheet)."},
        },
        "required": ["path"],
    },
    category="Data",
)
def profile_csv(ctx: ToolContext, path: str, sheet: str | int | None = None) -> ToolResult:
    target, df = load_frame(ctx, path, sheet)
    sheets = _sheet_names(target)
    out: list[str] = [f"# profile of {target.name}"]
    if sheets:
        out.append(f"sheets: {', '.join(sheets)}")
    out.append("")
    out.append(_frame_summary(df))

    numeric = df.select_dtypes(include="number")
    if not numeric.empty:
        out.append("")
        out.append("## numeric statistics")
        desc = numeric.describe().T
        for idx, row in desc.iterrows():
            vals = ", ".join(
                f"{k}={row[k]:,.4g}" if k in row and pd.notna(row[k]) else f"{k}=n/a"
                for k in ("count", "mean", "std", "min", "25%", "50%", "75%", "max")
                if k in row.index
            )
            out.append(f"- {idx}: {vals}")

    cat = df.select_dtypes(exclude="number")
    for col in list(cat.columns)[:12]:
        vc = df[col].astype(str).value_counts().head(5)
        if len(vc):
            top = "; ".join(f"{k} ({v})" for k, v in vc.items())
            out.append(f"- top values [{col}]: {top[:300]}")

    out.append("")
    out.append(f"## first {MAX_PREVIEW_ROWS} rows")
    preview = df.head(MAX_PREVIEW_ROWS).copy()
    for col in preview.columns:
        preview[col] = preview[col].map(_format_value)
    out.append(preview.to_string(index=False, max_cols=MAX_CELLS))
    return ToolResult("\n".join(out), data={"rows": int(df.shape[0]), "cols": int(df.shape[1])})


@tool(
    name="query_data",
    description=(
        "Run SQL against a CSV/Excel/JSON/Parquet file using DuckDB-style SQL "
        "(SELECT, GROUP BY, ORDER BY, JOIN against a second file via `read_csv_auto`). "
        "The table is exposed as `data`. Always limit the projection and use LIMIT for big tables."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path to the primary data file."},
            "sql": {"type": "string", "description": "SELECT statement, e.g. SELECT region, sum(amount) FROM data GROUP BY region"},
            "sheet": {"type": ["string", "integer"], "description": "Excel sheet name or index."},
        },
        "required": ["path", "sql"],
    },
    category="Data",
)
def query_data(ctx: ToolContext, path: str, sql: str, sheet: str | int | None = None) -> ToolResult:
    import duckdb

    target, df = load_frame(ctx, path, sheet)
    sql = sql.strip().rstrip(";")
    if not sql.lower().startswith(("select", "with", "describe", "summarize")):
        return ToolResult("Only SELECT/WITH queries are allowed.", ok=False)
    # only add our safety limit when the query does not already have one
    if not re.search(r"\blimit\b", sql, flags=re.IGNORECASE):
        sql += " LIMIT 200"
    con = duckdb.connect(database=":memory:")
    try:
        con.register("data", df)
        con.register(target.stem.replace("-", "_"), df)
        rel = con.execute(sql)
        rows = rel.fetchall()
        cols = [d[0] for d in rel.description]
    except Exception as exc:  # noqa: BLE001
        return ToolResult(f"SQL error: {exc}", ok=False)
    finally:
        con.close()

    if not rows:
        return ToolResult("(0 rows)")
    header = " | ".join(str(c) for c in cols)
    lines = [header, "-" * min(len(header), 120)]
    for row in rows[:60]:
        lines.append(" | ".join(_format_value(v) for v in row))
    if len(rows) > 60:
        lines.append(f"… {len(rows) - 60} more rows")
    lines.append(f"\n({len(rows)} row(s) returned from {target.name})")
    return ToolResult("\n".join(lines), data={"rows": len(rows)})


@tool(
    name="convert_data",
    description="Convert a tabular file to another format (csv, json, parquet, xlsx) inside workspace/outputs.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "to": {"type": "string", "enum": ["csv", "json", "parquet", "xlsx"]},
            "output": {"type": "string", "description": "Optional output path; defaults to workspace/outputs/<name>.<ext>"},
        },
        "required": ["path", "to"],
    },
    category="Data",
)
def convert_data(ctx: ToolContext, path: str, to: str, output: str | None = None) -> ToolResult:
    target, df = load_frame(ctx, path)
    out_path = ctx.resolve(output) if output else ctx.settings.outputs_dir / f"{target.stem}.{to}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if to == "csv":
        df.to_csv(out_path, index=False)
    elif to == "json":
        df.to_json(out_path, orient="records", indent=2)
    elif to == "parquet":
        df.to_parquet(out_path, index=False)
    elif to == "xlsx":
        df.to_excel(out_path, index=False)
    else:
        return ToolResult(f"Unsupported target format: {to}", ok=False)
    rel = out_path.relative_to(ctx.settings.workspace.resolve())
    return ToolResult(f"Wrote {rel} ({out_path.stat().st_size:,} bytes, {len(df):,} rows)")


@tool(
    name="make_chart",
    description=(
        "Create a PNG chart from a data file with matplotlib and save it to workspace/outputs. "
        "Returns the file path plus the plotted values as text so you can describe the chart."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Data file path."},
            "kind": {"type": "string", "enum": ["bar", "line", "scatter", "hist", "pie", "area"], "default": "bar"},
            "x": {"type": "string", "description": "Column for the x axis (omit for hist)."},
            "y": {"type": "string", "description": "Column for the y axis, or a pandas expression when the metric is not a column: 'units * unit_price * (1 - discount_pct/100)'. Omit for hist."},
            "agg": {"type": "string", "enum": ["sum", "mean", "count", "none"], "description": "Aggregate y by x before plotting; use with a computed y expression for derived metrics.", "default": "none"},
            "title": {"type": "string", "description": "Chart title."},
            "top": {"type": "integer", "description": "Keep only the top N x-values by y.", "default": 20},
            "sheet": {"type": ["string", "integer"]},
        },
        "required": ["path"],
    },
    category="Data",
)
def make_chart(
    ctx: ToolContext,
    path: str,
    kind: str = "bar",
    x: str | None = None,
    y: str | None = None,
    agg: str = "none",
    title: str | None = None,
    top: int = 20,
    sheet: str | int | None = None,
) -> ToolResult:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    target, df = load_frame(ctx, path, sheet)
    plot_df = df.copy()
    notes: list[str] = []

    if kind == "hist":
        col = y or x
        if not col or col not in plot_df.columns:
            return ToolResult("hist requires a numeric column in x or y", ok=False)
        ax = plot_df[col].dropna().astype(float).plot.hist(bins=20, figsize=(9, 5), color="#4f8cff")
        notes.append(f"{col}: n={plot_df[col].notna().sum()}")
    else:
        if not x or x not in plot_df.columns:
            return ToolResult(f"x column must exist; available: {list(plot_df.columns)}", ok=False)
        y_series = None
        if y and y not in plot_df.columns:
            # allow a computed metric like "units * unit_price * (1 - discount_pct/100)"
            try:
                expression = y
                y_series = plot_df.eval(y, engine="python")
                plot_df = plot_df.assign(_y=y_series)
                y = "_y"
                notes.append(f"computed y = {expression}")
            except Exception:
                return ToolResult(
                    f"y column '{y}' does not exist. Columns: {list(plot_df.columns)}. "
                    f"Pass an existing column, or a pandas expression for a derived metric, e.g. "
                    f"y='units * unit_price' with agg='sum' (combine with x='region').",
                    ok=False,
                )
        if agg != "none":
            if not y:
                return ToolResult(
                    f"aggregation requires a y column; available: {list(plot_df.columns)}", ok=False
                )
            fn = {"sum": "sum", "mean": "mean", "count": "count"}[agg]
            plot_df = (
                plot_df.groupby(x, dropna=True)[y]
                .agg(fn)
                .reset_index()
                .sort_values(y, ascending=False)
                .head(top)
            )
            notes.append(f"{agg}({y}) by {x}, top {len(plot_df)}")

        fig, ax = plt.subplots(figsize=(9, 5))
        xv = plot_df[x].astype(str)
        if kind == "bar":
            ax.bar(xv, plot_df[y] if y else range(len(plot_df)), color="#4f8cff")
        elif kind == "line":
            ax.plot(xv, plot_df[y], marker="o", color="#4f8cff")
        elif kind == "area":
            ax.fill_between(xv, plot_df[y], color="#4f8cff", alpha=0.4)
            ax.plot(xv, plot_df[y], color="#4f8cff")
        elif kind == "scatter":
            ax.scatter(xv, plot_df[y], color="#4f8cff")
        elif kind == "pie":
            ax.pie(plot_df[y], labels=xv, autopct="%1.1f%%")
        else:
            return ToolResult(f"unsupported kind: {kind}", ok=False)
        if kind != "pie":
            plt.xticks(rotation=45, ha="right")
            if y:
                ax.set_ylabel(y)
            ax.set_xlabel(x)
        for _, row in plot_df.head(10).iterrows():
            notes.append(f"{row[x]}: {_format_value(row[y]) if y else ''}")

    ax.set_title(title or f"{target.name}")
    fig.tight_layout()
    name = (title or f"{target.stem}_{kind}").lower().replace(" ", "_")
    out_path = ctx.settings.outputs_dir / f"{name[:60]}.png"
    fig.savefig(out_path, dpi=120)
    plt.close(fig)
    rel = out_path.relative_to(ctx.settings.workspace.resolve())
    return ToolResult(
        f"Chart saved to {rel}\n" + "\n".join(n[:200] for n in notes[:15]),
        data={"path": str(rel)},
    )


def dataframe_preview(df: pd.DataFrame, rows: int = 8) -> str:
    buf = io.StringIO()
    df.head(rows).to_csv(buf, index=False)
    return buf.getvalue().strip()
