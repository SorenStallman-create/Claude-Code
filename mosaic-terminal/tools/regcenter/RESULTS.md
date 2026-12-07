# Regime-center test: RESULTS (run 2026-12-06 00:44 UTC)

**Verdict: NO IMPROVEMENT** (predict-v4 stays unchanged)

Pre-registration: tools/regcenter/PREREG.md, sha256 `0c792473ee0d5de1f0f0598dc6532a64097bbe85fc27345eed532a8c0f9488cd` (verified before computing).
mt/predict.py sha256 at run time: `cae371551d40b44ea3bfa74c785062144de15ff5d6ffade19c3156b1dea941af`. Reference = predict.METHOD; candidate = reference + regime shift. Nothing in mt/ was changed.
Origins: month-ends 2010-01 to 2026-10 (202 months); develop = first 121 months, UNSEEN = last 81 months (from 2020-02). Symbols kept: 30 of 30; dropped: none.

## ADOPT rule (all required)

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pooled skill > 0 and t >= 2.13 | -0.70% (t = -3.60) | False |
| 2 | develop pooled skill point > 0 | -0.01% | False |
| 3 | unseen cov90 cand no more than 1.0 pt farther from 90 | ref 87.74 -> cand 87.41 | True |
| 4 | placebo skill < half candidate skill | placebo 0.02% vs cand -0.70% | False |

## Pooled and by class (informational beyond the rule)

Skill = 1 - mean loss(cand)/mean loss(ref), %. t from paired month-block bootstrap (block 3, 2000 draws, seed 13). Coverage in %.

| group | period | months | skill % | 95% CI | t | placebo % | cov90 ref -> cand | cov50 ref -> cand | >p95 ref -> cand | <p05 ref -> cand |
|---|---|---|---|---|---|---|---|---|---|---|
| ALL | develop | 121 | -0.01 | [-0.47, 0.51] | -0.03 | -0.06 | 86.64 -> 86.77 | 47.23 -> 47.24 | 7.03 -> 6.48 | 6.33 -> 6.75 |
| ALL | unseen | 81 | -0.70 | [-1.07, -0.35] | -3.60 | 0.02 | 87.74 -> 87.41 | 47.53 -> 47.28 | 7.20 -> 7.37 | 5.06 -> 5.23 |
| financials | develop | 121 | -0.45 | [-1.26, 0.47] | -1.00 | -0.11 | 87.93 -> 88.10 | 47.44 -> 45.62 | 5.79 -> 5.29 | 6.28 -> 6.61 |
| financials | unseen | 81 | -0.60 | [-1.23, -0.01] | -1.78 | -0.02 | 87.16 -> 86.67 | 46.67 -> 46.42 | 8.64 -> 8.64 | 4.20 -> 4.69 |
| energy | develop | 121 | -0.52 | [-1.49, 0.50] | -1.04 | 0.00 | 84.71 -> 85.12 | 45.87 -> 44.83 | 7.02 -> 6.20 | 8.26 -> 8.68 |
| energy | unseen | 81 | -0.94 | [-1.59, -0.38] | -3.14 | 0.09 | 87.35 -> 86.73 | 50.62 -> 49.69 | 7.41 -> 8.02 | 5.25 -> 5.25 |
| other | develop | 121 | 0.29 | [-0.24, 0.86] | 1.05 | -0.07 | 86.69 -> 86.76 | 47.45 -> 48.09 | 7.34 -> 6.82 | 5.97 -> 6.42 |
| other | unseen | 81 | -0.64 | [-1.04, -0.26] | -3.28 | 0.00 | 87.95 -> 87.71 | 47.15 -> 47.03 | 6.82 -> 6.94 | 5.23 -> 5.35 |

## Per symbol (information only)

| symbol | origins | unseen skill % | unseen 95% CI | unseen cov90 ref -> cand | unseen cov50 ref -> cand |
|---|---|---|---|---|---|
| ABT | 202 | -1.24 | [-2.81, 0.27] | 87.65 -> 87.65 | 44.44 -> 43.21 |
| AXP | 202 | -0.75 | [-2.25, 0.71] | 87.65 -> 87.65 | 46.91 -> 44.44 |
| BMY | 202 | -1.38 | [-3.12, 0.21] | 90.12 -> 88.89 | 48.15 -> 48.15 |
| C | 202 | 0.12 | [-0.33, 0.56] | 88.89 -> 88.89 | 50.62 -> 50.62 |
| CL | 202 | -0.48 | [-1.72, 0.79] | 88.89 -> 88.89 | 50.62 -> 48.15 |
| COP | 202 | -1.08 | [-2.17, -0.07] | 83.95 -> 82.72 | 45.68 -> 46.91 |
| DE | 202 | -0.24 | [-0.63, 0.15] | 88.89 -> 88.89 | 49.38 -> 49.38 |
| DHR | 202 | -1.16 | [-2.29, -0.19] | 91.36 -> 90.12 | 58.02 -> 56.79 |
| EOG | 202 | -0.12 | [-0.70, 0.42] | 88.89 -> 88.89 | 56.79 -> 55.56 |
| FDX | 202 | 0.35 | [-1.19, 1.83] | 88.89 -> 88.89 | 39.51 -> 40.74 |
| GE | 202 | -1.85 | [-4.90, 1.15] | 83.95 -> 82.72 | 51.85 -> 54.32 |
| GS | 202 | -1.70 | [-3.15, -0.31] | 85.19 -> 85.19 | 40.74 -> 40.74 |
| HAL | 202 | -1.54 | [-2.83, -0.51] | 91.36 -> 91.36 | 45.68 -> 43.21 |
| LIN | 202 | -0.25 | [-0.97, 0.45] | 79.01 -> 80.25 | 44.44 -> 44.44 |
| LMT | 202 | -1.51 | [-3.51, 0.21] | 88.89 -> 90.12 | 51.85 -> 48.15 |
| LOW | 202 | 1.46 | [0.08, 2.93] | 91.36 -> 92.59 | 49.38 -> 53.09 |
| MDT | 202 | -0.70 | [-2.27, 0.70] | 88.89 -> 88.89 | 34.57 -> 35.80 |
| MMM | 202 | -0.85 | [-1.89, 0.09] | 83.95 -> 83.95 | 50.62 -> 51.85 |
| MO | 202 | -1.35 | [-3.33, 0.44] | 85.19 -> 86.42 | 49.38 -> 45.68 |
| MS | 202 | -1.04 | [-2.29, 0.19] | 87.65 -> 85.19 | 41.98 -> 41.98 |
| NKE | 202 | -0.10 | [-1.33, 1.12] | 91.36 -> 90.12 | 50.62 -> 49.38 |
| PM | 164 | -0.17 | [-1.53, 1.35] | 86.42 -> 86.42 | 43.21 -> 46.91 |
| RTX | 202 | -0.14 | [-1.29, 0.94] | 87.65 -> 87.65 | 48.15 -> 48.15 |
| SLB | 202 | -0.84 | [-1.60, -0.14] | 85.19 -> 83.95 | 54.32 -> 53.09 |
| SO | 202 | -1.28 | [-2.67, 0.11] | 87.65 -> 87.65 | 43.21 -> 44.44 |
| T | 202 | -2.45 | [-4.64, -0.20] | 88.89 -> 86.42 | 46.91 -> 48.15 |
| TGT | 202 | 0.08 | [-1.13, 1.26] | 88.89 -> 88.89 | 43.21 -> 41.98 |
| UPS | 202 | 0.82 | [-0.80, 2.36] | 90.12 -> 87.65 | 44.44 -> 46.91 |
| VZ | 202 | -2.37 | [-3.85, -0.88] | 88.89 -> 88.89 | 48.15 -> 41.98 |
| WFC | 202 | 0.28 | [-0.92, 1.40] | 86.42 -> 86.42 | 53.09 -> 54.32 |

## Leak checks

(1) every Ys window used at every origin has s <= t-h: asserted for all 6022 candidate forecasts (run aborts otherwise).
(2) truncated-series (bars <= t) vs full-series candidate forecasts: identical at 20 origins (max abs diff 0.00e+00).
(3) placebo (regime labels permuted among windows, seed 5): unseen skill 0.02% [-0.07, 0.10]. Informational beyond check 4.

## Trials

Ledger rows: `forecast:regcenter_v1_registered` (registered before computing, new) and `forecast:regcenter_v1` (new). Adoption in mt/predict.py is a separate decision.
