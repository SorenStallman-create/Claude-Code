# Pre-registration: IV-regression vol + mean centering (C1), locked 2026-12-06 before any run
Reference: predict-v4 (METHOD vol=blend, center=mean, cal=False, tail=emp).
Candidate C1: vol=iv (expanding OLS of next-21d mean r^2 on [1, (IV/100)^2/252, v1 blend variance]) with center=mean, everything else as v4.
Why: the mt/predict.py docstring says the IV blend was "promising enough to be a candidate for a NEW pre-registered round", but it was tested with median centering before the mean-centering fix. This is one trial, the only one in this round.
Symbols: SPY, IWM (^VIX), QQQ (^VXN). h=21, month-end origins, min_years=5, walk-forward.
Split: DEVELOP = first 60% of origins, UNSEEN = last 40%.
Metrics per origin: QLIKE of the sigma forecast (vs realized next-21d vol); pinball of the 5 return quantiles (mean over quantiles); 90% and 50% band coverage.
Paired block bootstrap (2000 draws, block 3 origins, seed 7) on the per-origin loss difference (reference minus C1; positive = C1 better).
KEEP rule (all must hold):
 (1) DEVELOP pooled QLIKE improvement > 0.
 (2) UNSEEN pooled pinball improvement > 0, and its bootstrap 95% CI lower bound > 0 on >= 2 of 3 symbols.
 (3) UNSEEN pooled coverage: 90% band within 90 +/- 3 AND 50% band within 50 +/- 5.
 (4) Leak check: IV at origin t uses only closes <= t (asserted in iv_aligned); reference unchanged.
Otherwise REJECT. On reject, v4 stays and nothing is merged. One trial logged as forecast:ivcenter_c1.
No tuning of the 21-day horizon, the symbols, the split, or the bars after seeing results.
