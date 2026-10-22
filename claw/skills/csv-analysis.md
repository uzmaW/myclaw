---
name: csv-analysis
description: End-to-end analysis of CSV/Excel files — profile, query, chart, export.
triggers: [csv, excel, xlsx, spreadsheet, dataframe, columns, aggregate, average, sum, total, revenue, sales, filter, group by, rows, clean]
---
# CSV / Excel analysis workflow

1. `list_files` to confirm the file name and location, then `profile_csv` on the target file.
   Read the shape, dtypes, null counts and numeric statistics before writing any SQL.
2. Answer simple questions with `query_data` (SQL over the loaded table, aliased `data`).
   - Aggregates: `SELECT region, sum(amount) AS total FROM data GROUP BY region ORDER BY total DESC`
   - Filters: `SELECT * FROM data WHERE date >= '2026-01-01' LIMIT 50`
   - Always project the columns you need and end with `LIMIT`.
   - Grand totals come from SQL too — never add figures in your head:
     `SELECT sum(total) AS grand_total FROM (SELECT region, sum(amount) AS total FROM data GROUP BY region) t`
   - Read scientific notation exactly (`2e+05` = 200,000) and format it yourself in the answer.
3. Use `run_python` only for logic SQL cannot express (joins across files, rolling windows,
   string parsing, outlier detection). Print a compact result — never dump the whole frame.
4. For a visual answer, call `make_chart` (bar/line/pie/hist) and quote the plotted numbers in text.
   - A metric that SQL computes (total_revenue, margin) is not a column — pass the same expression
     to `make_chart` and aggregate it:
     `make_chart(path=..., kind="bar", x="region", y="units * unit_price * (1 - discount_pct/100)", agg="sum")`
5. If the user wants a deliverable, `write_file` a markdown report or `convert_data` a cleaned
   CSV/parquet into `outputs/`.
6. Final answer: state the numbers, the column used, the filter applied, and where any file was saved.
