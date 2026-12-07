# Mean-centering pre-registration (written 2026-12-05 BEFORE anything in this study was run)

Question: should the predict-v3 forecast center its standardized distribution on the MEAN instead of the MEDIAN? One candidate, one trial.
Nothing here is re-specified after results are seen; any follow-up is a new trial with a new PREREG.
Before this file was written only `mt.predict.load_series("QQQ")` was called to check the data connection (it printed first/last date and bar count). No forecast,
coverage or skill number was computed or looked at in this study.

## Where centering applies in mt/predict.py (read, not changed)
`forecast_at(prep, t, h, method)`:
1. `Ys` = standardized h-day log-return sums `Y[s] = sum(r[s+1..s+h]) / (sig[s] * sqrt(h))` for all origins s whose window is realized by t (`s <= t-h`),
   at least 250 of them. These sums are the unit that is bootstrapped (the "standardized residuals" of the filtered historical simulation).
2. `med = median(Ys)` (reference) and `Yc = Ys - med`. Quantiles `qY = quantile(Yc, LEVELS)`.
3. `shift = (DRIFT_SHRINK * mu[t] - drag[t]) * h` with DRIFT_SHRINK = 0.25, mu[t] = expanding mean daily log return of the training window (bars <= t),
   drag = trailing-year dividend drag.
4. `qlog = shift + sig[t] * sqrt(h) * qY`. So in the reference the MEDIAN h-day log return equals `shift`; the Y distribution is negatively skewed, so its mean is
   below its median and the whole predictive distribution sits roughly (median - mean) * scale below where a mean-`shift` distribution would put it.
5. `path_matrix` (fan, drawdown, density) subtracts `(k/h) * sqrt(h) * med_Y` the same way (med_Y is whatever `med` was).

## Candidate (single variant)
Identical to the reference in every respect except line 2: `med = mean(Ys)` instead of `median(Ys)`, i.e. the expected-window mean of the standardized
residuals is subtracted before bootstrapping, so the MEAN h-day log return of the forecast distribution equals `shift`.
The drift term `shift` is byte-identical to the reference (the expanding-window historical mean log return of the training window, with the existing
DRIFT_SHRINK = 0.25 and dividend drag). The drift is NOT re-tuned and NOT un-shrunk. (The wording "keep the unconditional drift at the historical mean log return of
the training window" is read as "leave the drift term as it is".) Volatility (EWMA 0.94 / 1y blend), empirical tails, no scale calibration: all unchanged.
This is exactly `method={"vol":"blend","cal":False,"tail":"emp","center":"mean"}` of the existing `forecast_at`; no change to mt/predict.py is needed or made.
Reference = `{"vol":"blend","cal":False,"tail":"emp"}` = `predict.METHOD` (predict-v3), asserted equal at run time.

## Fixed setup
- Symbols (28): index ETFs QQQ SPY IWM; stocks AAPL MSFT NVDA AMZN GOOGL META JPM BAC XOM CVX JNJ PFE UNH PG KO WMT HD CAT BA DIS INTC CSCO PEP MRK TXN.
  Prices: Yahoo daily via `predict.load_series` (adjusted close for returns, close for outcomes, exactly as `predict.evaluate`). A symbol is DROPPED (and listed,
  not replaced) if its data cannot be loaded or it has fewer than 36 usable origins >= 2010-01-01.
- h = 21 trading days. Origins = `predict.origins_monthly(d, 21, 5, prep)` (the `mt forecast-eval` machinery: month-end bars, 5 years minimum history,
  >= 250 realized standardized windows, outcome realized) restricted to origin date >= 2010-01-01. Stocks lacking history simply start later.
- Origin-month set M = all calendar months with at least one origin from any kept symbol, sorted. Develop = first round(0.6 * |M|) months, UNSEEN = the rest
  (the first unseen month defines a date boundary used for every subset below).
- Outcome y = log(close[t+21]/close[t]); forecast quantiles `qlog` (p05 p25 p50 p75 p95) of each method at the same origin.

## Metrics (per origin month, equal-weight mean across the symbols that have an origin that month; then over months)
- Pinball loss L = sum over the 5 levels of the pinball loss (5 x `predict.pinball`; skill is scale invariant). Pinball skill = (1 - mean L_cand / mean L_ref) * 100.
  Note: raw log-return units, so higher-volatility stocks weigh more; per-symbol skills are reported but are not part of the rule.
- Coverage_90 = share of outcomes in [p05, p95]; coverage_50 = share in [p25, p75] (inclusive). Reported for reference and candidate (also QQQ alone,
  where the reference walk-forward was 83.1% / 43.4% over its full history).
- PIT calibration: share of outcomes strictly below each of p05 p25 p50 p75 p95 (nominal 5 25 50 75 95), reference and candidate, plus mean absolute deviation.
- Log-score skill of the density: NOT AVAILABLE. predict produces an empirical sample, not a density (it only has PIT/quantiles), and no kernel is
  pre-specified, so no log score is computed.
- Uncertainty: paired stationary (Politis-Romano) block bootstrap over origin months, mean block 3, 2000 draws, seed 13 (`predict.boot_idx`),
  same resampled month indices for reference and candidate; 95% percentile CI (alpha 0.05, single candidate). Done separately for develop and unseen, pooled and per class.
- Classes: index ETFs (QQQ SPY IWM) vs stocks (the rest), month means within the class, same date boundary as the pooled split.
- Also reported (information only): per-symbol unseen and develop pinball skill with CI, mean shift of the p50 (candidate - reference), per-class numbers.

## KEEP rule (ALL required)
1. Unseen pooled pinball skill: 95% CI lower bound > 0.
2. Develop pooled pinball skill (point) > 0 (no sign flip).
3. Unseen pooled coverage_90 of the candidate within 90 +/- 3 (i.e. 87 to 93), OR at least 2.0 points closer to 90 than the reference.
4. Unseen pooled coverage_50 of the candidate strictly closer to 50 than the reference.
5. No symbol class (index ETFs, stocks) has a significantly negative UNSEEN pinball skill (class 95% CI upper bound < 0 fails).
Otherwise REJECT and predict-v3 stays as is. KEEP only means "the evidence supports considering adoption"; adoption is a separate decision by Soren and no
adoption change is made by this study.

## Bookkeeping and honesty notes
- One trial is appended to the trials ledger (`forecast:meancenter_v1`), with the verdict. Re-running is not a new trial (ledger de-duplicates).
- Run ONCE. A re-run is allowed only if the script crashed or hit a data-access failure before printing any metric; such a fix may not change anything defined here.
- Overlap with what was already seen: the earlier post-hoc look at mean-centering used QQQ SPY IWM and 8 other symbols over their full walk-forward history, which
  overlaps this study's index ETFs and time span. The 25 stocks and the 2010+ origin set are new for this question but share calendar time (market-wide moves are
  correlated across symbols), so this test is fresh in specification, not fully independent data. Stated up front.
- The UNSEEN part (~last 40% of origin months, roughly 2020-2026) contains the 2020 crash and the 2022 bear market; coverage is noisy at this sample size.
- run.py verifies the SHA-256 of this file against PREREG.sha256 before computing anything and prints it; RESULTS.md quotes it, plus the SHA-256 of mt/predict.py at run time.
