# Band-calibration test: RESULTS (run 2026-12-05 23:04 UTC)

**Verdict: REJECT** (predict-v4 stays unchanged)

Pre-registration: tools/bandcal/PREREG.md, sha256 `55418d6a772726a748a51a24d1c45f2dcdecb7339a748d0450a11052126101c0` (verified by run.py before computing).
mt/predict.py sha256 at run time: `e55c5fc881f1da2caa166e6ead941c491b2c7660d2f52edc0de923f930356400`. Reference = predict-v4 `METHOD` (center mean, cal False); candidate = the same with cal True (nested scale calibration). Forecast distributions only: no positions, returns or costs. Nothing in mt/ was changed.
Origins: month-ends 2010-01 to 2026-10 (202 months); develop = first 121 months, UNSEEN = last 81 months (from 2020-02). Symbols kept: 33 of 33; dropped: none.
Leak check (truncation test, every 5th origin plus the last, both methods): 1374 origin checks, max abs quantile difference 0; run would have aborted otherwise.

## KEEP rule

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pooled pinball skill CI lower > 0 | -0.06% [-0.17, 0.06] | False |
| 2 | develop pooled pinball skill > 0 | -0.27% [-0.40, -0.13] | False |
| 3 | unseen cov90 within 90 +/- 3 or >= 2 pts closer | ref 88.14 -> cand 88.66 | True |
| 4 | unseen cov50 strictly closer to 50 | ref 46.32 -> cand 47.33 | True |
| 5 | no class significantly negative (unseen) | none negative | True |

## Pooled, and by class

Pinball skill is 1 - mean loss(candidate)/mean loss(reference), %, paired month-block bootstrap (block 3, 2000 draws), 95% CI. Coverage in %. Width = mean band width in % (p95-p05 and p75-p25 of the log-return forecast).

| group | period | months | pinball skill % | 95% CI | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | width50 ref -> cand | p50 shift % |
|---|---|---|---|---|---|---|---|---|---|
| ALL | develop | 121 | -0.27 | [-0.40, -0.13] | 88.27 -> 88.31 | 47.01 -> 47.01 | 23.00 -> 23.18 | 8.73 -> 8.79 | 0.00 |
| ALL | unseen | 81 | -0.06 | [-0.17, 0.06] | 88.14 -> 88.66 | 46.32 -> 47.33 | 29.32 -> 29.95 | 11.11 -> 11.35 | 0.02 |
| index_etfs | develop | 121 | 0.19 | [-0.16, 0.51] | 84.57 -> 86.50 | 45.45 -> 47.38 | 13.88 -> 14.39 | 5.72 -> 5.93 | 0.02 |
| index_etfs | unseen | 81 | -0.05 | [-0.84, 0.74] | 88.89 -> 91.36 | 46.50 -> 50.62 | 18.85 -> 20.62 | 7.47 -> 8.17 | 0.09 |
| stocks | develop | 121 | -0.30 | [-0.44, -0.16] | 88.64 -> 88.49 | 47.17 -> 46.97 | 23.93 -> 24.07 | 9.04 -> 9.08 | 0.00 |
| stocks | unseen | 81 | -0.06 | [-0.16, 0.04] | 88.07 -> 88.40 | 46.30 -> 47.00 | 30.37 -> 30.88 | 11.48 -> 11.66 | 0.01 |

QQQ alone, all origins >= 2010-01-01 (info): cov90 86.14 -> 90.10; cov50 47.52 -> 49.01 (predict-v3 earlier full-history walk-forward reference: 83.1 / 43.4; predict-v4: 86.0 / 47.4).

## PIT calibration (UNSEEN pooled): share of outcomes below each forecast quantile

| level | nominal | reference | candidate |
|---|---|---|---|
| p05 | 5 | 4.00 | 3.85 |
| p25 | 25 | 24.77 | 24.58 |
| p50 | 50 | 48.56 | 48.71 |
| p75 | 75 | 71.08 | 71.90 |
| p95 | 95 | 92.14 | 92.52 |
| mean abs deviation | | 1.89 | 1.69 |
| index_etfs: below p05 / p50 / p95 | 5 / 50 / 95 | 2.1 / 43.6 / 90.9 | 0.8 / 44.9 / 92.2 |
| stocks: below p05 / p50 / p95 | 5 / 50 / 95 | 4.2 / 49.1 / 92.3 | 4.2 / 49.1 / 92.6 |

Log-score skill of the density: not computed (predict produces an empirical sample and no density; none pre-specified).

## Per symbol (information only, not part of the rule)

| symbol | origins | develop skill % | unseen skill % | unseen 95% CI | unseen cov90 ref -> cand | unseen cov50 ref -> cand |
|---|---|---|---|---|---|---|
| ABT | 202 | -0.17 | 0.14 | [-0.36, 0.59] | 87.65 -> 87.65 | 44.44 -> 44.44 |
| ADBE | 202 | -0.13 | -0.11 | [-0.44, 0.28] | 88.89 -> 86.42 | 40.74 -> 38.27 |
| ADI | 202 | -0.06 | -0.00 | [-0.07, 0.08] | 86.42 -> 86.42 | 59.26 -> 59.26 |
| AMAT | 202 | -0.66 | -0.02 | [-0.45, 0.49] | 87.65 -> 86.42 | 51.85 -> 51.85 |
| AMD | 202 | -0.80 | -0.30 | [-0.78, 0.03] | 92.59 -> 92.59 | 51.85 -> 54.32 |
| AMGN | 202 | -0.03 | 0.00 | [-0.27, 0.26] | 88.89 -> 90.12 | 41.98 -> 41.98 |
| CMCSA | 202 | -0.43 | -0.20 | [-0.65, 0.31] | 87.65 -> 86.42 | 46.91 -> 45.68 |
| COST | 202 | -1.25 | -0.39 | [-0.84, 0.10] | 81.48 -> 80.25 | 35.80 -> 34.57 |
| DE | 202 | 0.31 | -0.08 | [-1.04, 0.72] | 88.89 -> 90.12 | 49.38 -> 51.85 |
| GILD | 202 | -0.01 | 0.02 | [-0.22, 0.21] | 87.65 -> 88.89 | 44.44 -> 44.44 |
| HON | 202 | -0.10 | -0.06 | [-0.30, 0.15] | 90.12 -> 91.36 | 40.74 -> 41.98 |
| IBM | 202 | -0.05 | -0.06 | [-0.16, 0.03] | 86.42 -> 86.42 | 50.62 -> 49.38 |
| INTU | 202 | -0.17 | -0.16 | [-0.53, 0.31] | 88.89 -> 87.65 | 43.21 -> 40.74 |
| ISRG | 202 | -1.44 | 0.05 | [-0.43, 0.48] | 90.12 -> 91.36 | 35.80 -> 38.27 |
| IWM | 202 | 0.09 | -0.08 | [-1.24, 0.95] | 87.65 -> 90.12 | 46.91 -> 53.09 |
| LLY | 202 | 0.13 | -0.04 | [-0.31, 0.26] | 88.89 -> 88.89 | 46.91 -> 46.91 |
| LMT | 202 | 0.03 | -0.10 | [-0.39, 0.11] | 88.89 -> 91.36 | 51.85 -> 51.85 |
| LRCX | 202 | -0.12 | -0.05 | [-0.19, 0.13] | 83.95 -> 83.95 | 50.62 -> 49.38 |
| MA | 186 | -1.08 | -0.30 | [-0.60, 0.00] | 91.36 -> 87.65 | 40.74 -> 39.51 |
| MCD | 202 | 0.12 | -0.02 | [-0.42, 0.46] | 86.42 -> 86.42 | 44.44 -> 44.44 |
| MS | 202 | -0.06 | 0.02 | [-0.20, 0.24] | 87.65 -> 88.89 | 41.98 -> 44.44 |
| MU | 202 | -0.06 | 0.10 | [-0.24, 0.37] | 86.42 -> 86.42 | 45.68 -> 48.15 |
| NFLX | 202 | -0.60 | -0.07 | [-0.17, 0.04] | 92.59 -> 92.59 | 53.09 -> 53.09 |
| NKE | 202 | 0.19 | 0.05 | [-0.34, 0.51] | 91.36 -> 88.89 | 50.62 -> 48.15 |
| ORCL | 202 | -0.03 | 0.31 | [-0.53, 0.93] | 83.95 -> 87.65 | 46.91 -> 46.91 |
| QCOM | 202 | 0.07 | -0.49 | [-1.22, 0.08] | 90.12 -> 92.59 | 55.56 -> 55.56 |
| QQQ | 202 | 0.20 | -0.16 | [-1.06, 0.66] | 90.12 -> 92.59 | 48.15 -> 50.62 |
| SBUX | 202 | -1.18 | 0.24 | [-1.16, 1.37] | 82.72 -> 87.65 | 51.85 -> 54.32 |
| SPY | 202 | 0.31 | 0.14 | [-0.82, 1.05] | 88.89 -> 91.36 | 44.44 -> 48.15 |
| TGT | 202 | -0.68 | -0.09 | [-0.25, 0.08] | 88.89 -> 87.65 | 43.21 -> 43.21 |
| UPS | 202 | 0.47 | -0.38 | [-2.14, 1.00] | 90.12 -> 91.36 | 44.44 -> 51.85 |
| V | 164 | 0.28 | 0.46 | [-1.24, 1.89] | 88.89 -> 91.36 | 30.86 -> 41.98 |
| WFC | 202 | -0.13 | -0.03 | [-0.43, 0.38] | 86.42 -> 86.42 | 53.09 -> 53.09 |

Symbols with unseen pinball skill > 0: 11 of 33; with CI lower bound > 0: 0.

## Trial

Recorded in the trials ledger as `forecast:bandcal_v1` (new entry). Adoption in mt/predict.py is a separate decision by the project owner; this run changes nothing.

## Reading (added by hand after the run; not part of the pre-registered rule; no variant was run)

- Verdict REJECT rests on pinball alone. Check 1 fails (unseen CI [-0.17, 0.06] includes 0 and its lower bound is not above 0), and check 2 fails: develop skill is -0.27 with CI [-0.40, -0.13], i.e. the candidate is significantly worse in develop.
- Coverage moved the right way but only a little. Mean band width rose about 2% (width90 29.3 -> 29.9 points), so the scale error that cal can see is small. Unseen cov50 is still below 50 (47.3).
- Index ETFs: unseen cov90 88.9 -> 91.4 (now slightly over-covered) and cov50 46.5 -> 50.6. Stocks barely move (cov50 46.3 -> 47.0).
- Unseen PIT, candidate: all five quantiles sit 0.4 to 3.1 points below nominal (p75 71.9 vs 75). That pattern points to a location error (the forecast runs low), which a scale factor centred on the forecast mean cannot correct. This is a post-hoc reading and is not a finding under the rule. Any change to drift or location needs its own pre-registration.
- Implementation caveat (see PREREG): cal_factor estimates c from median-centred base forecasts while the candidate is mean-centred. That was tested as is.
