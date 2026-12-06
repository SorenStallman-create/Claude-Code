# Cross-asset volatility spillover: pre-registration (written 2026-12-06 BEFORE any forecast in this study was computed)

Question: does cross-asset volatility information improve predict-v4's 21-day volatility and quantile forecast for single stocks and ETFs? Two candidates (a family of 2), one run. Nothing here is re-specified after results are seen; any follow-up is a new trial with a new PREREG.

Before this file was written: CLAUDE.md-style context, mt/predict.py (docstring, fhs_prepare, forecast_at, origins_monthly, evaluate), tools/bandcal/{PREREG.md, run.py} and the symbol lists in tools/*/PREREG.md were read. The only data access was one `predict.load_series("SPY")` call to confirm Yahoo is reachable (it printed the bar count and the first/last date). No forecast, variance, beta, coverage, loss or skill number was computed or looked at.

## Reference and candidates (everything not stated here is predict-v4 METHOD, unchanged; mt/predict.py is NOT edited)
- REF = `predict.METHOD` = `{"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}` (predict-v4), asserted at run time. REF variance at bar s: `blend2[s] = 0.5*ewma[s] + 0.5*rv252[s]` (the `fhs_prepare` "blend", daily variance, adjusted-close log returns, EWMA 0.94).
- Both candidates only replace the daily-variance series `sig2[s]` in the prepared object, for EVERY bar s (so the historical standardized windows Y = S/(sig*sqrt(h)) are standardized by the candidate's own variance forecast, exactly as predict-v4 does with its own). Then `forecast_at(prep_cand, t, 21, METHOD)` is called unchanged: empirical tail, mean-centred, no calibration, same drift/shift. Implemented by copying the prep dict from `fhs_prepare(d, 21, "blend")` and recomputing `sig`, `Y`, `cntY` with the same formulas as `fhs_prepare` (S = sum of the next h log returns).
- Candidate S (market spillover): `sig2_S[s] = 0.7*blend2[s] + 0.3*(beta[s]^2 * spy_blend2[s] + idio[s])`.
  - beta[s] = OLS slope of own daily log return on SPY daily log return over the last 252 bars ending at s inclusive (own bars; SPY return matched by date; pairs with a missing return excluded; at least 200 valid pairs, else fall back below). idio[s] = residual variance over the same window = var(own) - beta^2 var(SPY) (sample variances with means removed, floored at 0). Both are point-in-time (use bars <= s only).
  - spy_blend2[s] = SPY's `blend2` at the latest SPY bar dated <= date of own bar s.
  - Weights 0.7/0.3 are fixed now. No tuning, no alternative weights are run.
  - Fallback: where beta/idio/spy_blend2 is unavailable (fewer than 200 pairs or SPY blend undefined), `sig2_S[s] = blend2[s]`. This only matters in the first years of a series; origins are >= 2010 with >= 5 years of history.
  - For SPY itself S reduces to REF (beta = 1, idio = 0), so SPY contributes zero skill by construction; it is kept in the pool as specified.
- Candidate X (cross-section shrink): `sig2_X[s] = 0.8*blend2[s] + 0.2*peer2[s]`, peer2[s] = arithmetic mean of the peers' `blend2`, each taken at the latest peer bar dated <= date of own bar s (point-in-time; the peer's own blend uses only its bars <= s). Peers with undefined blend2 at s are skipped; the own symbol is never its own peer. If fewer than 3 peers are defined at s, `sig2_X[s] = blend2[s]`.
- Weights 0.8/0.2 fixed now.

## Groups and peers (fixed now; peers are disjoint from every judged symbol)
- tech: AAPL MSFT NVDA GOOGL META INTC CSCO ADBE AMD QCOM
- financial: JPM BAC GS MS C WFC AXP V MA COF
- energy: XOM CVX COP SLB EOG HAL DVN APA BKR HES
- health: JNJ PFE UNH MRK ABT LLY AMGN GILD BMY MDT
- other (staples/consumer/industrial; "staples/other" in the brief): PG KO WMT PEP COST MO PM CL MCD HD
- Equity-index ETFs (SPY QQQ IWM) use the other two of {SPY, QQQ, IWM} as peers (2 peers, so the fewer-than-3 rule makes X equal REF for them; this is the pre-registered consequence of "SPY/QQQ/IWM peers" and is reported, not fixed afterwards). The ETFs are therefore a test of S only.
- A peer that cannot be loaded is dropped from the peer mean and listed; peers are not replaced.

## Judged symbols (30 fresh + 3 ETFs; fixed before any data was used)
Checked against every tools/*/PREREG.md (meancenter 25, regcenter 30, bandcal 30 stocks, data_hunt 25) and predict.DEFAULT_SYMBOLS: none of the 30 appears there. The "59-ticker track" list (regcenter motivation) is not visible from the repo, so overlap with it cannot be excluded.
- tech: CRM ACN AVGO KLAC ADSK NTAP
- financial: BLK SCHW USB PNC MET CB
- energy: OXY PSX MPC VLO KMI WMB
- health: TMO BDX SYK CVS CI REGN
- other: KMB GIS MDLZ HSY ITW EMR
- Index ETFs: SPY QQQ IWM (class `index_etfs`; same series/calendar as the meancenter and bandcal ETFs, so not fresh data; the brief lists them).
- A judged symbol is DROPPED (listed, not replaced) if its data cannot be loaded or it has fewer than 36 usable origins >= 2010-01-01.
- Data: `predict.load_series` (Yahoo daily), adjusted close for returns, close for outcomes, as in `predict.evaluate`.

## Origins, periods
- h = 21. Origins = `predict.origins_monthly(d, 21, 5, prep)` for REF's prep, restricted to origin date >= 2010-01-01. The same origins are used for the candidates (they must be forecastable: candidate sig defined and >= 250 realized windows at t-h; if a candidate prep gives no valid forecast at an REF origin the run aborts as a bug).
- M = all calendar months with an origin from any kept judged symbol. Develop = first round(0.6*|M|) months; UNSEEN = the rest; the first unseen month is the date boundary for every subset.

## Leak checks (a failure aborts the run; nothing is written)
- Code audit: beta, idio and blend2 at s use bars <= s only (trailing windows, EWMA recursion); peers and SPY enter only through their value at the latest bar dated <= the own bar's date; Y windows for the forecast at t are those realized by t (`Y[:t-h+1]`).
- Truncation test: for every 6th origin of every judged symbol plus the last, rebuild the own series, SPY and all peers truncated to dates <= date[t], recompute both candidate preps and REF from scratch, call `forecast_at`, and require the quantiles AND `sig_daily` to equal the full-data ones (max abs difference < 1e-9). Any difference is look-ahead.
- Costs do not apply: this is a forecast-distribution test (pinball, QLIKE, coverage). No position or trade is simulated.

## Metrics (per origin month: equal-weight mean across symbols with an origin that month; then over months)
- Pinball loss L = sum over the five levels (p05 p25 p50 p75 p95) of the pinball loss of `qlog`. Pinball skill = (1 - mean L_cand / mean L_ref) x 100.
- QLIKE per origin = r - ln r - 1 with r = (rv/sig)^2, sig = `sig_daily` of the forecast, rv = realized daily vol over the next h bars = sqrt((cs2[t+h]-cs2[t])/h) from the own adjusted returns (as in `predict.evaluate`). QLIKE skill = (1 - mean QLIKE_cand / mean QLIKE_ref) x 100.
- cov90 = share of outcomes in [p05, p95]; cov50 = share in [p25, p75]. Reported for REF and each candidate.
- Uncertainty: paired stationary block bootstrap over origin months, mean block 3, 2000 draws, seed 13 (`predict.boot_idx`), the same resampled months for REF and candidates. Develop and unseen separately, pooled and per class (index_etfs, stocks) and per group (information only). "97.5% CI" for the 2-trial family means the two-sided interval from the 1.25th and 98.75th bootstrap percentiles (each candidate is tested at a Bonferroni-corrected one-sided 1.25% level); the 95% CI (2.5/97.5) is also shown.
- Information only: per-symbol skills, per-group skills, mean shift of the p50.

## KEEP rule, per candidate (ALL required; judged on the pooled set of kept judged symbols)
1. UNSEEN pooled pinball skill, 97.5% CI lower bound > 0 (strictly).
2. DEVELOP pooled pinball skill point estimate > 0.
3. UNSEEN pooled QLIKE skill point estimate > 0.
4. UNSEEN pooled cov90 of the candidate within [87, 93] inclusive, OR strictly closer to 90 than REF's unseen cov90.
Otherwise REJECT: predict-v4 stays unchanged. KEEP only means "consider adoption"; a change to mt/predict.py is a separate decision by the project owner (this study never edits it).
The classes and groups are not part of the rule; a significantly negative class is disclosed in RESULTS.md as a caveat.

## Bookkeeping and honesty
- Two trials, `forecast:spillover_mkt_v1` and `forecast:spillover_xsec_v1` (symbol `33-symbol holdout`, start 2010), appended to the trials ledger via `predict.record_trial`; ledger de-duplicates, so a re-run is not a new trial. If the trials file is not writable the run continues and says so.
- Run ONCE. A re-run is allowed only if the script crashed or hit a data-access failure before printing any metric, and the fix may not change anything defined here.
- Overlap: stocks share the market factor and the calendar with every earlier study, so the fresh part is the symbols, not the time. The unseen period (about 2020 to 2026) includes the 2020 crash and the 2022 bear market. Candidate S injects SPY information that predict-v4 does not use; the bootstrap pools by month but symbols are correlated.
- Data vintage: Yahoo adjusted closes as downloaded on the run date. The truncation test checks look-ahead inside the pipeline, not restatement of history.
- run.py verifies the SHA-256 of this file against PREREG.sha256 before computing anything, and RESULTS.md quotes it.
