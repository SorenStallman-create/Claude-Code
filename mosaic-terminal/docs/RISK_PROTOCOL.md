# RISK forecasting: pre-registered protocol (written 2026-12-06, BEFORE any risk number was computed)

Scope: volatility is predictable, direction is not. This study tests three RISK components of `mt/risk.py` on daily data. Nothing here claims or tests a
direction edge; forward returns by regime are shown only as dispersion/context. Anything that fails is labelled NO-EDGE in the output, not hidden.

Before this file was written, the only thing run was `predict.load_series(sym)` for the nine symbols to check the data connection (it printed first/last date and
bar count). No forecast, probability, regime, drawdown or return statistic was computed or looked at. Already rejected elsewhere and NOT rerun here: HAR, VIX/VXN
blend, scale calibration, GPD tails, center-shift (see mt/predict.py). Vol input is the live `predict-v4` vol forecast: sig[t] = sqrt(0.5 EWMA(0.94) + 0.5 1y
realized variance), from `predict.fhs_prepare(d, h, "blend")`, known at the close of bar t.

## Data and universe
- Universe (9, fixed, none dropped for results): SPY QQQ IWM XLK AAPL MSFT JPM XOM NVDA. Yahoo daily via `predict.load_series`. Returns/drawdowns use the
  DIVIDEND-ADJUSTED close (total return), so no dividend drag term is used anywhere in this study.
- Burn-in: per symbol, the first 8 calendar years of its history produce no origins (the model still uses that data as training history).
- Holdout: origins dated 2023-12-01 or later (the last 3 years before the 2026-12-06 run). Dev: origins whose whole outcome window ends before 2023-12-01
  (purged: origins in the h bars before the boundary are dropped from both sets). Dev phase is run on series TRUNCATED at 2023-12-01 so the code cannot see the
  holdout; the holdout is evaluated exactly once, in the final run, for the single variant selected on dev (below). No parameter is changed after the final run.
- Origins: every 5th bar from the first post-burn-in bar (weekly grid; windows overlap, which the block bootstrap handles). Everything at origin t uses bars <= t.
  Training windows for the filtered historical simulation are those whose h-day outcome is realized by t (s <= t-h).

## Component 1: P(max drawdown from today >= K within h days)
Event (cells): MDD_h(t) = max over k=1..h of (1 - A[t+k] / max(A[t..t+k])) on the adjusted close A (peak includes today's level, i.e. drawdown from today or from a
higher peak reached inside the window). Cells: h in {21, 63} x K in {5%, 10%, 20%} = 6 cells.
Variants (each counts as one trial; 3 of the maximum 6 used):
- V1 (primary): filtered historical simulation. Standardized h-day paths (r path / sig at its origin) from every realized past origin, centered on the mean terminal
  standardized sum (same centering as predict-v4), rescaled by today's sig[t], drift = 0.25 x expanding mean daily log return (predict's shrink), no trend/momentum
  conditioning. P = share of simulated paths with MDD >= K.
- V2: empirical conditional. Among realized past origins s <= t-h, take the M nearest to today's forecast vol (|log sig[s] - log sig[t]|), M = max(250, 15% of the
  available origins); P = their realized frequency of MDD_h >= K.
- V3: equal-weight average of the V1 and V2 probabilities.
Baseline for every metric: unconditional frequency of the event over all windows realized by t (expanding, same symbol, same cell).
Probabilities (model and baseline) are clipped to [0.002, 0.998] before scoring.
Metrics: Brier score and log-loss per cell; skill = 1 - loss_model / loss_baseline. PRIMARY skill = Brier summed over all 6 cells (model vs baseline), per symbol,
then the equal-weight mean over the 9 symbols. Calibration table (predicted bin vs realized frequency, n) for the selected variant, pooled over symbols and cells,
dev and holdout. Per-cell skills are reported and tagged, but are not part of the pass bar.
Uncertainty: stationary block bootstrap over calendar months (mean block 6 months, 2000 draws, seed 17), same resampled months for model and baseline, per-symbol
skill computed on the resampled months, pooled = mean over symbols (NaN symbols skipped).
Selection (dev only): V1 unless V2 or V3 beats V1's dev pooled Brier skill by >= 0.01 (1 skill point); then the best of the three. Only the selected variant is
run on the holdout.
PASS bar for component 1 (ALL required, selected variant):
 P1 holdout pooled Brier skill > 0 with 95% bootstrap CI lower bound > 0;
 P2 dev pooled Brier skill > 0 with the CI lower bound > 0 at the Bonferroni level for 3 variants (alpha 0.05/3);
 P3 dev: skill > 0 for >= 2/3 of the symbols (>= 6 of 9);
 P4 holdout: skill > 0 for >= 2/3 of the symbols;
 P5 pooled log-loss skill > 0 in both dev and holdout (point estimate).
Otherwise FAIL = NO-EDGE (the probabilities are still printed, tagged NO-EDGE). Per-cell tag (descriptive, used only to label each cell in the output): SKILL if the
pooled cell Brier skill has CI lower > 0 in BOTH dev and holdout at alpha 0.05/6; else NO-EDGE.
Dev walk-forward folds (calendar years, expanding training window by construction) are tabulated: share of years with pooled skill > 0, as information.

## Component 2: vol regime labels
Regime from the percentile of today's annualized forecast vol (sig[t] x sqrt(252)) within the trailing 1260 bars of sig (including today; needs >= 500 bars):
low < 25th, normal 25-75th, high 75-95th, crisis >= 95th. Thresholds fixed here; not tuned.
For every origin (same weekly grid, outcome realized) record the forward 21-day: realized vol (annualized std of daily log returns), MDD_21, P(MDD_21 >= 10%),
5th-percentile and std of the 21-day return, and mean 21-day return (context only, no direction claim).
PASS bar (ALL required): in dev AND in holdout, (a) the pooled (all symbols) mean forward realized vol is strictly increasing low < normal < high < crisis, (b) the
pooled mean forward MDD_21 is strictly increasing across the same four, (c) every regime has >= 20 pooled origins, (d) for forward realized vol, >= 2/3 of symbols
have a non-decreasing order across the regimes where that symbol has >= 5 origins. Otherwise NO-EDGE. (This tests that the label sorts RISK; it is expected to pass
because volatility clusters, and it says nothing about direction.)

## Component 3: sizing hint (vol target)
Scale w[t] = min(1.5, target_vol / (sig[t] x sqrt(252))), target_vol = 15% annualized (fixed, not tuned), w >= 0 (no shorting), cap 1.5x gross (project rule).
A hint only; never an order. Backtest: w[t] computed at the close of t, applied to the return t -> t+1 (1-day lag); cash earns 0 (project default); cost 5 bps x |w[t]-w[t-1]|
charged on the day the new weight is held; daily rebalance, no smoothing. Comparators: buy-hold (w = 1, no cost) and the exposure-matched constant weight
(= mean w of the same period, ex post, no cost). Periods: dev = first post-burn-in bar to the bar before 2023-12-01; holdout = 2023-12-01 to the last bar (single final run).
Metrics: annualized Sharpe (rf = 0), max drawdown, CAGR, ann vol. Sharpe-difference CI: paired stationary bootstrap over calendar months (mean block 3 months, 2000
draws, seed 19) using monthly bucket moments, pooled = equal-weight mean over symbols of (Sharpe VT - Sharpe buy-hold).
Sub-claims (each PASS/NO-EDGE):
 S-a Sharpe: in dev AND holdout, pooled Sharpe difference vs buy-hold > 0 with 95% CI lower bound > 0, and >= 2/3 of symbols with a positive difference.
 S-b Drawdown: in dev AND holdout, vol-target max drawdown is shallower than the EXPOSURE-MATCHED constant weight for >= 2/3 of symbols (point, no CI; also shown vs buy-hold).
Component = PASS only if both S-a and S-b pass; otherwise NO-EDGE with the sub-claims shown separately.

## Trials and multiplicity
Trials counted: V1, V2, V3 (probabilities), regime (1), sizing (1) = 5 of the allowed 6; none are added after seeing results. If anything has to be changed after the
final run it is a new trial with a new protocol. Bonferroni: P2 uses alpha 0.05/3; per-cell tags use alpha 0.05/6. Known limits stated in advance: weekly origins
of overlapping windows and rare events (a 20% drawdown in 21 days has a few independent episodes per symbol), so the 20% cells are low-power; large caps are a
survivorship-biased universe; the 3-year holdout is short.

## Output rule
`mt.risk.risk_report(sym)` returns a dict with a `record` string built from the tested numbers (e.g. `Brier skill +0.07 holdout, 5/9 syms`) and a tag per
component (PASS or NO-EDGE). Direction is always reported as UNPROVEN.
