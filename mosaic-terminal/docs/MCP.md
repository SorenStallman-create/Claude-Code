# Mosaic MCP server

`mt mcp` runs a stdio MCP server (JSON-RPC 2.0, newline-delimited, stdlib only). Every result is compact JSON with `source`, `as_of` (data freshness) and `warnings`.
Honesty: no direction edge is proven; only a backtest verdict of PASS supports calling a model predictive. The server never places orders and has no brokerage access.

## Market data
- `mosaic_quotes {syms}` - batch compact quotes, up to 40 symbols in one call. `{"syms":"QQQ,SPY,NVDA"}`
- `mosaic_quote {syms}` - full quote rows (verbose). `{"syms":["QQQ"]}`
- `mosaic_history {sym, range?, max_points?}` - `dates`/`close` arrays + summary; range 1mo|3mo|6mo|1y|5y|max, default 1y, max_points default 260 (cap 1000). `{"sym":"QQQ","range":"5y","max_points":200}`
- `mosaic_brief {sym, h?}` - one call: quote + return distribution (h trading days, default 21) + risk; parts that fail become warnings. `{"sym":"NVDA","h":21}`
- `mosaic_calendar {from?, to?, imp?, sym?, limit?}` - BLS/Fed macro events, plus past/inferred earnings when `sym` is given. `{"imp":"high","sym":"NVDA"}`
- `mosaic_forecast {sym, h?}` / `mosaic_risk {sym}` - full forecast / risk reports. `{"sym":"SPY"}`
- `mosaic_data_health {}` - live Yahoo probe, S1 data cross-check, local file presence; status ok|degraded|down. Call first if numbers look odd.

## Portfolio and S1 rule
- `mosaic_s1_state {full?}` - state IN/OUT, `exit` (line, distance_pct to fall), `reentry` (line, distance_pct), next check, target weights. `{}`
- `mosaic_holdings {}` - positions and lots with P&L. Read-only.
- `mosaic_lots {}` - tax lots only: value, P&L, ST/LT, days to long-term, estimated tax if sold today, totals. `{}`
- `mosaic_scorecard {}` - live record vs SPY and QQQ since entry.

## Model lab
- `mosaic_models_list {}` / `mosaic_model_code {id}` - list models, read source. `{"id":"trend200"}`
- `mosaic_model_add {name, code}` - save a plugin (signal(d) -> exposure 0..1).
- `mosaic_backtest {model, sym?, start?, cost_bps?, cash?}` - saved-model walk-forward test (60/40 split, 1-bar lag, costs, leak check); logs a trial. `{"model":"trend200","sym":"QQQ"}`
- `mosaic_lab_run_inline {code, sym?, start?, cost_bps?, cash?, shuffle?}` - same test from inline code; nothing saved, no trial logged. `shuffle:true` also runs on return-shuffled data (an edge should vanish). Code executes locally in-process.
- `mosaic_robust {model, sym?, paths?}` - block-bootstrap robustness.
- `mosaic_trials {limit?, p?}` - multiple-testing ledger: trial count, recent trials, Bonferroni-adjusted `p`. `{"p":0.03}`
- `mosaic_forward_ledger {limit?}` - forecasts logged before outcomes, scored on settled closes.

## Journal (append-only; author recorded as claude; records only, never trades)
- `mosaic_journal_add {kind, text, sym?, model?, tags?, link?}` - kind note|decision|trade|review. To correct, add a new entry with `link` = old id.
- `mosaic_journal_list {limit?, kind?, sym?, q?, since?, id?}` - newest first; `q` matches text/tags, `since` is an ISO date, `id` fetches one. `{"q":"rsi","since":"2026-01-01"}`
