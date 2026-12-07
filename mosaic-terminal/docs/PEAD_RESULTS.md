# PEAD results P1 (run 2026-12-06; protocol `docs/PEAD_PROTOCOL.md`, sha256 547e8998...65d55dd recorded before any return was computed)

## Verdict: FAIL, tag NO-EDGE (0 of 4 trials pass)

Post-earnings-announcement drift built from SEC XBRL standardized unexpected earnings (SUE) shows no tradable edge on 39 liquid large
caps after the 10-Q/10-K filing date. The holdout (filings 2019-01-01 onward, one run, lock file written) has a negative net top-minus-bottom
spread at both horizons. This is a test of "SUE from the filing date, no consensus data", not a refutation of PEAD in the literature.

## Holdout (1,214 events, filings 2019-2026, single run)
Net spread = long top bucket minus short bottom bucket of excess return vs SPY, minus 40 bp (10 bp per side, both legs); mean over calendar-quarter
cohorts, t clustered by quarter. "pt/yr-eq" = net per event x 252/h (deciding); x4 shown in brackets (one event per name per quarter).

| trial | cohorts | legs L/S | gross/event | net/event | pt/yr-eq (x4) | t | p | Bonf. p (x4) | dev gross | long-only net/event (t) | pass |
|---|---|---|---|---|---|---|---|---|---|---|---|
| T1 SUE tercile, 21d (primary) | 31 | 384/418 | -0.21% | -0.61% | -7.3 (-2.4) | -1.01 | 0.32 | 1.00 | +0.33% | +0.24% (+0.77) | no |
| T2 SUE tercile, 63d | 30 | 375/410 | +0.38% | -0.02% | -0.1 (-0.1) | -0.02 | 0.98 | 1.00 | +0.33% | +0.55% (+0.73) | no |
| T3 SUE decile, 21d | 3 | 22/12 | -1.86% | -2.26% | -27.2 (-9.1) | -0.55 | 0.64 | 1.00 | -0.68% | -1.56% (-1.08) | no |
| T4 SUE + EAR confirm, 21d | 23 | 178/171 | -0.10% | -0.50% | -6.0 (-2.0) | -0.54 | 0.59 | 1.00 | -0.01% | +0.65% (+1.00) | no |

Failed conditions: every trial fails net >= +1 pt/yr, t >= 2 and Bonferroni p < 0.05; T3 and T4 also fail the "same sign in the develop sample"
check (develop gross -0.68% and -0.01%). T1 and T2 have a positive develop gross spread (+0.33% per event) that did NOT carry over: T1 holdout gross is
-0.21%, T2 gross +0.38% is smaller than the 40 bp cost it must clear and has t of about 0.

## Develop (1,010 events, filings 2011-2018; informational, nothing was tuned on it except the frozen cutoffs)
| trial | cohorts | gross/event | net/event | pt/yr-eq | t | long-only net/event (t) |
|---|---|---|---|---|---|---|
| T1 | 29 | +0.33% | -0.07% | -0.9 | -0.15 | +0.45% (+1.57) |
| T2 | 29 | +0.33% | -0.07% | -0.3 | -0.08 | +1.10% (+2.27) |
| T3 | 10 | -0.68% | -1.08% | -13.0 | -0.93 | -0.33% (-0.56) |
| T4 | 25 | -0.01% | -0.41% | -4.9 | -0.80 | +0.11% (+0.34) |

The long-only top-tercile 63d number (+1.10% net per event vs SPY, t 2.27 in develop) is the only nominally significant figure anywhere, it is not one of the
decision statistics, it shrinks to +0.55% (t 0.73) in the holdout, and the universe is survivorship-biased (today's large caps), which inflates any long-only excess
vs SPY. It is not evidence of an edge.

## Frozen cutoffs (from the 1,010 develop events, applied unchanged to the holdout)
SUE terciles -0.027 / +0.797; deciles -1.427 / +2.525; EAR median +0.046%. (Copied into `CUTS` in `mt/pead.py` before the holdout run.)

## Data and coverage (disclosed, none of it chosen after seeing returns)
- 39 of 40 names loaded. XOM has only 8 diluted-EPS periods in companyfacts (too few for 13 consecutive quarters); dropped as the protocol requires, not
  replaced. GOOGL (events from 2019) and DIS (from 2021) have sparse or non-consecutive early quarterly EPS facts under the pre-registered tags (cause not
  investigated further), so the universe is thinner than 39 early on. 2,224 events total, 11 unmatured at 21d, 38 at 63d, 0 missing EAR.
- Largest SUE magnitudes are real one-offs (Q4 2017 tax-reform charges: HON, JNJ, ORCL, CSCO, IBM; UNP gain), harmless to tercile ranks; the std floor of 0.01 was not
  decisive anywhere that matters.
- Statistical power is low: the T1 holdout standard error of the net spread is about 0.6% per event, so only an effect larger than roughly +1.2% per 21-day event
  would have been detected; the +1 pt/yr-eq bar corresponds to just 0.08% per event but needs 0.48% gross to clear 40 bp cost. T3 has only 3 usable quarterly cohorts
  (deciles of ~40 names leave under 3 events per leg per quarter) and is effectively untested, it fails mainly on the sign and p-value, not on informative evidence.
- The filing date lags the earnings release (same day to weeks), so the first and often largest part of the drift is before entry by construction. A consensus-based
  surprise measured at the 8-K release date would be a different (untested) experiment and needs paid data.
- Survivorship bias (current large caps) as in the protocol; mechanical notes: tests are synthetic-only (`tests/test_pead.py`, 20 pass); no protocol parameter was
  changed after the lock; no crash fixes were needed. The raw EDGAR and Yahoo pulls and the intermediate JSONs are in /tmp/pead_cache (not in the repo).

## Trial count
4 pre-registered trials (T1-T4), each run once on the holdout; Bonferroni N = 4. Together with the earlier project trials (insider I1 and screener) PEAD adds to the
"no edge found" list. `pead_signal(sym)` in `mt/pead.py` returns the latest SUE, its frozen bucket, days since filing and the record string tagged NO-EDGE: it is
context, not a signal.
