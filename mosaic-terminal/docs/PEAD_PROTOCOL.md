# PEAD protocol P1 (written 2026-12-06, sha256 recorded in /tmp/pead_cache/PROTOCOL.sha256 BEFORE any return was computed)

Question: does post-earnings-announcement drift, measured with a standardized unexpected earnings score (SUE) built only from SEC EDGAR
XBRL, predict next-month and next-quarter excess return on ~40 liquid US large caps? No free analyst-consensus data exists, so the
surprise is the seasonal-random-walk SUE, not a consensus miss. Same discipline as `tools/insider/PROTOCOL_I1.md`: everything below is
fixed before returns are computed; the code (`mt/pead.py`) is run in two stages; a crash may be fixed if it is mechanical and is
disclosed in the results; a disappointing result may not be re-specified. Already rejected elsewhere in this project and NOT retried:
insider signals, rank scores.

What was looked at before this lock (disclosed): that data.sec.gov companyfacts and Yahoo chart answer through the agent proxy, and the
raw EPS fact layout for ONE name (AAPL: tag `EarningsPerShareDiluted`, unit `USD/shares`, entries carry start/end/val/filed/form/fp, 10-Q
entries include 3-month and year-to-date values, 10-K entries carry the full year). No SUE and no return of any kind was computed.

## Universe (fixed, 40 names, CURRENT large caps)
AAPL MSFT GOOGL AMZN META NVDA ORCL CSCO INTC TXN QCOM IBM | JPM BAC WFC GS MS | XOM CVX COP | JNJ PFE MRK ABBV LLY UNH |
PG KO PEP WMT COST HD MCD NKE DIS | CAT HON UNP | T VZ.
Chosen for liquidity, a long XBRL history and positive-EPS business models (no IPOs after 2010, no loss makers). SURVIVORSHIP BIAS: these
are today's large caps applied to 2012-2026; firms that fell out of the large-cap set are absent, so levels of excess return are biased
upward, and the bias is the same for the top and bottom tercile, so it affects the spread much less than the long-only leg. A name that
cannot be loaded is dropped and listed in the results; it is not replaced.

## Data (fixed)
- Earnings: SEC EDGAR XBRL companyfacts, `us-gaap` diluted EPS (tags in order: EarningsPerShareDiluted, EarningsPerShareBasicAndDiluted,
  DilutedEarningsLossPerShare, BasicAndDilutedEarningsLossPerShare; first tag that has the period wins), unit USD/shares, forms 10-Q and
  10-K only (no amendments).
- Availability date of a quarter = the `filed` date of the EARLIEST 10-Q/10-K that reports that quarter (point-in-time; never the period
  end). Q4 has no 10-Q: Q4 EPS = fiscal-year EPS (10-K) minus the 9-month year-to-date EPS (Q3 10-Q) of the same fiscal year (fallback:
  FY minus the sum of Q1..Q3); its availability date is the 10-K `filed` date. Every earlier quarter used inside an event's SUE is valued as
  the latest `filed <= the event's filing date` value (so restatements filed later are never used), and divided by the product of stock-split
  ratios whose ex-date lies after that value's `filed` date and on or before the event date (Yahoo split events), so all numbers are in the
  share units of the event date.
- LIMITATION (stated up front): the 10-Q/10-K filing normally comes on or AFTER the earnings press release (same day to about a month for
  the 10-K). Drift is therefore measured from the filing date, not from the release; any drift that happens between release and filing is
  not captured. A NO-EDGE here means "no tradable edge after the XBRL filing date", not "no PEAD in the literature".
- Prices: Yahoo daily bars (adjusted close = total return, split and dividend adjusted), via the same chart endpoint as `predict.load_series`;
  benchmark SPY; calendar = SPY trading days. Raw pulls cached under /tmp/pead_cache, never in the repo.

## Signal (fixed)
- EPS_q: diluted EPS of fiscal quarter q. d_q = EPS_q - EPS_{q-4} (q-4 = the quarter whose period end is 335..395 days earlier).
- SUE_q = d_q / max(std(d_{q-1}, ..., d_{q-8}), 0.01), sample std (ddof 1) of the 8 PRIOR seasonal differences (current one excluded). An
  event exists only if the 12 quarters q-12..q are consecutive (spacing 60..125 days) and all have EPS. So >= 8 history is required; the
  first events fall in 2012-2013.
- Buckets use FIXED cutoffs computed once from the DEVELOPMENT events (pooled across all names, filing date < 2019-01-01): tercile cutoffs
  (33.3 and 66.7 percentiles), decile cutoffs (10 and 90 percentiles), and the median of EAR (below). Bottom = SUE <= lower cutoff, top =
  SUE >= upper cutoff. Cutoffs are written to /tmp/pead_cache/cutoffs.json by the dev stage and frozen before the holdout stage; the same
  numbers are applied to the holdout (no look-ahead into it), and `pead_signal` uses the same frozen numbers.
- EAR (surprise-day return, one variant only) = stock adjusted-close return minus SPY return from the close two trading days before the
  last trading day <= filing date, to the close of that last trading day (ends on or before the filing date, so it is known before entry).

## Execution and outcome (fixed)
- Entry = the CLOSE of the first trading day strictly AFTER the filing date (filing day is never traded: filing time of day is unknown).
  Exit = the close h trading days after the entry close, h = 21 and h = 63 (exit index = entry index + h). Events whose exit lies beyond the
  last bar are unmatured and dropped (counted). Outcome = stock adjusted-close return minus SPY adjusted-close return over the same dates.
- Cost: 10 bp per side. Long leg pays 20 bp round trip. The short leg exists for MEASUREMENT ONLY (the product is long-only, no shorting) and
  is charged 20 bp as well, so net spread = (top - bottom) gross excess - 40 bp per event. The long-only number (top-bucket net excess vs
  SPY, minus 20 bp) is also reported, not deciding.

## Trials (fixed, 4 of the maximum 5; no others will be run, any extra trial would raise N and be disclosed)
| id | bucket rule | horizon |
|---|---|---|
| T1 (primary) | SUE terciles: long top, short bottom | 21 d |
| T2 | SUE terciles | 63 d |
| T3 | SUE deciles (top vs bottom decile) | 21 d |
| T4 | SUE + EAR confirm: long = top SUE tercile AND EAR >= dev median EAR; short = bottom SUE tercile AND EAR < dev median EAR | 21 d |
Bonferroni N = 4.

## Estimator (fixed)
- Cohort = calendar quarter of the filing date (e.g. 2019Q1). Per cohort: mean net excess of long-leg events minus mean of short-leg
  events minus 40 bp; a cohort needs >= 3 events in each leg or it is dropped (counted).
- Mean = mean of cohort values; t = mean / (sd / sqrt(n)) over cohorts (clustering by quarter), two-sided p from Student t with n-1 df.
  Annualisation (decides): per-event net spread x 252/h (x12 for 21 d, x4 for 63 d). A more conservative x4 (one event per name per quarter)
  figure is reported alongside, not deciding.
- Develop = filings before 2019-01-01 (informational: no parameter is chosen from it except the frozen cutoffs and the EAR median).
  Holdout = filings 2019-01-01 onward, run ONCE (the script writes /tmp/pead_cache/holdout.lock and refuses a second run).

## Pass bar (fixed; a trial PASSES only if ALL hold)
1. Holdout net spread >= +1.0 pt/yr-equivalent (252/h annualisation).
2. Holdout cohort-clustered t >= 2.0.
3. Develop (pre-2019) GROSS spread has the same sign (positive; gross because the net bar is a holdout test and cost would make the
   sign check vacuous).
4. Bonferroni-adjusted two-sided p = min(1, 4 x p) < 0.05.
Overall verdict: PASS if at least one trial passes, else FAIL = NO-EDGE. The record string in `pead_signal` carries the verdict and is
labelled NO-EDGE on FAIL. A PASS would still need a forward test (`mt` ledger style) because the universe is survivorship-biased and the
10-Q date lag limits what a live user can capture.
