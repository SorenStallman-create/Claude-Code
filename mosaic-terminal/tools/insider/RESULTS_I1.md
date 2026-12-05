# Insider protocol I1 results (run 2026-12-05T22:56:26Z)

Protocol: tools/insider/PROTOCOL_I1.md, sha256 `d55729c8bc35454db505cf0208c5146fc075594d52aeefc25318fa656ad0b827` (matches PROTOCOL_I1.sha256: True). Runner tools/insider/run_i1.py sha256 `4843acad398b2f14a1c72e7d4454b25da3cab316c7d42fbcdef0d47746f9ed0c`. Run once.

Universe: 518 tickers (current S&P 500 union Nasdaq-100, as of 2026-12-05); **survivorship-biased** (current constituents applied to 2014-2026; excess vs SPY is biased upward, so a pass would be inflated, a fail is not rescued by it).
Insider data: SEC Insider Transactions Data Sets 2014-01-02 .. 2026-03-31 (334,011 Form 4/4A filings, 827,035 lines). Tickers unmapped to an issuer CIK: 0 (none). Mapped but no Form 4 filings (foreign filers, spin-offs, other share classes): 11 (ASML, CCEP, FDXF, FER, HONA, NBIS, PDD, SHOP, SPCX, TRI, VYLR). Tickers with no Yahoo price series: 2 (AES, TECH). Price data to 2026-12-04.

Net excess = (stock - SPY) open-to-open over 21 trading days from the next-day open after the Form 4 filing date, minus round-trip costs (20 bp large / 50 bp otherwise); I-C is scored as -(excess) - cost (avoid flag). Bonferroni alpha 0.0125, CI = 98.75% month-block bootstrap.

| signal | n dev / unseen | dev mean | unseen mean (net) | 98.75% CI | p (1-sided) | gross | annualised | verdict |
|---|---|---|---|---|---|---|---|---|
| I-A cluster buy | 212 / 141 | +0.64% | -0.75% | [-2.55%, +1.04%] | 0.860 | -0.32% | -1.03 pt/yr | **NO-EDGE OOS** |
| I-B CEO/CFO buy | 347 / 231 | +0.29% | -0.31% | [-1.66%, +0.88%] | 0.714 | +0.09% | -0.86 pt/yr | **NO-EDGE OOS** |
| I-C discretionary net selling (avoid flag) | 3606 / 2406 | -0.48% | -0.23% | [-0.87%, +0.49%] | 0.799 | +0.17% | -3.05 pt/yr | **NO-EDGE OOS** |
| I-D buy after 20% drawdown | 233 / 155 | +0.15% | -0.24% | [-2.34%, +1.53%] | 0.628 | +0.17% | -0.46 pt/yr | **NO-EDGE OOS** |

KEEP needs all of: >= 100 unseen events, unseen mean > 0, CI lower bound > 0, develop mean > 0, annualised >= +1.0 pt/yr. Conditions met per signal:

- I-A: n_unseen>=100=yes, unseen_mean>0=NO, ci98.75_lo>0=NO, develop_mean>0=yes, annual>=1.0pt=NO
- I-B: n_unseen>=100=yes, unseen_mean>0=NO, ci98.75_lo>0=NO, develop_mean>0=yes, annual>=1.0pt=NO
- I-C: n_unseen>=100=yes, unseen_mean>0=NO, ci98.75_lo>0=NO, develop_mean>0=NO, annual>=1.0pt=NO
- I-D: n_unseen>=100=yes, unseen_mean>0=NO, ci98.75_lo>0=NO, develop_mean>0=yes, annual>=1.0pt=NO

## Detail (secondary, not deciding)

### I-A cluster buy
- eligible events 353 (develop 212 2014-01-27..2021-03-04; unseen 141 2021-03-05..2026-03-25; split 2021-03-05); dropped before the split: {"no_valid_open": 5, "overlaps_previous_hold": 2, "no_price_series": 5}
- unseen: mean net -0.75%, gross -0.32%, hit rate (net>0) 44%, mean round-trip cost 0.43%, annualised -1.03 pt/yr from 141 taken events over 5.1 years (27.5/yr, cap 20 positions)
- vs equal-weight same-universe basket: mean -0.82%, CI [-2.55%, +0.96%], p 0.880
- 63-day hold (n=141, overlaps allowed): mean net vs SPY -0.40%, vs basket -0.60%
- cost buckets: large n=33 mean -1.74%; other n=108 mean -0.44%
- by entry year: 2021 n=23 +1.3%, 2022 n=26 -2.1%, 2023 n=27 -1.8%, 2024 n=17 +0.5%, 2025 n=37 +0.1%, 2026 n=11 -4.2%

### I-B CEO/CFO buy
- eligible events 578 (develop 347 2014-01-27..2022-02-16; unseen 231 2022-02-18..2026-03-27; split 2022-02-18); dropped before the split: {"overlaps_previous_hold": 1, "no_valid_open": 3, "no_price_series": 4}
- unseen: mean net -0.31%, gross +0.09%, hit rate (net>0) 46%, mean round-trip cost 0.40%, annualised -0.86 pt/yr from 231 taken events over 4.2 years (55.3/yr, cap 20 positions)
- vs equal-weight same-universe basket: mean -0.45%, CI [-1.48%, +0.54%], p 0.849
- 63-day hold (n=231, overlaps allowed): mean net vs SPY -0.57%, vs basket -0.55%
- cost buckets: large n=74 mean -0.06%; other n=157 mean -0.43%
- by entry year: 2022 n=44 +0.4%, 2023 n=59 -0.5%, 2024 n=42 -1.8%, 2025 n=66 +0.4%, 2026 n=20 -0.6%

### I-C discretionary net selling (avoid flag)
- eligible events 6012 (develop 3606 2014-01-06..2020-08-17; unseen 2406 2020-08-18..2026-03-31; split 2020-08-18); dropped before the split: {"overlaps_previous_hold": 30, "no_price_series": 9}
- unseen: mean net -0.23%, gross +0.17%, hit rate (net>0) 52%, mean round-trip cost 0.40%, annualised -3.05 pt/yr from 1144 taken events over 5.7 years (200.8/yr, cap 20 positions)
- vs equal-weight same-universe basket: mean -0.07%, CI [-0.53%, +0.41%], p 0.660
- 63-day hold (n=2406, overlaps allowed): mean net vs SPY -0.26%, vs basket +0.29%
- cost buckets: large n=816 mean -0.01%; other n=1590 mean -0.34%
- by entry year: 2020 n=206 -1.8%, 2021 n=497 -0.1%, 2022 n=330 +0.2%, 2023 n=352 +0.8%, 2024 n=497 +0.2%, 2025 n=382 -1.7%, 2026 n=142 +0.6%

### I-D buy after 20% drawdown
- eligible events 388 (develop 233 2014-03-19..2022-05-06; unseen 155 2022-05-09..2026-03-27; split 2022-05-09); dropped before the split: {"overlaps_previous_hold": 1, "no_price_series": 6}
- unseen: mean net -0.24%, gross +0.17%, hit rate (net>0) 48%, mean round-trip cost 0.41%, annualised -0.46 pt/yr from 155 taken events over 4.0 years (39.0/yr, cap 20 positions)
- vs equal-weight same-universe basket: mean -0.36%, CI [-2.30%, +1.16%], p 0.710
- 63-day hold (n=155, overlaps allowed): mean net vs SPY -0.52%, vs basket -0.42%
- cost buckets: large n=49 mean -0.24%; other n=106 mean -0.23%
- by entry year: 2022 n=25 -1.1%, 2023 n=43 -0.3%, 2024 n=21 -1.7%, 2025 n=50 +1.1%, 2026 n=16 -0.9%

## Reading (added by hand after the run; the tables above are the script's output, unedited)
Plain result: no edge. None of the four signals passes; every unseen mean net excess is NEGATIVE (I-A -0.75%, I-B -0.31%, I-C scored as an avoid flag -0.23%, I-D -0.24% per 21-day event) and
every Bonferroni CI straddles zero (one-sided p 0.63 to 0.86). Develop means were positive for I-A, I-B, I-D (+0.64%, +0.29%, +0.15%) and negative for I-C: the develop-period sign did not carry into the unseen 40%.
Gross of costs the events are about flat versus SPY (I-A -0.32%, I-B +0.09%, I-C +0.17%, I-D +0.17%), so costs are not what kills them; there is simply no measurable drift.
Against the equal-weight same-universe basket the 21-day means are also negative (-0.82%, -0.45%, -0.07%, -0.36%) with CIs spanning zero; the 63-day secondary is no better (the one positive number, I-C's 63-day score vs the basket +0.29%, is secondary, has no CI computed and decided nothing). The survivorship bias in the universe flatters buys vs SPY, so this negative result is, if anything, generous to the signals.
Limits: events end 2026-03-31 (the 2026q2+ SEC data sets are not published); sample sizes are modest (I-A 141 unseen events, ~5 years) and the 98.75% CIs are 2 to 4 points wide per event (I-A [-2.55%, +1.04%]), so only large per-event edges could have been detected; I-C is a very loose flag (2,406 unseen events) and mostly fires in
names with routine insider selling; cost bucket by a dollar-volume proxy, not market cap; AES and TECH had no Yahoo price series (their events were dropped: 5, 4, 9, 6 events for I-A..I-D, counted in the dropped lists above); 11 universe tickers have no Form 4 filings (foreign private issuers, new spin-offs).
Not a recommendation and not an expectation: this says insider filings, as defined by these four pre-registered rules, did not predict 21-day relative returns in this universe and period.

## Trials
Trials in the shared ledger after this run: 96 distinct (4 added by I1; Bonferroni within I1 is 0.0125; across the whole ledger the multiplicity is larger).

