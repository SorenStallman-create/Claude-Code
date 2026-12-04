---
name: mt
description: Use the `mt` market terminal CLI for quotes, charts, fundamentals, SEC filings, insider/13F/Congress/CFTC data, macro and rates, economic calendar, news, and Mosaic S1 / paper-arm status. Use whenever the user asks about market data or the S1 signal.
---


`mt` is a command-line Bloomberg-style terminal. Run it with Bash; add `--json` to any command for stable machine output. Keyless sources only (Yahoo, SEC EDGAR, FRED, CFTC, BLS/Fed, FINRA, House Clerk, CoinGecko). Read-only: never place orders, never store credentials.

Install: `cd mosaic-terminal && pip install -e .` (needs only `requests`). Optional: `MT_CONTACT=you@example.com` (SEC user-agent), `MOSAIC_HOME` (Mosaic project folder, default /mnt/project-files), `MT_CONFIG`, `MT_CACHE`.

## Commands
| Need | Command |
|---|---|
| Quotes (aliases SPX NDX VIX DXY BTC OIL GOLD 10Y) | `mt q SPY QQQ NVDA` |
| Chart in terminal | `mt chart QQQ --range 6mo [--volume]` (ranges 1d 5d 1mo 3mo 6mo 1y 5y max) |
| OHLCV bars | `mt hist QQQ --range 3mo -n 30` |
| Technicals (SMA trend, RSI, ATR, vol, drawdown) | `mt tech QQQ NVDA` |
| Ticker lookup / watchlist | `mt search nvidia` / `mt watch [--add X] [--rm X]` |
| Fundamentals (SEC XBRL, TTM + 8 quarters) | `mt fund NVDA` |
| Filings list / text | `mt filings NVDA --form 8-K` / `mt filing URL --grep "guidance"` |
| Insider trades (Form 4) | `mt insider NVDA --days 180` |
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
| Accuracy self-check (11 cross-source checks) | `mt verify` (exit 1 on FAIL) |

## Accuracy rules
- Every command's JSON has `source`, `as_of`, `retrieved_utc`, and `warnings`; text ends with a `Source: ... | as of ...` line. Always quote the as-of date, and surface any `warnings` (STALE, mismatch, partial parse) to the user instead of hiding them.
- Quotes carry `market_state` and flag a quote older than 20 min during a session; `chg` is vs the prior session close. Close prices are split-adjusted, not dividend-adjusted.
- Yields come from Treasury.gov (fallback FRED, cross-checked to 1bp). `mt s1` prints DATA CHECK OK/PARTIAL/WARN/FAIL; on FAIL or WARN do not trust a signal until resolved.
- Run `mt verify` before relying on numbers in an important answer. Run tests with `python -m pytest -m "not live"` (offline) or `MT_LIVE=1 python -m pytest -m live`.

## Working rules
- Prefer `--json` when you will compute on the output; use plain text when showing the user.
- Yahoo data may be delayed; FRED lags 1-2 days; the dates are printed, quote them.
- Congress detail is best effort (House only). For authoritative ticker-level data use the Equibles connector tools (`GetCongressionalTrades`, `GetMemberTrades`) when connected; Equibles also covers options, earnings transcripts, short interest, etc., which `mt` does not.
- S1 is the live model: a signal flip is a ticket for Soren to place by hand; Claude never trades. `mt s1 --verify` cross-checks against model01/saber_live/saber_signal.py.
- `mt` only prints facts and computed indicators; it gives no buy/sell advice.
- Add a command: new module in `mt/`, define `register(sub)`, list it in `MODULES` in `mt/cli.py`. Helpers in `mt/core.py`.
