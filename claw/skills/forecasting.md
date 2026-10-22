---
name: forecasting
description: Time-series projection with backtested models — trend, seasonality, next-period estimates.
triggers: [forecast, predict, projection, project, trend, next month, next quarter, next week, estimate, extrapolate, outlook, seasonality, seasonal]
---
# Forecasting workflow

1. Establish the series before forecasting it.
   - `profile_csv` for shape, dtypes and numeric columns.
   - The series must be one value per time step. If the file has one row per order, aggregate
     first with `query_data`:
     `SELECT month, sum(revenue) AS revenue FROM data GROUP BY month ORDER BY month`
   - Monthly data → `period=12`, weekly → `period=7`, quarterly → `period=4`.
2. Call `forecast_series` with the file, the numeric column, the horizon and `method="auto"`.
   - It backtests naive / drift / linear / Holt / seasonal-naive on a hold-out window and
     reports MAE and MAPE for each, then uses the best one.
   - `column` also accepts a derived metric: `units * unit_price * (1 - discount_pct/100)`.
   - `date_column` labels the forecast steps; the tool also saves a history+forecast PNG.
3. Read the result honestly.
   - Always state the method and its backtest error next to the numbers, and copy the method
     names and their MAE/MAPE **exactly** as the tool printed them — do not pair a method with
     another method's error.
   - A wide MAPE means the series is too noisy to trust — say so instead of presenting a line.
   - A projection is not a fact; it is the model's output with an error attached.
4. For a question that needs several rounds of data work (profile → aggregate → forecast →
   chart), delegate it: `delegate(agent="forecasting_specialist", task="…", dataset="…")`.
   The sub-agent returns a finished report in one result.
5. Final answer: the forecast table, the model, the error, the assumptions, and the chart path
   if one was saved.
