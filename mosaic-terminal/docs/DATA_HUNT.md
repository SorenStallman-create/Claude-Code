# Data hunt for the 21-day vol/tail forecast (2026-12-05)

Pre-registration: `tools/data_hunt/PREREG.md` (written before any run; one amendment, made after only an availability probe: FINRA's CDN has
no files before 2019, so the primary origin set is month-ends >= 2022-01). Code: `tools/data_hunt/run.py`. 25 large caps, h = 21, v1 reference,
per-symbol expanding OLS on the v1 realized/forecast variance ratio, same filtered-historical-simulation machinery. Unseen = last 40% of
origin months (23 months, primary), pooled across symbols, paired block bootstrap (block 3, 2000 draws). Keep rule needs the 98.33% (Bonferroni
0.05/3) CI lower bound > 0 AND develop skill > 0 AND unseen coverage_90 within 90 +/- 3 AND pinball skill >= 0. Three trials logged in trials.jsonl.

| Candidate | develop QLIKE skill | unseen QLIKE skill [95% CI] | [98.33% CI] | pinball | cov90 v1 -> cand | cov50 v1 -> cand | Verdict |
|---|---|---|---|---|---|---|---|
| (a) earnings flag (8-K 2.02, no-leak expected date) | +6.4% | +16.1% [+4.2, +22.9] | [+1.1, +23.8] | +0.5% | 85.2 -> 85.2 | 43.3 -> 44.9 | REJECT (coverage gate) |
| (b) FINRA short-volume ratio | -21.6% | -10.8% [-27.8, -1.5] | [-29.9, +0.5] | -0.5% | 85.2 -> 88.5 | 43.3 -> 47.8 | REJECT (worse) |
| (c) SPY RV + VIX level for stocks | +13.2% | +14.8% [-0.2, +24.1] | [-2.1, +25.5] | 0.0% | 85.2 -> 84.7 | 43.3 -> 43.5 | REJECT (CI spans 0) |

Supplementary, origins >= 2017 (118 months, 47 unseen; does not decide): (a) +9.7% [0.0, +16.4], Bonferroni CI [-3.0, +18.1]; (b) -16.4%
(significantly worse); (c) +11.3% [+3.1, +18.5], Bonferroni [+2.1, +20.1], cov90 86.4 -> 86.0 (fails the coverage gate by the same margin as v1).
Diagnostic only (not a candidate, not tradable): an oracle earnings date (actual filing date) gives +15.4% primary / +12.2% supplementary, so the
no-leak date prediction captures most of the oracle gain.

## Findings
- None of the three passes the pre-registered rule. v1 stays.
- (a) is the most credible lead: positive on develop and unseen, Bonferroni CI above 0 on the primary sample, the effect is economically sensible
  (earnings variance), and pinball is slightly positive. It fails only because the 90% band stays at 85% (v1 under-coverage is a drift/centering
  problem, not a variance-level one; see the mean-centering note in predict.py). Worth a fresh pre-registered round combined with mean-centering,
  on a bigger sample (primary unseen is only 23 months).
- (c) helps single stocks about as much as it did index ETFs, but the CI is not clear of 0 on the primary sample (clear on the 2017+ sample,
  which did not decide). It fails coverage too.
- (b) short-volume ratio hurts: noisy, off-exchange/market-maker driven. Drop it.
- Limits: unseen window is short; 25 names is correlated cross-section (bootstrap resamples months, which handles that); pinball gains are
  ~0 for all, meaning the band shape barely improves even where QLIKE does. Equibles data (options IV per stock) was not available and is the
  untested higher-value source.
