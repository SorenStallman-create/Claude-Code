# Range-volatility test: RESULTS (run 2026-12-06 19:58 UTC)

**Verdicts: parkinson REJECT; garman_klass REJECT; yz_style REJECT** (predict-v4 stays unchanged)

Pre-registration: tools/rangevol/PREREG.md, sha256 `962e93da9ef54f0096b416f63a1c48f8ee8cdd4ac4a40afb3002c9441d7a0d1e` (verified by run.py). mt/predict.py sha256 at run time: `6c3e4078f37e1a20fe52d1175a96d1661d51a6ad895f1a1c77703b566f62f971`. Forecast distributions only; nothing in mt/ changed. Reference = predict-v4 on the same OHLC bars.
Origins: month-ends 2010-01 to 2026-10 (202 months); develop = first 121, UNSEEN = last 81 (from 2020-02). Symbols kept 32 of 33; dropped: MMC (data: MMC: no data (HTTP 404 not found from query1.finance.yahoo.com)). Bars dropped for missing OHL: 0.
Leak checks: truncation test 1344 origin checks x 4 methods, max abs quantile diff 0; identity (rebuild with r^2 = fhs_prepare) max err 0. Either would have aborted the run.
Decisive CI for pinball is the Bonferroni 98.33% interval (3 trials); 95% shown too. Mean proxy/r^2 level ratio (info): parkinson 0.75, garman_klass 0.74, yz_style 1.05.

## KEEP rule per candidate (unseen pooled unless stated)

| candidate | unseen pinball skill % [98.33% CI] | [95% CI] | develop skill % | cov90 ref -> cand | unseen QLIKE skill % [98.33% CI] | checks 1/2/3/4 | verdict |
|---|---|---|---|---|---|---|---|
| parkinson | 0.33 [-0.13, 0.92] | [-0.07, 0.78] | 0.18 | 89.20 -> 88.58 | -8.45 [-19.44, 10.45] | N/Y/Y/N | REJECT |
| garman_klass | 0.26 [-0.14, 0.74] | [-0.10, 0.66] | 0.14 | 89.20 -> 88.70 | -9.38 [-19.86, 8.68] | N/Y/Y/N | REJECT |
| yz_style | -0.11 [-0.39, 0.17] | [-0.34, 0.11] | -0.16 | 89.20 -> 89.20 | -6.56 [-10.47, 1.94] | N/N/Y/N | REJECT |

## Coverage and width (pooled, %)

| method | period | cov90 | cov50 | below p05 | below p95 | width90 | mean pinball sum | mean QLIKE |
|---|---|---|---|---|---|---|---|---|
| ref | develop | 88.30 | 45.09 | 4.75 | 93.05 | 18.69 | 0.07159 | 0.3043 |
| parkinson | develop | 88.43 | 44.94 | 4.62 | 93.05 | 18.63 | 0.07146 | 0.3030 |
| garman_klass | develop | 88.95 | 45.92 | 4.39 | 93.34 | 19.12 | 0.07148 | 0.3040 |
| yz_style | develop | 89.31 | 46.57 | 4.44 | 93.75 | 19.43 | 0.07170 | 0.3105 |
| ref | unseen | 89.20 | 46.57 | 4.51 | 93.71 | 24.33 | 0.08975 | 0.4475 |
| parkinson | unseen | 88.58 | 46.37 | 4.82 | 93.40 | 23.58 | 0.08945 | 0.4853 |
| garman_klass | unseen | 88.70 | 46.80 | 4.71 | 93.40 | 24.04 | 0.08952 | 0.4895 |
| yz_style | unseen | 89.20 | 47.84 | 4.51 | 93.71 | 24.66 | 0.08985 | 0.4769 |

## By class (information only): unseen pinball skill % [95% CI] / QLIKE skill %

| class | parkinson | garman_klass | yz_style |
|---|---|---|---|
| index_etfs | -0.45 [-1.27, 0.43] / -10.25 | -0.58 [-1.33, 0.23] / -9.96 | -0.30 [-0.73, 0.10] / 5.10 |
| stocks | 0.39 [-0.01, 0.83] / -8.24 | 0.33 [-0.04, 0.72] / -9.32 | -0.10 [-0.35, 0.16] / -7.86 |

Symbols with unseen pinball skill > 0 (of 32): parkinson 25, garman_klass 24, yz_style 17. Per-symbol detail in results.json.

No trial was written to the owner's ledger from this directory (PREREG). Adoption, if any KEEP, is the owner's decision.

## Notes (added after the run, no numbers changed)
- MMC returned HTTP 404 (ticker change at Yahoo); dropped per the PREREG rule, not replaced. 32 of 33 symbols kept (3 ETFs + 29 stocks).
- Raw Parkinson/Garman-Klass run at about 0.75 of r^2 level (they exclude the overnight gap); the empirical standardized windows absorb a constant level factor, but QLIKE is scored on the variance implied by each method's own window variance, and it still worsens, so the range proxies' time-variation is not better aligned with next-month realized close-to-close variance.
- A pinball gain of +0.3% (Parkinson/GK, 95% CI touches 0 only for stocks) is not distinguishable from zero after the 3-trial Bonferroni correction.
