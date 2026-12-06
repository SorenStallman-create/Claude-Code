# Volatility-ensemble / per-ticker-conformal pre-registration (written 2026-12-06 BEFORE anything in this study was run)

Question: does a multi-horizon variance ensemble beat predict-v4's 50/50 EWMA(0.94) + 1y-realized variance blend, and does a per-ticker (rolling, finite-sample conformal) band beat predict-v4's expanding-history empirical standardized-quantile band? Three candidates, three trials. Nothing here is re-specified after results are seen; any follow-up is a new trial with a new PREREG.

Before this file was written: mt/predict.py (module docstring, `fhs_prepare`, `forecast_at`, `cal_factor`, `origins_monthly`, `evaluate`, `boot_idx`, `record_trial`), tools/bandcal/{PREREG.md, run.py} were read, and the symbol lists of tools/*/PREREG.md and tools/*/run.py were grepped. `P.load_series("SPY")` was called once to confirm Yahoo access (it printed the bar count and first date only). No forecast, coverage, QLIKE or skill number was computed or looked at in this study. After this file is hashed, run.py is smoke-tested on SYNTHETIC series only (code path, no real data), then run once on the real symbols.

## Reference and what is shared
- REF = `predict.METHOD` = `{"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}` (predict-v4); asserted equal at run time. Vol forecast sig2 = 0.5 EWMA(0.94) + 0.5 realized-252d variance (daily squared log adjusted-close returns r2; r2[0] = 0). Standardized windows Y[s] = (sum of the next h log returns) / (sig[s] sqrt(h)). Quantiles = shift + sig[t] sqrt(h) x (empirical quantiles of Y[:t-h+1] minus mean(Y[:t-h+1])), shift = (0.25 mu_t - drag_t) h.
- Every candidate changes ONLY what is stated. Everything else (centering on the mean, drift shrink, dividend drag, h = 21, empirical tails, no cal) is predict-v4, via the unchanged `predict.fhs_prepare` / `predict.forecast_at`.
- Disclosure: REF's standardized-quantile band is already built from the ticker's OWN expanding history (not a cross-ticker pool). Candidate 3 therefore tests "rolling 120 month-end windows with a finite-sample conformal quantile" against "full expanding own history, all daily-stepped windows", not "per-ticker vs pooled".

## Candidates
Per-bar variance components at bar i (all trailing; E = recursion seeded at bar 25 with mean r2[1:26], as `fhs_prepare` does):
- E94 = EWMA(lambda 0.94) of r2 (`prep["ev"]`).  E985 = EWMA(lambda 0.985) of r2.
- R63 = mean of r2[i-62..i]; R252 = mean of r2[i-251..i] (`prep["rv"]`).
- E5 = EWMA with alpha = 2/(5+1) = 1/3 (lambda 2/3) of r2, same seed (the "5-day EWMA variance").
- All are NaN until bar 252, so the usable-origin set equals REF's (asserted).

(1) ENS: sig2 = (E94 + E985 + R63 + R252)/4 (equal weights, no fitting). Then Y, sig rebuilt exactly as `fhs_prepare` does (Y[s] = S/(sig[s] sqrt h)) and forecast with `forecast_at(..., REF)`.
(2) ENS+GUARD: as (1), but at bar i where E5 > 2 x R252, sig2 = max(ENS, E94). Y re-standardized with this sig2 (the guard is applied to every historical bar as well as to t).
(3) CONF: vol and Y exactly as REF. Centering exactly as REF (Yc = Y - mean(Ys), Ys = non-NaN Y[:t-h+1]). Calibration set C = the last 120 month-end bars s with s <= t-h, Y[s] finite (their windows are realized by t), from `prep["me"]`; scores Z = Y[s] - mean(Ys). If |C| < 60 the forecast is exactly REF's. Else with n = |C| and Z sorted ascending, for level tau in {0.05, 0.25} offset = Z_(k), k = max(1, floor(tau (n+1))); for tau in {0.75, 0.95}, k = min(n, ceil(tau (n+1))) (finite-sample conformal quantile). p50 is REF's (empirical median of Yc over Ys, unchanged). The five standardized quantiles are then sorted ascending and mapped by `shift + sig[t] sqrt(h) x q` as in `forecast_at`.

## Symbols (written before any real series was analysed)
- Index ETFs (class `index_etfs`): SPY QQQ IWM (same series as tools/meancenter and tools/bandcal: NOT fresh data; requested as part of the holdout).
- Stocks (class `stocks`, 30, FRESH): AZO APD BK BSX CTAS DOV DTE ECL EXC GWW HIG HPQ TSN MKC NUE ODFL ORLY PCAR PEG PGR PPG PRU ROK RSG SHW SWK SRE TRV WEC XEL. run.py asserts that none of these tickers occurs as a word in any tools/*/PREREG.md, tools/insider/PROTOCOL_I1.md or tools/*/run.py other than its own. Chosen from index membership and sector spread alone; no price or result was used. REVISION (made before any real-data forecast, at 2026-12-06 19:5x): the first draft listed 30 other tickers; run.py's freshness assertion showed that 24 of them had meanwhile been used in the newly added tools/rangevol and tools/spillover PREREGs, so the list was replaced by the one above (all absent from every other tools/* PREREG, protocol and run.py at that moment). Hash regenerated. (The 59-ticker track mt-track-2026-12-05 cited by tools/regcenter is not visible here, so overlap with it cannot be checked; disclosed.)
- Data via `predict.load_series` (Yahoo daily; adjusted close for returns, close for outcomes). A symbol that cannot be loaded or has < 36 usable origins >= 2010-01-01 is DROPPED and listed, not replaced.

## Origins, periods
h = 21. Origins = `predict.origins_monthly(d, 21, 5, prep_REF)` with date >= 2010-01-01 (month-end bars). Outcome y = log(close[t+21]/close[t]). M = calendar months with an origin from any kept symbol; develop = first round(0.6 |M|) months, UNSEEN = the rest; same boundary for every subset.

## Leak check (aborts the run, nothing written, on failure)
For every 5th origin of every symbol plus the last, rebuild all preps from `predict.slice_series(d, t+1)` (bars <= t only), recompute the REF, ENS, ENS+GUARD and CONF quantiles at t, require max abs difference to the full-series ones < 1e-9. Code audit: ENS/GUARD sig is trailing at every bar; Y[s] uses returns up to s+h and is admitted only for s <= t-h; CONF uses `me` bars s <= t-h only.
Costs do not apply: this is a forecast-distribution test (pinball, QLIKE, coverage). No positions, returns or trades are simulated. Not a trading signal.

## Metrics (per origin month: equal-weight mean across symbols with an origin that month, then over months)
- Pinball loss L = sum over the 5 levels (p05 p25 p50 p75 p95) of the pinball loss. Pinball skill = (1 - mean L_cand / mean L_ref) x 100.
- QLIKE (candidates 1, 2 only; candidate 3 shares REF's vol): per origin q = (rv/sig_t)^2 - ln((rv/sig_t)^2) - 1 with sig_t the daily vol forecast at t and rv = sqrt((cs2[t+h]-cs2[t])/h) the realized daily vol over the next h bars (as `predict.evaluate`). QLIKE skill = (1 - mean q_cand / mean q_ref) x 100.
- Coverage90 = share of outcomes in [p05, p95], coverage50 in [p25, p75] (inclusive). Band widths and PIT shares (info only).
- Uncertainty: paired stationary block bootstrap over origin months, mean block 3, 2000 draws, seed 13 (`predict.boot_idx`), the same resampled months for REF and every candidate. Bonferroni for 3 trials: alpha = 0.05/3, so the CI is the 98.33% percentile interval (percentiles 0.8333 and 99.1667). Done for develop and unseen, pooled (the rule) and per class (info).

## KEEP rule, per candidate (ALL required)
1. Unseen pooled pinball skill: 98.33% CI lower bound > 0.
2. Develop pooled pinball skill point estimate > 0.
3. (Candidates 1 and 2 only) Unseen pooled QLIKE skill point estimate > 0.
4. Unseen pooled cov90 of CAND within [87, 93], OR strictly closer to 90 than REF.
5. Unseen pooled cov50 of CAND strictly closer to 50 than REF.
Otherwise REJECT (predict-v4 unchanged). KEEP only means "consider adoption"; adoption in mt/predict.py is a separate decision. Candidates are judged independently (no composition rule is pre-specified; if both 1 and 2 are kept, that is reported and the owner picks).

## Bookkeeping and honesty
- Run ONCE. A re-run is allowed only if the script crashed or hit a data-access failure before printing a metric, and then only fixing that, nothing defined here.
- Three trials appended to the trials ledger (`predict.record_trial`, signals `forecast:ensemble_v1`, `forecast:ensemble_guard_v1`, `forecast:conformal_v1`), de-duplicated on key.
- Overlap: ETFs are not fresh; stocks share the market factor and calendar (the unseen period includes 2020 and 2022), so symbols are correlated and the test is fresh in symbols, not in calendar time. Bootstrap pools by month only.
- QLIKE on a 21-day realized variance is a noisy target; the pinball rule is the primary gate.
- Data vintage: Yahoo adjusted closes as downloaded on the run date. The truncation test checks look-ahead inside the pipeline, not restatement of history.
- run.py verifies the SHA-256 of this file against PREREG.sha256 before computing; RESULTS.md quotes it and the SHA-256 of mt/predict.py at run time (which must not change: asserted equal to METHOD above).
