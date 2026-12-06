# Range-volatility pre-registration (written 2026-12-06 BEFORE any forecast, coverage, loss or skill number of this study was computed)

Question: does replacing r^2 by a range-based (OHLC) daily variance proxy, inside predict-v4's volatility blend, improve the 21-day quantile and volatility forecast? Family of 3 candidates, 3 trials. Nothing here is re-specified after results are seen; any follow-up is a new trial with a new PREREG.

Before this file was written: CLAUDE.md-level context, mt/predict.py (docstring, fhs_prepare, forecast_at, origins_monthly, evaluate, cal_factor) and tools/bandcal/{PREREG.md, run.py} were read. tools/*/PREREG.md were grepped for symbol lists. The Yahoo chart payload was loaded for SPY and CVS and for the invalid ticker ZZZZ, ONLY to print the number of bars, first/last date and the number of bars dropped for missing open/high/low (0 and 0) and to confirm the open/high/low fields exist. No proxy, volatility, forecast, coverage or loss was computed.

## Reference and candidates
- REF = `predict.METHOD` = `{"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}` (predict-v4), asserted equal at run time. REF is run through `predict.fhs_prepare` / `predict.forecast_at` unchanged, on the OHLC series defined below (same bars as the candidates, so the comparison is paired on identical data).
- In predict-v4 the daily variance proxy is x_t = r_t^2, r_t = log(adj_t/adj_{t-1}). `fhs_prepare` uses it in (a) the EWMA leg, lambda 0.94, seeded with mean(x[1:26]) at bar 25, and (b) the 252-bar trailing-mean leg; sig^2 = 0.5*EWMA + 0.5*trailing; Y_s = (sum of r over s+1..s+h) / (sig_s*sqrt(h)); the quantiles are `shift + sig_t*sqrt(h)*q(Y windows realized by t, centred on their mean)`.
- Each candidate replaces x_t by a range-based proxy in BOTH legs (same lambda, seed rule, 252-bar window, 50/50 blend, same Y construction from close-to-close adjusted returns, same mean centre, same shift, empirical tail, no calibration). Nothing else changes. Implementation: `run.py` rebuilds ev, rv, sig, Y of the `fhs_prepare` dict with x in place of r^2 (a built-in check requires that the rebuild with x = r^2 reproduces `fhs_prepare` to 1e-12; failure aborts) and calls the unchanged `predict.forecast_at`.
- Notation (all on ADJUSTED prices; o, h, l, c = log of adjusted open, high, low, close; adjusted O/H/L = raw O/H/L * adj/close, the same factor as the close): u = h - o, d = l - o, cc = c - o (open-to-close), ov = o_t - c_{t-1} (overnight, c_{t-1} = log adj close of the previous kept bar), so r_t = ov_t + cc_t.
  1. PARKINSON: x = (h - l)^2 / (4 ln 2).
  2. GARMAN-KLASS: x = 0.5*(h - l)^2 - (2 ln 2 - 1)*cc^2.
  3. YANG-ZHANG-STYLE DAILY PROXY: x = ov^2 + k*cc^2 + (1 - k)*RS, RS = u*(u - cc) + d*(d - cc) (Rogers-Satchell), k = 0.34/(1.34 + 1) = 0.14530 (the Yang-Zhang constant 0.34/(1.34+(n+1)/(n-1)) with n -> infinity; a fixed constant, not tuned).
- Scale: the proxies are the textbook unbiased-in-theory formulas, used with NO fitted rescaling. (1) and (2) are intraday estimators and exclude the overnight gap, so their level is below r^2; this is by specification, because the empirical standardized windows Y are built with the same sig, so a constant level factor cancels in the forecast distribution (the forecast differs only through time variation of the ratio). The realized mean ratio mean(x)/mean(r^2) per symbol is reported for information, not used. No constant is fitted to outcomes.
- Bar rule: x_0 = 0 as in predict (r_0 is NaN -> 0). A bar with open/high/low missing is dropped from the series for REF and candidates alike (listed per symbol in results.json). High/low are repaired to contain the open and close (high = max(high, open, close), low = min(low, open, close)); no bar is dropped for that. Any sig_t that is not finite or <= 0 at an origin aborts the run (no write).

## Data and symbols (fixed list, written before any data of these names was loaded)
- OHLC loader `tools/rangevol/ohlc.py`: `predict.parse_chart` (same Yahoo chart URL/params as `predict.load_series`, drops None closes and the unsettled bar) restricted to bars with open/high/low present, adjusted as above. `mt/predict.py` is not edited.
- Index ETFs: QQQ SPY IWM (same series as tools/meancenter and tools/bandcal; not fresh data, the user's brief lists them).
- Stocks (30), none in any other tools/*/PREREG.md|run.py|PROTOCOL*.md (meancenter, bandcal, regcenter, data_hunt, and the concurrently written tools/spillover and tools/ensemble, as they stood at 2026-12-06 19:5x; checked by assertion in run.py): CMI GD NOC ADP MMC AFL WM ETN PH DUK AEP NEE SYY CLX ROST TJX TROW STT CAG SJM HRL KR FAST BAX ZBH LH EIX ED NSC CSX. Chosen from large-cap membership alone; no price or result was looked at. REVISION (made before any forecast, loss or skill number was computed, at 2026-12-06 19:5x): the first draft of this list overlapped 14 names with the sibling studies tools/spillover and tools/ensemble written in the same minutes; the 14 overlapping names (CVS EMR USB PNC CB ALL SYK BDX ITW OXY KMB GIS HSY MDLZ) were replaced by TROW STT CAG SJM HRL KR FAST BAX ZBH LH EIX ED NSC CSX, chosen by sector spread and long history only, and this file was re-hashed. The other 16 names and everything else are unchanged. DISCLOSURE: the "59-ticker track" (mt-track-2026-12-05) cited in tools/regcenter is not enumerated anywhere in the repo, so overlap with it cannot be excluded by check; the names were chosen to avoid every universe listed in the repo.
- A symbol is DROPPED (listed, not replaced) if its data cannot be loaded or it has < 36 usable origins >= 2010-01-01.

## Forecast, origins, outcomes
- h = 21. `prep = predict.fhs_prepare(d, 21, "blend")` on the OHLC series; origins = `predict.origins_monthly(d, 21, 5, prep)` of REF restricted to origin date >= 2010-01-01 (month-end bars, 5 years of history, >= 250 realized standardized windows, outcome realized). Each candidate must have the same realized-window count at t-h and finite sig at those origins (else abort).
- Forecast at t: `predict.forecast_at(prep_x, t, 21, METHOD)`, quantiles `qlog` p05 p25 p50 p75 p95. Outcome y = log(close[t+21]/close[t]).
- Periods: M = all calendar months with an origin from any kept symbol, sorted. Develop = first round(0.6*|M|) months, UNSEEN = the rest. The first unseen month is the date boundary for every subset.

## Leak checks (a failure aborts the run and nothing is written)
- Code audit (done when this file was written): forecast at t uses Y windows realized by t (`Y[:t-h+1]`), sig[t], mu[t], drag[t], all trailing. The range proxies at bar i use only bars <= i (open, high, low, close of day i and close of day i-1).
- Truncation test: for every 5th origin of every symbol plus the last, rebuild the OHLC series truncated to bars <= t, rebuild every method's prep from it, forecast at t, and require quantiles equal to the full-series ones (max abs diff < 1e-9).
- Identity test: rebuild with x = r^2 equals `fhs_prepare` (sig, Y, ev, rv) to 1e-12 on every symbol.
- Costs do not apply: forecast-distribution test; no position, return or trade is simulated. Not a trading signal.

## Metrics (per origin month: equal-weight mean across the kept symbols with an origin that month, then over months; as in tools/bandcal)
- Pinball loss L = sum over the five levels of the pinball loss. Pinball skill = (1 - mean L_cand/mean L_ref)*100, %.
- QLIKE of the h-day variance: F_t = h * sig_t^2 * var(Ys) (Ys = the standardized windows realized by t, i.e. the variance of the h-day log return implied by that method's distribution; this makes methods with a different proxy level comparable), RV_t = sum of r^2 over t+1..t+h (close-to-close, from adj, identical for all methods), floored at 1e-8; QLIKE = RV/F - ln(RV/F) - 1. QLIKE skill = (1 - mean QLIKE_cand/mean QLIKE_ref)*100.
- Coverage_90 = share of outcomes in [p05, p95]; coverage_50 = share in [p25, p75] (inclusive). Reported for REF and each candidate. Band widths and PIT shares reported for information.
- Uncertainty: paired stationary block bootstrap over origin months, mean block 3, 2000 draws, seed 13 (`predict.boot_idx`), same resampled months for REF and each candidate. Because there are 3 trials, the decisive interval is the BONFERRONI 98.33% percentile interval (percentiles 0.833 and 99.167); the plain 95% interval is shown too. Done for develop and unseen, pooled; per class (index ETFs, stocks) and per symbol are information only.

## KEEP rule (per candidate; ALL required)
1. UNSEEN pooled pinball skill: 98.33% CI lower bound > 0 (strictly).
2. DEVELOP pooled pinball skill point estimate > 0.
3. UNSEEN pooled cov90 of the candidate within 87 to 93 inclusive, OR strictly closer to 90 than REF's.
4. UNSEEN pooled QLIKE skill point estimate > 0.
Otherwise REJECT (predict-v4 unchanged, nothing in mt/ edited). KEEP only means "consider adoption"; the code change is a separate decision of the project owner and would be a change of `fhs_prepare` (see RESULTS.md if any KEEP).

## Bookkeeping and honesty
- Run ONCE. A re-run is allowed only if the script crashed or hit a data-access failure before printing any metric, and such a fix may not change anything defined here.
- No trial is written to the owner's trials ledger from this directory (that would write outside tools/rangevol); the 3 trials are to be recorded by the owner. Bonferroni with m = 3 is applied via the 98.33% interval; earlier trials in the owner's ledger are not visible from the sandbox and are not counted.
- Overlap: the ETF series and the calendar overlap earlier studies (the unseen period includes the 2020 crash and 2022 bear market); stocks share the market factor, so symbols are correlated and the month-block bootstrap handles this only by pooling by month. Yahoo history is as downloaded on the run date; the truncation test checks look-ahead inside the pipeline, not restatement of downloaded history. Yahoo daily OHLC for older dates can be low quality (stale or zero-range bars); the proxy is used as delivered after the repair rule above.
- run.py verifies the SHA-256 of this file against PREREG.sha256 before computing anything. RESULTS.md quotes it and the SHA-256 of mt/predict.py at run time.
