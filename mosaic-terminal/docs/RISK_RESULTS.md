# RISK results (single run 2026-12-06; protocol docs/RISK_PROTOCOL.md, sha256 d6c48e91c9e01523dfc24b254476f4d422d9b5f28392b9f7d5a534c5ec3e66f6)

Bottom line: out of sample, none of the three components passed its pre-registered bar. Drawdown probabilities were skilled in development (+0.099 Brier skill) and
lost that skill on the 3-year holdout (-0.026). The regime label sorted forward risk in development and not on the holdout. Vol-target sizing cut drawdowns versus an
exposure-matched baseline (a PASS sub-claim) but did not lift Sharpe. Direction was not tested and stays UNPROVEN. `mt.risk.risk_report` therefore tags all three
components NO-EDGE and prints the tested record next to them.

Setup as pre-registered: SPY QQQ IWM XLK AAPL MSFT JPM XOM NVDA (data through 2026-12-04, Yahoo, adjusted close); 8-year burn-in per symbol; weekly origins; dev = origins whose
outcome ends before 2023-12-01 (run first on series truncated at that date; the final run reproduced the dev numbers exactly), holdout = 2023-12-01 onward, evaluated once.
Trials: 5 of the allowed 6 (V1, V2, V3, regime, sizing). Selection on dev: V3 was +0.0036 above V1, below the +0.01 switching margin, so the primary V1 (filtered historical
simulation) was selected and was the only variant run on the holdout.

## 1. P(max drawdown from today >= K within h days): FAIL (NO-EDGE)
Dev pooled Brier skill by variant (mean over 9 symbols, 95% CI | Bonferroni 98.3% CI): V1 +0.099 [+0.020, +0.167] | [+0.003, +0.180]; V2 +0.075 [+0.016, +0.131]; V3 +0.103 [+0.035, +0.162].
Per-symbol dev skills were all positive for all three variants (V1 9/9).

| Criterion (selected V1) | Result | Pass? |
|---|---|---|
| P1 holdout pooled Brier skill > 0, 95% CI lower > 0 | -0.026 [-0.126, +0.068] | FAIL |
| P2 dev pooled Brier skill > 0, Bonferroni CI lower > 0 | +0.099, CI lower +0.003 | PASS |
| P3 dev: skill > 0 on >= 6/9 symbols | 9/9 | PASS |
| P4 holdout: skill > 0 on >= 6/9 symbols | 4/9 | FAIL |
| P5 log-loss skill > 0 in dev and holdout | dev +0.094, holdout -0.029 | FAIL |

Holdout per-symbol Brier skill (SPY QQQ IWM XLK AAPL MSFT JPM XOM NVDA): -0.159, -0.080, -0.114, -0.015, +0.080, -0.078, +0.083, +0.045, +0.001. The three index ETFs, the sector ETF and MSFT were worse than just using the
long-run frequency. Dev calendar-year folds: pooled skill positive in 25 of 36 years.

Per cell (Brier skill, selected V1; tag needs CI lower > 0 in both periods at alpha 0.05/6, none met it):

| Cell | Dev skill | Holdout skill | Tag |
|---|---|---|---|
| 21d, 5% | +0.141 | -0.004 | NO-EDGE |
| 21d, 10% | +0.100 | +0.025 | NO-EDGE |
| 21d, 20% | +0.045 | -0.025 | NO-EDGE |
| 63d, 5% | +0.041 | -0.072 | NO-EDGE |
| 63d, 10% | +0.069 | -0.087 | NO-EDGE |
| 63d, 20% | +0.069 | -0.187 | NO-EDGE |

Calibration (pooled over symbols and cells; predicted bin vs realized frequency, n):

| Predicted bin | Dev pred / real (n) | Holdout pred / real (n) |
|---|---|---|
| < 2% | 0.7% / 1.5% (9729) | 0.9% / 0.5% (1116) |
| 2-5% | 3.3% / 4.1% (5613) | 3.5% / 4.0% (571) |
| 5-10% | 7.3% / 7.8% (4900) | 7.4% / 8.7% (874) |
| 10-20% | 14.6% / 13.3% (7120) | 14.1% / 13.0% (923) |
| 20-40% | 29.8% / 27.9% (10045) | 31.6% / 31.6% (1144) |
| >= 40% | 73.7% / 67.7% (30219) | 68.0% / 63.8% (3064) |

The probabilities are broadly calibrated (a little over-confident in the top bin, and a bit low for the rarest events in dev), yet the holdout skill is negative: the baseline
frequency is already hard to beat when the 3 holdout years contain only a short, sharp stress episode (probably April 2025; not checked) and long calm stretches. Overlapping windows and few independent
episodes make the 20% cells very low-power; the wide intervals say so. Result: drawdown probabilities are context, not a tested edge.

## 2. Vol regime labels: FAIL (NO-EDGE)
Dev (all 9 symbols, weekly origins) is clean and monotone; the holdout is not.

| Regime | Dev n | Fwd vol % | Fwd MDD21 % | P(MDD21>=10%) | 21d ret std % | Hold n | Fwd vol % | Fwd MDD21 % | P(MDD21>=10%) | 21d ret std % |
|---|---|---|---|---|---|---|---|---|---|---|
| low | 3184 | 19.8 | 4.92 | 9.0% | 6.78 | 551 | 22.7 | 5.92 | 12.7% | 7.27 |
| normal | 4748 | 25.8 | 6.69 | 19.1% | 8.48 | 672 | 24.4 | 6.08 | 15.6% | 7.12 |
| high | 2625 | 33.4 | 8.13 | 26.5% | 10.27 | 70 | 34.2 | 7.82 | 25.7% | 9.70 |
| crisis | 753 | 49.5 | 11.73 | 44.8% | 12.29 | 28 | 28.5 | 6.14 | 10.7% | 8.96 |

Dev: strictly monotone in forward vol and forward MDD, 9/9 symbols ordered: PASS. Holdout: forward vol and MDD both fail strict monotonicity (crisis is below high; only 28 crisis origins, all in a
spike that faded quickly), 5/9 symbols ordered, bar needs 6: FAIL. Component = NO-EDGE (needs both periods). Context only: over 36 years the label clearly separates risk (crisis forward vol 2.5x low); the
holdout failure is mostly small-sample (70 high, 28 crisis origins), but the pre-registered bar was not met and is not re-cut. Mean forward returns by regime (dev 1.7 / 1.1 / 2.3 / 1.8%, holdout 1.3 / 2.2 / 4.0 / 7.0%) are in the study output (not committed) for context
only and carry no direction claim.

## 3. Sizing hint (vol target 15%, cap 1.5x, no shorting, 5 bps costs, 1-day lag): FAIL overall (NO-EDGE); drawdown sub-claim PASS
Mean of 9 symbols per period (rf = 0, cash earns 0):

| Period | Sharpe VT / buy-hold | Max DD VT / exposure-matched / buy-hold | CAGR VT / buy-hold | Ann vol VT / buy-hold | Mean weight |
|---|---|---|---|---|---|
| Dev | 0.688 / 0.616 | 35.4% / 47.2% / 65.4% | 9.7% / 15.5% | 15.0% / 30.5% | 0.67 |
| Holdout | 0.833 / 0.898 | 18.0% / 18.9% / 28.4% | 12.6% / 22.1% | 15.6% / 26.5% | 0.68 |

- S-a Sharpe: dev pooled difference +0.072 [-0.032, +0.174], 8/9 symbols positive; holdout -0.065 [-0.164, +0.019], 0/9 positive. FAIL (needs CI lower > 0 and >= 6/9 in both).
- S-b Drawdown vs the exposure-matched constant weight: dev 9/9 shallower, holdout 8/9 shallower (vs buy-hold 9/9 in both). PASS. In the holdout the margin is thin (18.0% vs 18.9% pooled), because much of the drawdown cut is simply holding about 0.68x.
- The scale lowers volatility and drawdown mechanically and gives up return; it did not improve risk-adjusted return out of sample. It stays a hint (a risk-control convention).

## What `risk_report` does with this
Prints probabilities, the regime label with that symbol's own historical forward-risk table, and the sizing hint, each tagged NO-EDGE (PASS would print only if the bar were met), with the record string:
`Brier skill -0.026 holdout (+0.100 dev), 4/9 syms holdout [NO-EDGE]; regime sorts forward risk dev yes / holdout no [NO-EDGE]; vol-target Sharpe diff -0.07 holdout [NO-EDGE], max drawdown better than exposure-matched 8/9 holdout [PASS]`.
Direction: UNPROVEN, not tested here. Not tried and not run again after seeing results: any re-cut of the regime cutoffs, other targets, other thresholds. Any follow-up is a new trial with a new protocol.
Reproduce: `python -m mt.risk dev` then `python -m mt.risk final` (network; dev ~1 min, final ~2 min).
