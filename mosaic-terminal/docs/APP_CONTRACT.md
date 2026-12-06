# Mosaic app: build contract (MVP, 2026-12-06)

Standalone desktop app on top of the `mt` package. No build step, no CDN, no new pip deps (stdlib + numpy + requests only).

## Launch
`mt app [--port 8765] [--no-open]` (also `mosaic app`): starts a local server on 127.0.0.1 and opens it as its own window:
Chrome/Edge/Brave/Chromium with `--app=URL --user-data-dir=<data_dir>/app-profile --window-size=1440,900`
(Mac: /Applications/Google Chrome.app etc; Windows: Program Files / LOCALAPPDATA paths for chrome.exe, msedge.exe — Edge is always present on Windows), else `webbrowser.open`. Ctrl-C / window close leaves server; `--no-open` for tests.

## Files
- `mt/app/__init__.py`  `register(sub)` adds `app` and `model` subcommands (add "app" to MODULES in mt/cli.py)
- `mt/app/server.py`    ThreadingHTTPServer, JSON API, serves `mt/app/static/`
- `mt/app/lab.py`       model plugins, walk-forward backtest, costs, margin, Virginia tax, leak check
- `mt/app/static/`      index.html, app.css, app.js (vanilla ES modules ok), fonts/*.woff2 (OFL, bundled)
- package data: add `[tool.setuptools.package-data] mt = ["app/static/**/*"]` and packages `["mt", "mt.app"]`.

## API (all JSON). Envelope: `{"ok": true, "data": ..., "warnings": [], "source": "...", "as_of": "..."}` or `{"ok": false, "error": "msg"}`.
Bind 127.0.0.1 only. Reject requests whose Host is not 127.0.0.1:PORT/localhost:PORT. POST requires header `X-Mosaic: 1` and Origin (if present) equal to the server origin.

| Method | Path | data |
|---|---|---|
| GET | /api/health | {version, build, data_dir, models_dir} |
| GET | /api/quote?syms=QQQ,SPY | mt quote --json rows (sample /tmp/samples/quote.json) |
| GET | /api/bars?sym=QQQ&range=1y | {sym, dates:[YYYY-MM-DD], close:[...]} (range 1mo,3mo,6mo,1y,5y,max) |
| GET | /api/s1 | compute_s1() minus _closes (sample s1.json) |
| GET | /api/positions | same as `mt pos --s1-default --json` (sample pos.json) |
| GET | /api/forecast?sym=QQQ&h=21 | `mt forecast --json` output + `record`: track.lookup(sym) or null (sample forecast.json) |
| GET | /api/risk?sym=QQQ | `mt risk --json` (sample risk.json) |
| GET | /api/models | [{id, name, description, kind:"builtin"|"plugin", file|null, default_symbol}] |
| GET | /api/models/<id>/code | {id, code} (builtin: source of the signal function via inspect) |
| POST | /api/models | body {name, code} -> saves <models_dir>/<slug>.py, validates import + signal(), returns model row |
| GET | /api/backtest?model=ID&sym=QQQ&start=2000&cost_bps=5&cash=tbill&tax=1 | see below |

### Backtest `data`
```
{model:{id,name}, sym, window:{first,last,bars}, params:{cost_bps, cash, margin_rate, cap, lag:1, split:0.6},
 series:{dates:[...], equity:[...], bench:[...], equity_after_tax:[...], drawdown:[...], bench_drawdown:[...], exposure:[...]},  # equity starts 1.0; downsample to <=1500 points
 split_date:"YYYY-MM-DD",
 stats:{develop:{...}, unseen:{...}, full:{...}},   # each: cagr_pct, vol_pct, sharpe, max_dd_pct, time_in_market_pct, trades_per_year,
                                                    #       bench_cagr_pct, bench_max_dd_pct, excess_vs_bench_pt, excess_vs_matched_pt
 after_tax:{cagr_pct, bench_cagr_pct, tax_paid_pct_of_final, method:"avg-cost lots, VA+fed 29.75% short / 20.75% long, losses carried"},
 verdict:"PASS"|"FAIL"|"BASELINE", verdict_reason, p_value, trials:{n, p_bonferroni},
 leak_check:{ok:bool, checked:int, mismatches:[{date, full, truncated}]},
 yearly:[{year, strat_pct, bench_pct}],
 warnings:[...]}
```

## Model plugin API (what Claude or Soren drops in)
File `<data_dir>/models/<slug>.py` (data_dir = mt.predict.data_dir()), or POST /api/models, or `mt model add FILE`.
```python
NAME = "Trend + vol cap"          # shown in the app
DESCRIPTION = "one line"
SYMBOL = "QQQ"                    # default test symbol
def signal(d):
    # d["dates"] numpy datetime64[D]; d["close"] price; d["adj"] total-return adjusted close (numpy float arrays)
    # return numpy array len(d["adj"]): target exposure per bar, 0..1.5 (1 = fully invested, >1 = margin), NaN = warm-up
    # value at bar t may use data up to and including bar t's close; it is traded and earns from bar t+1 (lag 1).
```
Engine rules (fixed, shown in UI): lag 1 bar; cost `cost_bps` per unit of turnover (default 5); exposure clipped to [0, 1.5];
cash earns 3-month T-bill (FRED DGS3MO, strictly prior obs) when cash=tbill; borrowed part (exposure>1) pays T-bill + margin spread
(margin_rate default 0.113 annual = Fidelity, charged on (exposure-1)); 60/40 develop/unseen split; verdict uses mt.predict thresholds
(unseen excess vs exposure-matched >= +1 pt/yr, block-bootstrap p < 0.05, develop sign holds); every plugin run is a trial in the
trials ledger (multiple-testing p shown). Leak check: re-run signal on data truncated at ~24 sampled bars; any value differing from the
full-data value at that bar = look-ahead LEAK (verdict forced to FAIL, flagged red).
Benchmark = buy & hold same symbol, same cash rules. Tax: taxable account, VA+federal 29.75% short-term / 20.75% long-term,
average-cost basis, holding period from weighted entry date, losses carried forward, tax paid each Dec 31 from equity; benchmark taxed only
on final liquidation (shown separately).

CLI: `mt model list`, `mt model add FILE`, `mt model test ID [--sym QQQ] [--json]` (same backtest as the app).
Built-ins exposed: buyhold, s1, trend200, mom12_1, rsi2 (from mt.predict.SIGNALS) plus a shipped example plugin `example_trend_vol.py`.

## Honesty rules (UI must show)
- Forecast pages carry the tested record (track.lookup: 90%/50% band coverage, n, label) and a fixed line: "Direction: no proven edge in tested data. Bands: calibrated range, not a call."
- Risk/PEAD outputs show their NO-EDGE / risk-control-only verdict labels as returned.
- Lab verdict badge, unseen-period stats first, leak check, trials count. Never call a model "predictive" without PASS.
