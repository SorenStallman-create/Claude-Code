# Forecast C1 (IV-regression vol + mean centering): REJECTED, 2026-12-06

Pre-registration locked before the run (PREREG.md, sha256 in PREREG.sha256). Code: run.py. Raw: results.json.
Reference = predict-v4 (live). Candidate C1 = vol iv + center mean. SPY, IWM (^VIX), QQQ (^VXN), h=21, walk-forward month-end. Develop = first 60% of origins, unseen = last 40%.

| symbol | develop QLIKE gain | unseen QLIKE gain | unseen pinball gain (95% CI) | unseen cov90 ref -> C1 | unseen cov50 ref -> C1 |
|---|---|---|---|---|---|
| SPY | +0.057 | +0.193 | +0.0003 [+0.0000, +0.0005] | 86.2 -> 84.1 | 44.9 -> 47.8 |
| IWM | +0.048 | +0.195 | +0.0004 [-0.0000, +0.0010] | 85.4 -> 81.6 | 43.7 -> 42.7 |
| QQQ | -0.178 | +0.187 | +0.0000 [-0.0002, +0.0003] | 89.0 -> 88.1 | 48.6 -> 44.0 |

Keep rule: failed on all four clauses.
- Pooled develop QLIKE gain is -0.025 (QQQ 2004-13 drags it negative): fail.
- Pinball CI lower bound > 0 on 0 of 3 symbols (need 2): fail.
- Pooled unseen cov90 84.6 (need 87-93): fail.
- Pooled unseen cov50 44.8 (need 45-55): fail.

Reading: the IV regression lowers vol forecast error on the unseen 40% (QLIKE +0.19 on all three), but that gain does not hold in the develop period (QQQ), and quantile accuracy does not improve (pinball CIs include 0). Coverage gets worse, not better. So C1 improves the sigma number, not the bands the terminal shows.

Verdict: no change to predict-v4. Nothing merged to PR 1. Trial to log: forecast:ivcenter_c1 (1 trial).

Cumulative status (all pre-registered): direction has no edge. Vol skill is real but small, significant only on QQQ (+19% QLIKE, CI +1..+34). Bands sit at 86-89% against 90 nominal. Rejected or not adopted: regcenter, bandcal, GPD tails, scale calibration, HAR, IV blend with median centering, and this C1. Next real evidence is forward: monthly scoring of the v4 forecast ledger (mt forecast log / score) and the Dec 31 F2 checks.
