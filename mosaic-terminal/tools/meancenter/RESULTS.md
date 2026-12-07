# Mean-centering test: RESULTS (run 2026-12-05 22:36 UTC)

**Verdict: KEEP**

Pre-registration: tools/meancenter/PREREG.md, sha256 `80194769d29229f4caf89af3d32e2f8bd4e7242479b6ced735462e324637d17c` (verified by run.py before computing).
mt/predict.py sha256 at run time: `23aa6f4eb6abf5e5693f0909144ecfa036590b71780a94f118a4b1660fcdaa4e`. Reference = predict-v3 `METHOD`; candidate = same with center = mean. Nothing in mt/ was changed.
Origins: month-ends 2010-01 to 2026-10 (202 months); develop = first 121 months, UNSEEN = last 81 months (from 2020-02). Symbols kept: 28 of 28; dropped: none.

## KEEP rule

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pooled pinball skill CI lower > 0 | 1.01% [0.27, 1.75] | True |
| 2 | develop pooled pinball skill > 0 | 0.97% [0.45, 1.49] | True |
| 3 | unseen cov90 within 90 +/- 3 or >= 2 pts closer | ref 87.30 -> cand 88.10 | True |
| 4 | unseen cov50 closer to 50 | ref 47.44 -> cand 47.75 | True |
| 5 | no class significantly negative (unseen) | none negative | True |

## Pooled, and by class

Pinball skill is 1 - mean loss(candidate)/mean loss(reference), %, paired month-block bootstrap (block 3, 2000 draws), 95% CI. Coverage in %.

| group | period | months | pinball skill % | 95% CI | cov90 ref | cov90 cand | cov50 ref | cov50 cand | p50 shift % |
|---|---|---|---|---|---|---|---|---|---|
| ALL | develop | 121 | 0.97 | [0.45, 1.49] | 87.28 | 87.73 | 45.11 | 46.47 | 0.28 |
| ALL | unseen | 81 | 1.01 | [0.27, 1.75] | 87.30 | 88.10 | 47.44 | 47.75 | 0.47 |
| index_etfs | develop | 121 | 4.23 | [2.07, 6.39] | 81.82 | 84.57 | 39.94 | 45.45 | 0.60 |
| index_etfs | unseen | 81 | 4.41 | [1.38, 7.38] | 84.36 | 88.89 | 43.21 | 46.50 | 0.95 |
| stocks | develop | 121 | 0.68 | [0.29, 1.08] | 87.96 | 88.12 | 45.74 | 46.59 | 0.24 |
| stocks | unseen | 81 | 0.72 | [0.16, 1.27] | 87.65 | 88.00 | 47.95 | 47.90 | 0.42 |

QQQ alone, all origins >= 2010-01-01 (info): cov90 81.68 -> 86.14; cov50 43.56 -> 47.52 (earlier full-history walk-forward reference: 83.1 / 43.4).

## PIT calibration (UNSEEN pooled): share of outcomes below each forecast quantile

| level | nominal | reference | candidate |
|---|---|---|---|
| p05 | 5 | 3.92 | 4.23 |
| p25 | 25 | 21.38 | 23.02 |
| p50 | 50 | 45.46 | 47.31 |
| p75 | 75 | 68.83 | 70.77 |
| p95 | 95 | 91.23 | 92.33 |
| mean abs deviation | | 3.84 | 2.47 |
| index_etfs: below p05 / p50 / p95 | 5 / 50 / 95 | 0.8 / 38.7 / 85.2 | 2.1 / 43.6 / 90.9 |
| stocks: below p05 / p50 / p95 | 5 / 50 / 95 | 4.3 / 46.3 / 92.0 | 4.5 / 47.8 / 92.5 |

Log-score skill of the density: not computed (predict produces an empirical sample and no density; none pre-specified).

## Per symbol (information only, not part of the rule)

| symbol | origins | develop skill % | unseen skill % | unseen 95% CI | unseen cov90 ref -> cand | unseen cov50 ref -> cand |
|---|---|---|---|---|---|---|
| AAPL | 202 | 0.56 | 0.89 | [0.09, 1.60] | 93.83 -> 96.30 | 44.44 -> 45.68 |
| AMZN | 202 | 0.45 | 0.58 | [-0.72, 1.98] | 88.89 -> 87.65 | 51.85 -> 54.32 |
| BA | 202 | 0.86 | 0.23 | [-0.65, 1.09] | 88.89 -> 90.12 | 58.02 -> 59.26 |
| BAC | 202 | 0.33 | 0.50 | [-0.52, 1.62] | 90.12 -> 90.12 | 49.38 -> 45.68 |
| CAT | 202 | 0.58 | 1.40 | [-0.04, 2.74] | 82.72 -> 85.19 | 49.38 -> 44.44 |
| CSCO | 202 | 0.43 | 1.16 | [-0.07, 2.38] | 88.89 -> 88.89 | 46.91 -> 48.15 |
| CVX | 202 | 0.43 | 1.10 | [0.14, 2.02] | 80.25 -> 80.25 | 45.68 -> 48.15 |
| DIS | 202 | 0.58 | -0.20 | [-0.90, 0.48] | 86.42 -> 86.42 | 41.98 -> 39.51 |
| GOOGL | 202 | 0.49 | 0.90 | [-0.28, 2.10] | 92.59 -> 91.36 | 40.74 -> 43.21 |
| HD | 202 | 2.27 | 1.04 | [-0.54, 2.79] | 81.48 -> 85.19 | 48.15 -> 46.91 |
| INTC | 202 | 0.72 | 0.11 | [-0.76, 0.95] | 86.42 -> 86.42 | 56.79 -> 56.79 |
| IWM | 202 | 4.02 | 3.75 | [0.38, 7.22] | 86.42 -> 87.65 | 44.44 -> 46.91 |
| JNJ | 202 | 0.01 | 0.15 | [-0.07, 0.36] | 83.95 -> 85.19 | 48.15 -> 46.91 |
| JPM | 202 | 1.17 | 1.47 | [-0.22, 3.02] | 90.12 -> 90.12 | 41.98 -> 44.44 |
| KO | 202 | 0.31 | 0.63 | [-0.00, 1.26] | 81.48 -> 81.48 | 53.09 -> 54.32 |
| META | 114 | -0.32 | 1.76 | [-0.75, 4.37] | 88.89 -> 88.89 | 39.51 -> 40.74 |
| MRK | 202 | 0.77 | 0.56 | [-0.37, 1.44] | 88.89 -> 88.89 | 49.38 -> 49.38 |
| MSFT | 202 | 0.83 | 1.11 | [0.04, 2.23] | 92.59 -> 92.59 | 40.74 -> 40.74 |
| NVDA | 202 | 0.12 | 0.98 | [0.07, 1.86] | 87.65 -> 87.65 | 44.44 -> 43.21 |
| PEP | 202 | 0.40 | 0.03 | [-0.63, 0.64] | 91.36 -> 91.36 | 50.62 -> 50.62 |
| PFE | 202 | 0.57 | -0.06 | [-0.73, 0.56] | 88.89 -> 88.89 | 46.91 -> 46.91 |
| PG | 202 | 0.68 | 0.53 | [-0.30, 1.37] | 90.12 -> 90.12 | 50.62 -> 48.15 |
| QQQ | 202 | 4.01 | 4.17 | [1.06, 7.13] | 85.19 -> 90.12 | 45.68 -> 48.15 |
| SPY | 202 | 4.79 | 5.61 | [2.34, 8.98] | 81.48 -> 88.89 | 39.51 -> 44.44 |
| TXN | 202 | 0.57 | 0.55 | [-0.15, 1.30] | 91.36 -> 91.36 | 48.15 -> 48.15 |
| UNH | 202 | 3.43 | 0.48 | [-1.51, 2.65] | 87.65 -> 86.42 | 49.38 -> 48.15 |
| WMT | 202 | 0.49 | 0.98 | [0.22, 1.69] | 85.19 -> 86.42 | 53.09 -> 53.09 |
| XOM | 202 | -0.08 | 0.71 | [0.09, 1.36] | 82.72 -> 82.72 | 49.38 -> 50.62 |

Symbols with unseen pinball skill > 0: 26 of 28; with CI lower bound > 0: 9.

## Trial

Recorded in the trials ledger as `forecast:meancenter_v1` (new entry). Any follow-up (for example un-shrinking the drift) is a new trial with a new pre-registration. Adoption in mt/predict.py is a separate decision by Soren.

## Reading (added by hand after the run; not part of the pre-registered rule)

- All five registered conditions pass, so the registered verdict is KEEP. This is permission to consider adoption, not a decision to adopt; mt/predict.py is untouched and the flag `--center mean` already exists.
- Size of the effect: pooled unseen pinball skill is +1.0% [0.27, 1.75]; the lower bound is small. The pooled figure is dominated by the three index ETFs (+4.4% [1.4, 7.4]); stocks alone are +0.7% [0.16, 1.27], with CI lower bound > 0 on 9 of 28 symbols and point skill > 0 on 26 of 28 (DIS and PFE slightly negative, not significantly).
- The index-ETF result is the part that overlaps with the earlier post-hoc look (same symbols, same history), so it is the least independent. The stock result is the genuinely new evidence and it is positive but modest.
- Coverage: bands are still narrow after centering. Unseen 90% band 87.3 -> 88.1 pooled (ETFs 84.4 -> 88.9, stocks 87.7 -> 88.0); 50% band 47.4 -> 47.8 (condition 4 passes by only 0.3 points, which is within noise). The pooled reference was already inside 90 +/- 3 on the unseen period, so condition 3 would have passed without centering; the ETFs are where it moved. QQQ over all origins since 2010: 81.7/43.6 -> 86.1/47.5.
- PIT: mean absolute deviation of the share-below-quantile from nominal falls 3.84 -> 2.47 (unseen). Outcomes still fall below the median forecast less often than 50% (45.5 -> 47.3 pooled; ETFs 38.7 -> 43.6), so the forecast distribution still sits too low and too narrow; the remaining gap is the 0.25 drift shrink and vol scale, which this test did not touch (and which the registered scale-calibration candidate failed by a hair earlier).
- Not computed: log score (no density). Stocks' develop skill for META is -0.32% (n small, 114 origins); no other develop sign flips of note.
- Limitations: the unseen window (2020-02 to 2026-10) is shared by all symbols, so symbol results are strongly correlated; the month-block bootstrap accounts for that only through pooling by month. Volatility, drift shrink and tails were deliberately left as in predict-v3.
