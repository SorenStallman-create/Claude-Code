# Ensemble / conformal test: RESULTS (run 2026-12-06 19:57 UTC)

**Verdicts: ENS REJECT; GUARD REJECT; CONF REJECT** (predict-v4 stays unless a candidate is KEEP and the owner adopts it)

Pre-registration: tools/ensemble/PREREG.md, sha256 `40fe32b622aeed6bc3ec4f9cbe4237de607d9207b33cf063b28bb343e44f531a` (verified by run.py before computing). mt/predict.py sha256 at run time: `6c3e4078f37e1a20fe52d1175a96d1661d51a6ad895f1a1c77703b566f62f971`.
Reference = predict-v4 `METHOD`. ENS = equal-weight mean of EWMA(0.94), EWMA(0.985), 63d and 252d realized variance. GUARD = ENS, but max(ENS, EWMA0.94) when 5d-EWMA var > 2 x 252d realized var. CONF = last-120-month-end split-conformal p05/p25/p75/p95 offsets (REF's centering, p50 and vol). Forecast distributions only: no positions, returns or costs. Nothing in mt/ changed.
Origins: month-ends 2010-01 to 2026-10 (202 months); develop = first 121, UNSEEN = last 81 (from 2020-02). Symbols kept: 32 of 33; dropped: BK (data: BK: Yahoo returned no usable chart data).
Leak check (truncation, every 5th origin plus last, REF and all candidates): 1344 origin checks, max abs quantile difference 0.
CIs are 98.33% (Bonferroni, 3 trials), paired month-block bootstrap (block 3, 2000 draws, seed 13).

## ENS: REJECT

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pinball skill CI lower > 0 | -0.33% [-1.17, 0.23] | False |
| 2 | develop pinball skill > 0 | -0.01% [-0.19, 0.15] | False |
| 3 | unseen QLIKE skill > 0 | -8.25% [-15.13, 7.69] (develop -1.45%) | False |
| 4 | unseen cov90 in 87-93 or closer to 90 | ref 88.19 -> cand 88.04 | True |
| 5 | unseen cov50 closer to 50 | ref 47.49 -> cand 47.49 | False |

| group | period | pinball skill % [CI] | QLIKE skill % | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | PIT below p05/p95 ref -> cand |
|---|---|---|---|---|---|---|---|
| ALL | develop | -0.01 [-0.19, 0.15] | -1.45 | 88.66 -> 88.56 | 46.02 -> 45.97 | 19.42 -> 19.40 | 4.3/92.9 -> 4.4/93.0 |
| ALL | unseen | -0.33 [-1.17, 0.23] | -8.25 | 88.19 -> 88.04 | 47.49 -> 47.49 | 24.60 -> 24.68 | 4.4/92.6 -> 4.4/92.4 |
| index_etfs | develop | 0.04 [-0.51, 0.62] | -4.49 | 84.57 -> 84.85 | 45.45 -> 45.73 | 13.88 -> 13.88 | 5.2/89.8 -> 5.2/90.1 |
| index_etfs | unseen | -0.69 [-1.94, 0.28] | -12.58 | 88.89 -> 89.30 | 46.50 -> 45.68 | 18.85 -> 18.96 | 2.1/90.9 -> 1.2/90.5 |
| stocks | develop | -0.01 [-0.19, 0.14] | -1.02 | 89.09 -> 88.94 | 46.08 -> 46.00 | 20.00 -> 19.97 | 4.2/93.3 -> 4.4/93.3 |
| stocks | unseen | -0.30 [-1.13, 0.26] | -7.82 | 88.12 -> 87.91 | 47.59 -> 47.68 | 25.19 -> 25.27 | 4.7/92.8 -> 4.7/92.6 |

Symbols with unseen pinball skill > 0: 3 of 32 (info only).

## GUARD: REJECT

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pinball skill CI lower > 0 | -0.59% [-1.60, 0.13] | False |
| 2 | develop pinball skill > 0 | -0.21% [-0.43, 0.00] | False |
| 3 | unseen QLIKE skill > 0 | 12.61% [-7.30, 21.57] (develop -3.49%) | True |
| 4 | unseen cov90 in 87-93 or closer to 90 | ref 88.19 -> cand 87.85 | True |
| 5 | unseen cov50 closer to 50 | ref 47.49 -> cand 47.53 | True |

| group | period | pinball skill % [CI] | QLIKE skill % | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | PIT below p05/p95 ref -> cand |
|---|---|---|---|---|---|---|---|
| ALL | develop | -0.21 [-0.43, 0.00] | -3.49 | 88.66 -> 88.43 | 46.02 -> 46.07 | 19.42 -> 19.57 | 4.3/92.9 -> 4.5/92.9 |
| ALL | unseen | -0.59 [-1.60, 0.13] | 12.61 | 88.19 -> 87.85 | 47.49 -> 47.53 | 24.60 -> 25.09 | 4.4/92.6 -> 4.4/92.3 |
| index_etfs | develop | -0.05 [-0.72, 0.68] | -3.89 | 84.57 -> 85.12 | 45.45 -> 45.18 | 13.88 -> 14.10 | 5.2/89.8 -> 5.2/90.4 |
| index_etfs | unseen | -0.39 [-1.62, 0.58] | 14.99 | 88.89 -> 88.89 | 46.50 -> 46.50 | 18.85 -> 19.20 | 2.1/90.9 -> 1.6/90.5 |
| stocks | develop | -0.23 [-0.43, -0.02] | -3.43 | 89.09 -> 88.77 | 46.08 -> 46.17 | 20.00 -> 20.13 | 4.2/93.3 -> 4.4/93.2 |
| stocks | unseen | -0.61 [-1.63, 0.11] | 12.37 | 88.12 -> 87.74 | 47.59 -> 47.64 | 25.19 -> 25.70 | 4.7/92.8 -> 4.7/92.5 |

Symbols with unseen pinball skill > 0: 2 of 32 (info only).

## CONF: REJECT

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pinball skill CI lower > 0 | -0.32% [-0.86, 0.17] | False |
| 2 | develop pinball skill > 0 | -0.66% [-1.07, -0.21] | False |
| 4 | unseen cov90 in 87-93 or closer to 90 | ref 88.19 -> cand 89.43 | True |
| 5 | unseen cov50 closer to 50 | ref 47.49 -> cand 49.65 | True |

| group | period | pinball skill % [CI] | QLIKE skill % | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | PIT below p05/p95 ref -> cand |
|---|---|---|---|---|---|---|---|
| ALL | develop | -0.66 [-1.07, -0.21] | 0.00 | 88.66 -> 87.22 | 46.02 -> 45.79 | 19.42 -> 19.38 | 4.3/92.9 -> 4.5/91.7 |
| ALL | unseen | -0.32 [-0.86, 0.17] | 0.00 | 88.19 -> 89.43 | 47.49 -> 49.65 | 24.60 -> 25.80 | 4.4/92.6 -> 3.9/93.3 |
| index_etfs | develop | -0.22 [-1.07, 0.60] | 0.00 | 84.57 -> 84.30 | 45.45 -> 47.93 | 13.88 -> 14.16 | 5.2/89.8 -> 5.2/89.5 |
| index_etfs | unseen | -0.18 [-1.88, 1.28] | 0.00 | 88.89 -> 90.53 | 46.50 -> 50.21 | 18.85 -> 20.40 | 2.1/90.9 -> 2.1/92.6 |
| stocks | develop | -0.69 [-1.10, -0.22] | 0.00 | 89.09 -> 87.52 | 46.08 -> 45.57 | 20.00 -> 19.92 | 4.2/93.3 -> 4.4/91.9 |
| stocks | unseen | -0.34 [-0.85, 0.15] | 0.00 | 88.12 -> 89.31 | 47.59 -> 49.60 | 25.19 -> 26.36 | 4.7/92.8 -> 4.0/93.4 |

Symbols with unseen pinball skill > 0: 12 of 32 (info only).

## Trials

Ledger entries: {'forecast:ensemble_v1': 'new entry', 'forecast:ensemble_guard_v1': 'new entry', 'forecast:conformal_v1': 'new entry'}. Adoption in mt/predict.py is a separate decision; this run changes nothing.

## Notes (written after the run; not part of the pre-registered rule)
- Pre-registration deviation, disclosed: the first symbol draft collided with tickers added meanwhile to tools/rangevol and tools/spillover; the list was replaced (and re-hashed) before any real-data forecast was computed. BK returned no Yahoo data and was dropped, as the rule says (32 of 33 kept).
- All three candidates REJECT; no candidate failed only narrowly on pinball: unseen pooled pinball skill was ENS -0.33%, GUARD -0.59%, CONF -0.32% (CIs all include 0, none above).
- GUARD's unseen QLIKE gain (+12.6%) is not significant (CI [-7.3, 21.6]) and was negative on develop (-3.5%).
- CONF moves unseen coverage closer to nominal (cov90 88.2 -> 89.4, cov50 47.5 -> 49.7) but costs pinball (develop -0.66%, CI excludes 0 on the wrong side); develop coverage got worse (88.7 -> 87.2). Rolling 120 month-end windows are noisier than the expanding history.
- REF's quantiles are already per-ticker, so "per-ticker vs pooled" was not the contrast tested (see PREREG).
- mt/predict.py was not modified (sha256 above). Three trials were appended to the trials ledger.
