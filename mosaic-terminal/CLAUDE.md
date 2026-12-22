# mt: market terminal for Claude Code

`mt` is a command-line Bloomberg-style terminal. Run it with Bash; add `--json` to any command for stable machine output. Keyless sources by default (Yahoo, SEC EDGAR, FRED, CFTC, BLS/Fed, FINRA, House Clerk, CoinGecko). Read-only: never place orders, never store credentials. Optional Equibles daily closes (fallback when Yahoo fails, or first with `MT_PRICE_SOURCE=equibles`): key in env `EQUIBLES_API_KEY` or `equibles_key` in your local config.json, never in the repo.

Install: `cd mosaic-terminal && pip install -e .` (installs every dependency: requests, numpy, textual, rich, pypdf; then `mt doctor` imports every module and shows real errors). Optional: `MT_CONTACT=you@example.com` (SEC user-agent), `MOSAIC_HOME` (Mosaic project folder; default /mnt/project-files on macOS/Linux, none on Windows; or `mosaic_home` in config.json), `MT_CONFIG`, `MT_DATA`, `MT_CACHE` (Windows defaults: %APPDATA% and %LOCALAPPDATA%\mosaic-terminal), `MT_GLYPHS=full|blocks|ascii`, `MT_BIN` (plugin: full path to mt).

## Commands
| Need | Command |
|---|---|
| Quotes (aliases SPX NDX VIX DXY BTC OIL GOLD 10Y) | `mt q SPY QQQ NVDA` |
| Chart (braille/half-block, axes, crosshair) | `mt chart QQQ --range 6mo [--style line\|area\|candle] [--volume] [--sma 20,50,200] [--vs SPY] [--at N\|DATE]` (ranges 1d 5d 1mo 3mo 6mo 1y 5y max) |
| My positions: P&L, S1 exit distance, drawdown vs QQQ/SPY | `mt pos [--s1-default]` (reads ~/.config/mosaic-terminal/holdings.json, never committed) |
| OHLCV bars | `mt hist QQQ --range 3mo -n 30` |
| Technicals (SMA trend, RSI, ATR, vol, drawdown) | `mt tech QQQ NVDA` |
| Ticker lookup / watchlist | `mt search nvidia` / `mt watch [--add X] [--rm X]` |
| Fundamentals (SEC XBRL, TTM + 8 quarters) | `mt fund NVDA` |
| Filings list / text | `mt filings NVDA --form 8-K` / `mt filing URL --grep "guidance"` |
| Insider trades (Form 4) + tested signal tags | `mt insider NVDA --days 180` / `mt insider-data build\|status\|events SYM` (SEC bulk Form 4 sets; needs a SEC contact: `mosaic config contact EMAIL`) |
| 13F holdings and changes | `mt 13f berkshire --top 25` (name, alias or CIK) |
| Congress trades (House PTRs, best effort) | `mt congress --name Pelosi --days 45` |
| CFTC positioning | `mt cftc` or `mt cftc nasdaq --weeks 12` |
| Short volume (FINRA daily) | `mt short NVDA TSLA` |
| Crypto | `mt crypto BTC ETH` |
| Macro dashboard / curve / any FRED series | `mt macro` / `mt rates` / `mt fred DGS10 --since 2025-01-01` |
| Economic calendar (BLS, FOMC) | `mt cal --days 14 --importance high` |
| News | `mt news QQQ -n 10`, `mt news --fed` |
| S1 (Saber 1) status, exit line, next check | `mt s1 [--holdings] [--verify]` |
| Paper arms A-I | `mt arms [A-I]` |
| Morning view | `mt mosaic` |
| Probabilistic forecast (vol, return quantiles, P(up)) + its track record | `mt forecast QQQ [--h 21]` |
| Walk-forward test of that forecast | `mt forecast-eval QQQ` |
| Log forecasts / score matured ones (leak-proof forward test) | `mt forecast log SPY QQQ` / `mt forecast score` |
| Backtest a signal (trend200 mom12_1 rsi2 s1 curve volreg random buyhold) | `mt backtest trend200 SPY` |
| Whole battery, one verdict table | `mt scorecard` |
| Terse regime/risk read with evidence grades (no advice) | `mt read [SYM]` / `mt brief` (`--all`, `--why`, `--rules`) |
| Ranked stock screen + its out-of-sample skill tag | `mt screen --top 20` / `mt screen-test` / `mt screen log` + `mt screen score` |
| Full-screen dashboard (purple/dark-gray, Claude Code spinner glyphs; tabs 1 POS 2 HOME 3 MKTS 4 CHART 5 MACRO 6 FLOWS 7 FCST 8 S1 9 CAL 0 ACC - SCRN = RANK (`o` cycles its score; always UNPROVEN, a sort order not a forecast); chart keys `[` `]` d/w/m/y/f c v s, arrows = crosshair; `?` help, `e` feed errors) | `mt ui` (`--once`, `--demo`, `--no-anim`) |
| Accuracy self-check (11 cross-source checks) | `mt verify` (exit 1 on FAIL) |
| Breadth panic state + ranked 1-day drops among above-200d names (t04 rule; always UNPROVEN, a sort order not a pick; MCP `mosaic_drops`) | `mt drops [--top 20] [--universe all\|sp100\|ndx] [--json]` |
| Automated 1-day relative-move scores vs universe median (p11 peer-relative reversal; sealed-test rank IC 0.015, NOT tradeable after costs/tax; market direction: no skill; UNPROVEN forward until 60 scored days; ledger + scoring run daily via `mosaic schedule on`; the ledger reads live prices only, and excludes as late any entry logged at or after its target session opened (09:30 New York); MCP `mosaic_next`; the app's Forecast view Calibration panel reads `/api/next` (cached 30 min): live hit rate, rank IC, days scored of 60, tag UNPROVEN until 60 scored days, then the measured verdict) | `mt next [--json]` / `mt next log` / `mt next score` / `mt next status --json` |
| Weekly pick ledger: since-entry % vs QQQ (AHEAD/BEHIND/LEVEL/PENDING), why/risk, +5/+10d scorecard (always UNPROVEN, paper only; MCP `mosaic_picks`) | `mt picks [--all] [--json]` (latest batch by default) |

| Amon Sûl, the watchtower app for one person's holdings (`mt/amon/`, own page and host on port 48871; engine modules watch, funds, fineprint, storms; tests/test_amon.py) | `mt amon` / `mosaic amon` |
| Claude Code connection (MCP, stdio) | `mt mcp`; repo `.mcp.json` registers server `mosaic`; tools `mosaic_s1_state mosaic_holdings mosaic_scorecard mosaic_quote mosaic_quotes mosaic_models_list mosaic_model_code mosaic_model_add mosaic_backtest mosaic_robust mosaic_forecast mosaic_risk mosaic_scout mosaic_drops mosaic_trade_check mosaic_project_map mosaic_findings mosaic_plan mosaic_history mosaic_brief mosaic_lots mosaic_calendar mosaic_lab_run_inline mosaic_trials mosaic_forward_ledger mosaic_data_health mosaic_next mosaic_picks` (`drops` = mt/drops.py, the single drops implementation, also behind `/api/drops` and the Overview Best drops panel; `picks` = mt/app/picks.py, the weekly pick ledger scored at +5/+10 trading days vs QQQ and SPY, also behind `/api/picks` and the Picks view (key 6), always UNPROVEN paper only; `/mosaic` = S1 + holdings + scout top 5 + drops + picks). `trade_check` = mosaic_trade_check (pre-trade checklist for a hand-placed order, never trades; also `/api/tradecheck` and the app's Trade check view, key 8 or `G E`). Inputs `side` buy|sell, `entry_date` (long-term from dates), `recent_sales` (wash-sale WARN); QQQ and QLD are the S1 sleeve, outside the 10% conviction cap. Never places orders; only a backtest PASS supports calling a model predictive |

## Accuracy rules
- Every command's JSON has `source`, `as_of`, `retrieved_utc`, and `warnings`; text ends with a `Source: ... | as of ...` line. Always quote the as-of date, and surface any `warnings` (STALE, mismatch, partial parse) to the user instead of hiding them.
- Quotes carry `market_state` and flag a quote older than 20 min during a session; `chg` is vs the prior session close. Close prices are split-adjusted, not dividend-adjusted.
- Yields come from Treasury.gov (fallback FRED, cross-checked to 1bp). `mt s1` prints DATA CHECK OK/PARTIAL/WARN/FAIL; on FAIL or WARN do not trust a signal until resolved.
- Run `mt verify` before relying on numbers in an important answer. Run tests with `python -m pytest -m "not live"` (offline) or `MT_LIVE=1 python -m pytest -m live`.

## Predictive testing rules
- Honest out-of-sample only: signals are lagged one day, costed, scored against buy-and-hold AND an exposure-matched baseline; the verdict uses the unseen last 40% of history and needs >= +1.0 pt/yr and bootstrap p < 0.05, and every trial is counted (Bonferroni shown).
- Current finding (2026-12-04, 11 symbols x 7 signals): 2 of 77 passed vs ~3.9 expected by chance, neither survives multiple-testing correction: no edge found. Volatility forecasts have skill on QQQ, not demonstrably on SPY; direction has no edge. Say so when asked for predictions: give the distribution and its track record, never a bare buy/sell.
- `mt forecast log` then `mt forecast score` is the only fully leak-proof test; it needs time (30+ matured forecasts) before concluding anything.

- Screener (2026-12-04, 119 large caps, 6 factors, unseen 2010-26, survivorship-biased): composite FAIL (-1.6 pt/yr, p 0.66); only growth passes before Bonferroni (weak, inflated by bias). Tag: NO-EDGE OOS. Present ranks as a factor screen, not a prediction.
- Insider signals (2026-12-05, pre-registered I1, tools/insider/, 518 names = S&P 500 + Nasdaq-100, survivorship-biased, events 2014-2026q1): cluster buy, CEO/CFO buy, discretionary selling flag, buy after drawdown: all NO-EDGE OOS (unseen mean net excess -0.75% / -0.31% / -0.23% / -0.24% per event, every 98.75% CI spans zero; develop positives did not carry over). Insider data is shown with that tag; it is context, not a signal.
- Forecast predict-v4 (2026-12-05): mean-centered, adopted after a fresh pre-registered test (tools/meancenter/, KEEP: unseen pooled pinball +1.01% [0.27, 1.75]; 28 symbols, 2010-26). QQQ walk-forward: 90% band hits 86.0% (was 83.1%), 50% band 47.4% (was 43.4%), quantile pinball skill vs unconditional +4.8% [+2.2, +7.6]. Bands still run slightly narrow. Vol skill: QQQ yes (+19.3%), SPY/IWM not significant. HAR, VIX blend, scale calibration, GPD tails were pre-registered and rejected. Direction: no edge.

## Interface (Claude Code)
- Plugin `mt-terminal` in `plugin/mt-terminal/` (purple on blackish dark gray): `/plugin install mt-terminal --marketplace SorenStallman-create/Claude-Code`, or `claude --plugin-dir mosaic-terminal/plugin/mt-terminal`. Gives status line, quote band, `/mt` pane, `/mt-quote`, `/mt-forecast`, `/mt-verify`.
- Without the plugin, `.claude/settings.json` runs `mt mosaic` at session start and `.claude/commands/mtc*.md` provide `/mtc` and `/mtc-forecast` (named so they never collide with the mod's `/mt` and `/mt-forecast`).
- CLI colors (purple headers, soft green/red) show only on a TTY; `NO_COLOR=1` or `MT_COLOR=0` turns them off, `MT_COLOR=1` forces them.

## Working rules
- Prefer `--json` when you will compute on the output; use plain text when showing the user.
- Yahoo data may be delayed; FRED lags 1-2 days; the dates are printed, quote them.
- Congress detail is best effort (House only). For authoritative ticker-level data use the Equibles connector tools (`GetCongressionalTrades`, `GetMemberTrades`) when connected; Equibles also covers options, earnings transcripts, short interest, etc., which `mt` does not.
- S1 is the live model: a signal flip is a ticket for Soren to place by hand; Claude never trades. `mt s1 --verify` cross-checks against model01/saber_live/saber_signal.py.
- `mt` only prints facts and computed indicators; it gives no buy/sell advice.
- Add a command: new module in `mt/`, define `register(sub)`, list it in `MODULES` in `mt/cli.py`. Helpers in `mt/core.py`.
