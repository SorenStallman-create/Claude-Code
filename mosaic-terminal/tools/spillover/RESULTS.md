# Spillover test: RESULTS (run 2026-12-06 19:58 UTC)

Verdicts: **S: REJECT**; **X: REJECT** (predict-v4 stays unchanged unless KEEP; nothing in mt/ was changed).

Pre-registration: tools/spillover/PREREG.md, sha256 `414ccc04ba00793b6e4e0f3817c86711b194aa99edd9300f6aab5b6dc1806ae9` (verified by run.py before computing). mt/predict.py sha256 at run time: `6c3e4078f37e1a20fe52d1175a96d1661d51a6ad895f1a1c77703b566f62f971`.
S = 0.7*own blend var + 0.3*(beta^2*SPY blend var + idio var), trailing 252d beta. X = 0.8*own blend var + 0.2*mean blend var of 10 group peers. Reference = predict-v4. Forecast distributions only (no positions, returns or costs).
Origins: month-ends 2010-01 to 2026-10 (202 months); develop = first 121, UNSEEN = last 81 (from 2020-02). Judged symbols kept: 33 of 33; dropped: none. Peers dropped: HES.
Leak check (truncation test, every 6th origin plus last; own series, SPY and peers truncated; REF, S, X): 1106 origin checks, max abs diff 0; the run would have aborted otherwise.
Index ETFs have only 2 peers, so X equals REF for them by the pre-registered MIN_PEERS=3 rule; SPY under S equals REF by construction.

## Candidate S: REJECT

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pooled pinball skill, 97.5% CI lower > 0 | 0.011% 97.5% CI [-0.123, 0.139] (95% [-0.106, 0.124]) | False |
| 2 | develop pooled pinball skill > 0 | 0.089% | True |
| 3 | unseen QLIKE skill > 0 | -1.02% (97.5% CI [-2.24, 1.77]) | False |
| 4 | unseen cov90 in 87-93 or closer to 90 | ref 88.48 -> cand 88.37 | True |

| group | period | months | pinball skill % | 97.5% CI | QLIKE skill % | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | p50 shift % |
|---|---|---|---|---|---|---|---|---|---|
| ALL | develop | 121 | 0.089 | [0.026, 0.157] | 1.56 | 87.10 -> 87.10 | 45.48 -> 45.51 | 21.67 -> 21.62 | 0.002 |
| ALL | unseen | 81 | 0.011 | [-0.123, 0.139] | -1.02 | 88.48 -> 88.37 | 46.69 -> 46.61 | 28.13 -> 28.06 | 0.005 |
| index_etfs | develop | 121 | -0.008 | [-0.083, 0.078] | 0.47 | 84.57 -> 84.57 | 45.45 -> 45.45 | 13.88 -> 13.84 | 0.001 |
| index_etfs | unseen | 81 | 0.068 | [-0.051, 0.187] | 1.36 | 88.89 -> 88.48 | 46.50 -> 46.91 | 18.85 -> 18.83 | 0.002 |
| stocks | develop | 121 | 0.096 | [0.029, 0.168] | 1.71 | 87.38 -> 87.38 | 45.49 -> 45.52 | 22.51 -> 22.46 | 0.002 |
| stocks | unseen | 81 | 0.007 | [-0.130, 0.144] | -1.27 | 88.44 -> 88.35 | 46.71 -> 46.58 | 29.06 -> 28.98 | 0.005 |
| energy | develop | 121 | 0.038 | [-0.243, 0.328] | -1.30 | 86.50 -> 87.33 | 44.85 -> 45.15 | 28.49 -> 28.58 | 0.016 |
| energy | unseen | 81 | -0.064 | [-0.319, 0.202] | -6.06 | 88.89 -> 88.68 | 47.12 -> 47.33 | 36.65 -> 36.82 | 0.027 |
| etf | develop | 121 | -0.008 | [-0.083, 0.078] | 0.47 | 84.57 -> 84.57 | 45.45 -> 45.45 | 13.88 -> 13.84 | 0.001 |
| etf | unseen | 81 | 0.068 | [-0.051, 0.187] | 1.36 | 88.89 -> 88.48 | 46.50 -> 46.91 | 18.85 -> 18.83 | 0.002 |
| financial | develop | 121 | -0.044 | [-0.207, 0.106] | 0.79 | 87.60 -> 87.47 | 45.45 -> 45.59 | 21.37 -> 21.39 | -0.000 |
| financial | unseen | 81 | 0.090 | [-0.086, 0.294] | -1.45 | 89.30 -> 89.51 | 43.00 -> 43.21 | 27.54 -> 27.53 | 0.000 |
| health | develop | 121 | 0.174 | [0.047, 0.290] | 2.21 | 87.19 -> 87.47 | 45.45 -> 44.77 | 22.08 -> 22.04 | 0.004 |
| health | unseen | 81 | 0.012 | [-0.198, 0.247] | -0.41 | 87.45 -> 88.07 | 49.38 -> 49.18 | 26.00 -> 25.97 | 0.007 |
| other | develop | 121 | 0.173 | [0.029, 0.319] | 2.38 | 88.43 -> 88.02 | 46.01 -> 46.42 | 16.49 -> 16.40 | -0.001 |
| other | unseen | 81 | 0.035 | [-0.164, 0.220] | -0.15 | 88.27 -> 88.27 | 45.68 -> 45.47 | 20.96 -> 20.86 | -0.003 |
| tech | develop | 121 | 0.217 | [0.081, 0.353] | 4.05 | 87.25 -> 86.91 | 45.12 -> 45.26 | 26.86 -> 26.65 | -0.003 |
| tech | unseen | 81 | -0.005 | [-0.374, 0.300] | 2.85 | 88.27 -> 87.24 | 48.35 -> 47.74 | 34.15 -> 33.70 | -0.005 |

Per symbol (unseen): pinball skill > 0 on 19 of 33; QLIKE skill > 0 on 12. Classes/groups with a significantly negative unseen pinball skill (95% CI upper < 0; caveat only): none.

## Candidate X: REJECT

| # | check | value | pass |
|---|---|---|---|
| 1 | unseen pooled pinball skill, 97.5% CI lower > 0 | 0.054% 97.5% CI [-0.098, 0.211] (95% [-0.078, 0.192]) | False |
| 2 | develop pooled pinball skill > 0 | 0.133% | True |
| 3 | unseen QLIKE skill > 0 | 3.65% (97.5% CI [0.65, 5.06]) | True |
| 4 | unseen cov90 in 87-93 or closer to 90 | ref 88.48 -> cand 88.48 | True |

| group | period | months | pinball skill % | 97.5% CI | QLIKE skill % | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | p50 shift % |
|---|---|---|---|---|---|---|---|---|---|
| ALL | develop | 121 | 0.133 | [0.038, 0.236] | 1.95 | 87.10 -> 86.28 | 45.48 -> 45.28 | 21.67 -> 21.40 | 0.005 |
| ALL | unseen | 81 | 0.054 | [-0.098, 0.211] | 3.65 | 88.48 -> 88.48 | 46.69 -> 46.24 | 28.13 -> 27.72 | 0.009 |
| index_etfs | develop | 121 | 0.000 | [0.000, 0.000] | 0.00 | 84.57 -> 84.57 | 45.45 -> 45.45 | 13.88 -> 13.88 | 0.000 |
| index_etfs | unseen | 81 | 0.000 | [0.000, 0.000] | 0.00 | 88.89 -> 88.89 | 46.50 -> 46.50 | 18.85 -> 18.85 | 0.000 |
| stocks | develop | 121 | 0.141 | [0.041, 0.250] | 2.22 | 87.38 -> 86.47 | 45.49 -> 45.26 | 22.51 -> 22.22 | 0.006 |
| stocks | unseen | 81 | 0.058 | [-0.104, 0.226] | 4.04 | 88.44 -> 88.44 | 46.71 -> 46.21 | 29.06 -> 28.60 | 0.010 |
| energy | develop | 121 | 0.302 | [-0.004, 0.636] | 0.92 | 86.50 -> 86.64 | 44.85 -> 44.48 | 28.49 -> 28.16 | -0.001 |
| energy | unseen | 81 | -0.024 | [-0.353, 0.347] | 6.09 | 88.89 -> 89.09 | 47.12 -> 46.91 | 36.65 -> 36.69 | 0.013 |
| etf | develop | 121 | 0.000 | [0.000, 0.000] | 0.00 | 84.57 -> 84.57 | 45.45 -> 45.45 | 13.88 -> 13.88 | 0.000 |
| etf | unseen | 81 | 0.000 | [0.000, 0.000] | 0.00 | 88.89 -> 88.89 | 46.50 -> 46.50 | 18.85 -> 18.85 | 0.000 |
| financial | develop | 121 | 0.044 | [-0.197, 0.284] | -0.29 | 87.60 -> 87.05 | 45.45 -> 45.32 | 21.37 -> 21.26 | 0.002 |
| financial | unseen | 81 | 0.011 | [-0.277, 0.338] | 2.03 | 89.30 -> 89.09 | 43.00 -> 42.59 | 27.54 -> 26.88 | 0.008 |
| health | develop | 121 | 0.091 | [-0.172, 0.339] | 0.46 | 87.19 -> 87.05 | 45.45 -> 44.49 | 22.08 -> 21.57 | -0.004 |
| health | unseen | 81 | 0.184 | [-0.144, 0.505] | 2.05 | 87.45 -> 88.07 | 49.38 -> 48.56 | 26.00 -> 25.37 | -0.005 |
| other | develop | 121 | -0.184 | [-0.507, 0.167] | 2.58 | 88.43 -> 84.99 | 46.01 -> 44.77 | 16.49 -> 15.60 | 0.014 |
| other | unseen | 81 | -0.089 | [-0.460, 0.353] | 0.41 | 88.27 -> 86.63 | 45.68 -> 44.44 | 20.96 -> 20.09 | 0.020 |
| tech | develop | 121 | 0.305 | [0.101, 0.517] | 6.20 | 87.25 -> 86.89 | 45.12 -> 46.80 | 26.86 -> 27.14 | 0.015 |
| tech | unseen | 81 | 0.177 | [-0.141, 0.497] | 8.96 | 88.27 -> 89.30 | 48.35 -> 48.56 | 34.15 -> 33.99 | 0.012 |

Per symbol (unseen): pinball skill > 0 on 18 of 33; QLIKE skill > 0 on 21. Classes/groups with a significantly negative unseen pinball skill (95% CI upper < 0; caveat only): none.

## Per symbol (information only)

| symbol | origins | mean beta | S unseen pinball % | S unseen QLIKE % | X unseen pinball % | X unseen QLIKE % |
|---|---|---|---|---|---|---|
| ACN | 202 | 0.98 | -0.39 | -1.88 | -0.78 | 10.11 |
| ADSK | 202 | 1.44 | -0.05 | 3.05 | 0.02 | 7.30 |
| AVGO | 147 | 1.54 | 0.22 | 5.48 | 0.28 | 5.74 |
| BDX | 202 | 0.66 | 0.11 | -1.90 | 0.51 | 8.63 |
| BLK | 202 | 1.30 | 0.00 | -1.28 | -0.12 | -0.18 |
| CB | 202 | 0.71 | 0.17 | -5.37 | -0.00 | 2.46 |
| CI | 202 | 0.80 | -0.19 | -1.45 | 0.29 | -1.30 |
| CRM | 202 | 1.29 | 0.06 | 3.74 | 0.64 | 14.78 |
| CVS | 202 | 0.68 | 0.05 | 2.86 | -0.22 | -1.10 |
| EMR | 202 | 1.15 | -0.07 | 4.70 | -0.15 | -3.62 |
| GIS | 202 | 0.37 | -0.21 | -1.31 | -0.43 | 0.80 |
| HSY | 202 | 0.43 | 0.09 | -10.17 | -0.05 | -1.71 |
| ITW | 202 | 0.99 | 0.03 | 5.43 | 0.22 | 2.08 |
| IWM | 202 | 1.17 | 0.14 | 4.98 | 0.00 | 0.00 |
| KLAC | 202 | 1.51 | -0.01 | 0.77 | 0.24 | 0.58 |
| KMB | 202 | 0.43 | 0.26 | 2.99 | -0.17 | 5.82 |
| KMI | 129 | 0.85 | 0.09 | -5.55 | -0.09 | 17.04 |
| MDLZ | 202 | 0.63 | 0.15 | -5.38 | 0.03 | -0.58 |
| MET | 202 | 1.30 | -0.18 | -2.39 | -0.14 | 1.76 |
| MPC | 125 | 1.11 | -0.02 | -2.66 | 0.03 | -0.77 |
| NTAP | 202 | 1.19 | 0.10 | 4.80 | 0.53 | 12.37 |
| OXY | 202 | 1.05 | -0.02 | -10.68 | -0.55 | -1.25 |
| PNC | 202 | 1.13 | 0.08 | -2.05 | 0.09 | 0.87 |
| PSX | 115 | 0.87 | -0.15 | -5.15 | 0.05 | 4.28 |
| QQQ | 202 | 1.15 | 0.04 | -0.29 | 0.00 | 0.00 |
| REGN | 202 | 1.01 | 0.18 | -3.05 | 0.17 | 1.09 |
| SCHW | 202 | 1.27 | 0.24 | 2.80 | -0.32 | -1.27 |
| SPY | 202 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| SYK | 202 | 0.90 | -0.08 | -3.45 | 0.16 | 2.70 |
| TMO | 202 | 0.98 | 0.01 | 4.41 | 0.30 | 3.44 |
| USB | 202 | 1.08 | 0.21 | -0.94 | 0.53 | 6.86 |
| VLO | 202 | 1.11 | -0.04 | -2.31 | 0.15 | 1.21 |
| WMB | 202 | 1.07 | -0.27 | -6.28 | 0.59 | 9.66 |

## Trials

Ledger: recorded forecast:spillover_mkt_v1 (new), forecast:spillover_xsec_v1 (new). Adoption in mt/predict.py is a separate decision by the project owner.

## Run note

The first launch crashed with an IndexError (a truncated peer series with zero bars in the leak test) after only SPY, QQQ and IWM were loaded and before any metric was computed or printed. The fix (return NaN for an empty source series) changed nothing defined in PREREG.md; the second launch is the one reported here. Peer HES could not be loaded and was dropped (listed, not replaced).
