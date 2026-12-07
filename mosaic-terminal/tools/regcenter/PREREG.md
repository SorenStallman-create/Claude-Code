# Regime-center pre-registration (written 2026-12-06 BEFORE any number of this study was computed)

Question: does a volatility-regime-conditional CENTER improve predict-v4's 21-day quantile forecast? One candidate, one trial.
Motivation (disclosed): the 59-ticker track (mt-track-2026-12-05) showed predict-v4 bands hold 89.4%/48.7% pooled but p95 is breached 6.4% (nominal 5) and
only the high-vol regime fails; the scale-calibration test was rejected, suggesting the error is in the center. This candidate was chosen after seeing that table,
so the fresh part of the test is the SYMBOLS, not the calendar (stated up front: market-wide moves are shared across symbols).

## Reference
predict-v4 = `{"vol":"blend","cal":False,"tail":"emp","center":"mean"}` = `predict.METHOD`, asserted at run time.

## Candidate (single variant, no tuning)
Identical to reference except for one added shift of every quantile. In `forecast_at` (point-in-time, uses only Ys windows realized by t):
- Ys as in the reference, `m_all = mean(Ys)`; origin regime for each window s: tercile of `prep["sig"][s]` using the 33.3/66.7 percentiles of `sig[s]` over those same s (s <= t-h).
- Current regime = tercile of `sig[t]` against the same two thresholds.
- `m_r = mean(Ys[s in current regime])`, `n_r` its count, `w = n_r/(n_r+60)`. `delta = w*(m_r - m_all)` (K=60 shrinkage fixed now).
- `q_cand = q_ref + sig[t]*sqrt(h)*delta` for all five levels (width unchanged; only the center moves). Nothing else changes.

## Fixed setup
- Fresh symbols (30), none used in the 59-ticker track or tools/meancenter: T VZ NKE LOW GS MS C WFC AXP UPS FDX DE MMM GE LMT RTX COP SLB MO PM CL MDT BMY TGT ABT DHR LIN EOG HAL SO.
  A symbol is dropped (listed, not replaced) if data fail to load or it has < 36 usable origins >= 2010-01-01.
- h=21, origins = `predict.origins_monthly(d, 21, 5, prep)` with origin date >= 2010-01-01. Origin-month set M; develop = first round(0.6*|M|) months (fit nothing; shown for sign check), UNSEEN = the rest.
- Outcome y = log(close[t+21]/close[t]); quantiles p05 p25 p50 p75 p95. Costs: n/a (forecast quality only).
- Leak checks (run before reporting): (1) assert Ys used at t are all windows with s <= t-h; (2) repeat candidate with the series truncated at t+0 vs full series and assert identical forecasts at a sample of origins; (3) placebo: candidate with regime labels randomly permuted (seed 5) must show skill ~0 (informational, reported).

## Metric (locked)
Pinball loss L = sum of 5 levels of `predict.pinball`; per origin month equal-weight mean across symbols present; skill = (1 - mean L_cand / mean L_ref)*100, UNSEEN pooled.
Uncertainty: paired stationary block bootstrap over months, mean block 3, 2000 draws, seed 13 (`predict.boot_idx`). t = mean paired monthly loss difference (ref - cand) / bootstrap SE.
Also reported: cov90, cov50, share below p05 and above p95, per-class (index/ETF none here; sectors: financials, energy, other), per-symbol skill. Informational only.

## ADOPT rule (ALL required; else NO IMPROVEMENT and stop)
1. Unseen pooled pinball skill > 0 with t >= 2.13 (t>=2 bar tightened by Bonferroni for k=3 center-family trials: meancenter_v1, scale calibration, this one).
2. Develop pooled skill point > 0.
3. Unseen cov90 of candidate no more than 1.0 point farther from 90 than the reference.
4. Placebo skill below half the candidate skill.
Passing means evidence supports adoption; any code change to predict.py is made only after passing and is a separate small commit. Unproven until forward data.

## Bookkeeping
Run ONCE; re-run only if the script crashed before printing any metric, without changing anything defined here. A registered-row is appended to the trials ledger before running (`forecast:regcenter_v1_registered`), and the result row after (`forecast:regcenter_v1`).
run.py verifies this file's SHA-256 against PREREG.sha256 first.
