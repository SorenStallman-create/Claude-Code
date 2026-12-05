# Band-calibration pre-registration (written 2026-12-05 BEFORE anything in this study was run)

Question: the forecast predict-v4 (mean-centred, adopted 2026-12-05) still has bands that run slightly narrow (QQQ walk-forward: 90% band 86.0%, 50% band 47.4%, per CLAUDE.md). Does nested scale calibration (`cal: True`) bring the bands closer to nominal on UNSEEN data without making the pinball loss worse? One candidate, one trial. Nothing here is re-specified after results are seen; any follow-up is a new trial with a new PREREG.

Before this file was written: CLAUDE.md, tools/meancenter/{PREREG.md, run.py, RESULTS.md, results.json} and mt/predict.py (forecast_at, cal_factor, fhs_prepare, origins_monthly, evaluate, record_trial) were read. `import mt.predict` was run only to print the VERSION, METHOD and CAL_MIN_ORIGINS constants. No data was loaded, and no forecast, coverage or skill number was computed or looked at in this study.

Earlier test of the same candidate: the 2026-12-04 PRE-REGISTRATION in mt/predict.py tested this scale calibration (its candidate (c)) against the v1 reference on 11 symbols and rejected it (unseen 50% band 43.3 -> 44.8, gate 45; pooled pinball +0.01%). This study re-tests it on different symbols against the v4 reference under the rule below, which is stricter on pinball and looser on the 50% band than that gate. It is counted as a new trial, and the earlier rejection is disclosed here.

## Candidate (single variant)
- REF = `predict.METHOD` = `{"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}` (predict-v4). Asserted equal to `P.METHOD` at run time.
- CAND = `{"vol": "blend", "cal": True, "tail": "emp", "center": "mean"}`. The only difference is `cal`.
- What `cal` does (`predict.cal_factor`, read, not changed): for the forecast at origin t, c = the 0.90 quantile of e over earlier month-end origins s <= t-h, where e = (y - q50)/(q95 - q50) if y > q50, else (q50 - y)/(q50 - q05); y is the realized h-day log return (realized by t), and q05/q50/q95 are that origin's own out-of-sample base forecast. c is clipped to [0.7, 2.0] and set to 1 when fewer than 60 such origins exist. The centred standardized quantiles are multiplied by c about the forecast mean; the shift (drift) is unchanged.
- Why this one: (1) it already exists in the code and was specified before any result (2026-12-04, candidate (c)); (2) its only inputs are earlier realized outcomes, so it is nested and leak-free; (3) it has no constant chosen here (0.90, the [0.7, 2.0] clip and the 60-origin floor are fixed in the code); (4) it sets the width from observed out-of-sample misses, so no hand-picked inflation factor is needed. A fixed multiplier such as x1.1 would have to be chosen by looking at the observed under-coverage, which is tuning on results, so it is not used. The HAR, implied-vol and GPD candidates were already rejected on 2026-12-04 and are not re-run.
- Known implementation detail (read, not changed): `cal_factor` builds its out-of-sample table from `base = {vol, cal: False, tail}` with no `center` key, so the base forecasts are median-centred, while CAND is mean-centred. c is therefore estimated against a slightly different median than the one CAND uses. This is tested as the code stands. Changing it would be a different candidate and would need its own PREREG.

## Symbols (fixed list, written before any data was loaded)
- Index ETFs (class `index_etfs`): QQQ SPY IWM. These are the same series and calendar as the three ETFs in tools/meancenter, so this class is not fresh data. The user's brief lists them for the holdout.
- Stocks (class `stocks`, 30 names, none in the meancenter list of 25): ADBE AMD COST NFLX QCOM CMCSA INTU AMGN GILD ISRG LRCX AMAT MU ADI SBUX (Nasdaq-100 members) and MCD NKE V MA LLY ABT ORCL IBM TGT MS WFC HON UPS LMT DE (large caps). Chosen by the author from index membership alone; no price, forecast or result was used.
- Data: `predict.load_series` (Yahoo daily), as in `predict.evaluate`: adjusted close for returns, close for outcomes. A symbol is DROPPED (listed, not replaced) if its data cannot be loaded or it has fewer than 36 usable origins >= 2010-01-01.

## Forecast and origins (same machinery as tools/meancenter)
- h = 21 trading days. `prep = predict.fhs_prepare(d, 21, "blend")`. Origins = `predict.origins_monthly(d, 21, 5, prep)` restricted to origin date >= 2010-01-01 (month-end bars, 5 years of history, >= 250 realized standardized windows, outcome realized).
- Forecast at t: `predict.forecast_at(prep, t, 21, method)` for REF and CAND, quantiles `qlog` (p05 p25 p50 p75 p95).
- Outcome y = log(close[t+21] / close[t]), used only in the score.
- Periods: M = all calendar months that have an origin from any kept symbol, sorted. Develop = first round(0.6 x |M|) months; UNSEEN = the rest. The first unseen month is the date boundary for every subset.

## Leak checks (part of the run; a failure aborts the run and nothing is written)
- Code audit (done when this file was written, predict.py `forecast_at`, `cal_factor`, `fhs_prepare`): the forecast at t uses Y windows realized by t (`Y[:t-h+1]`), `sig[t]`, `mu[t]` and `drag[t]` (all trailing), and calibration-table rows with origin s <= t-h only, whose outcomes `lc[s+h]` are realized by t.
- Truncation test (run.py): for every 5th origin of every symbol, plus the last origin, rebuild the series truncated to bars <= t (`predict.slice_series(d, t+1)`), call `fhs_prepare` and `forecast_at` on it, and require REF and CAND quantiles to equal the full-series ones (max abs difference < 1e-9). Any difference is look-ahead and aborts the run.
- Costs do not apply. This is a forecast-distribution test (pinball loss and quantile coverage). No position, return or trade is simulated and no trading cost is computed. The output is not a trading signal.

## Metrics (as in tools/meancenter; per origin month: equal-weight mean across the symbols with an origin that month, then over months)
- Pinball loss L = sum over the five levels of the pinball loss. Pinball skill = (1 - mean L_cand / mean L_ref) x 100, in %.
- Coverage_90 = share of outcomes in [p05, p95]; coverage_50 = share in [p25, p75] (inclusive). Reported for REF and CAND.
- Band width (information only): mean of (p95 - p05) and (p75 - p25), in %, for REF and CAND.
- PIT: share of outcomes strictly below each forecast quantile (nominal 5 25 50 75 95), with mean absolute deviation from nominal.
- Uncertainty: paired stationary (Politis-Romano) block bootstrap over origin months, mean block 3, 2000 draws, seed 13 (`predict.boot_idx`), the same resampled months for REF and CAND, 95% percentile CI. Done separately for develop and unseen, pooled and per class.
- Classes: index ETFs and stocks, with month means within the class and the same date boundary as the pooled split.
- Information only (not part of the rule): per-symbol skill and coverage, QQQ over all origins since 2010, mean p50 shift.
- Log-score skill of the density: NOT computed (predict produces an empirical sample, and no density is pre-specified).

## KEEP rule (ALL required; unseen unless stated)
1. Unseen pooled pinball skill: 95% CI lower bound > 0. Decision: strictly above 0, not merely "not significantly negative". A band fix has to improve the score, not only move coverage. This is the bar tools/meancenter applied (its check 1).
2. Develop pooled pinball skill (point estimate) > 0.
3. Unseen pooled cov90 of CAND within 90 +/- 3 (87 to 93 inclusive), OR at least 2.0 points closer to 90 than REF.
4. Unseen pooled cov50 of CAND strictly closer to 50 than REF.
5. No class has a significantly negative UNSEEN pinball skill (a class 95% CI upper bound < 0 fails).
Otherwise REJECT: predict-v4 stays as it is and nothing in mt/ is changed. KEEP only means "consider adoption". Adoption (`cal: True` in `predict.METHOD`) is a separate decision by the project owner.

## Bookkeeping and honesty
- One trial is appended to the trials ledger (`predict.record_trial`, signal `forecast:bandcal_v1`, symbol `33-symbol holdout`, start 2010). Re-running is not a new trial, since the ledger de-duplicates on that key.
- Run ONCE. A re-run is allowed only if the script crashed or hit a data-access failure before printing any metric. Such a fix may not change anything defined here.
- Overlap: QQQ SPY IWM are the same series and calendar as tools/meancenter's ETFs, so the ETF class is not independent of that study. The 30 stocks are new. Stocks share the market factor, so symbols are correlated; the month-block bootstrap handles this only by pooling by month.
- The same candidate was rejected on 2026-12-04 (see above). This run is a second trial of it.
- The unseen period (about 2020-02 to 2026-10) includes the 2020 crash and the 2022 bear market. Coverage at this sample size is noisy.
- Data vintage: Yahoo adjusted closes are as downloaded on the run date. This matches `predict.evaluate`. The truncation test checks look-ahead inside the pipeline, not restatement of the downloaded history.
- Bonferroni: the rule is one pre-registered test, so no adjusted p is shown. The count of earlier trials in the owner's ledger is not visible from the sandbox.
- run.py verifies the SHA-256 of this file against PREREG.sha256 before computing anything and prints it. RESULTS.md quotes it, and the SHA-256 of mt/predict.py at run time.
