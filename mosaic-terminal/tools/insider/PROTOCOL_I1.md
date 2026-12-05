# Insider protocol I1 (written 2026-12-05, LOCKED by PROTOCOL_I1.sha256 BEFORE any forward return was computed)

Question: does insider trading (SEC Form 4) predict stock returns, on a larger universe than 119 large caps, incl. Nasdaq names?
Same discipline as tools/data_hunt/PREREG.md: signals, thresholds, costs, split and the keep rule are fixed here; there is NO re-specification
after results; the analysis (tools/insider/run_i1.py) is run ONCE after this file's sha256 is written; a crash before any return is written
may be fixed (mechanical bug only, stated in the results), a result that disappoints may not.

What was looked at before this lock (disclosed): the SEC zips' column formats, the universe source, counts of Form 4 rows per year and
transaction code, ticker/CIK mapping coverage, one Yahoo price sample (NVDA, 2024-06) to learn that Yahoo volume is split-adjusted, and the
NUMBER of triggers of I-A / I-B / I-C after the 30-day suppression and before any price filter (365 / 586 / 6,051 over 2014-2026; thresholds were
not changed because of these counts; I-D needs prices and was not counted, so it may fall under the 100-event bar, which then decides it).
No forward return and no performance number of any kind was computed or seen.

## Data (fixed)
- Universe: current S&P 500 union Nasdaq-100 = 518 tickers (tools/insider/universe.csv; sources Wikipedia "List of S&P 500 companies"
  edited 2026-11-08, Wikipedia "List of NASDAQ-100 companies" edited 2026-10-24, api.nasdaq.com nasdaq100 list dated 2026-12-04; retrieved 2026-12-05).
  SURVIVORSHIP BIAS: these are CURRENT constituents applied to 2014-2026; firms that were dropped, acquired or went bankrupt are absent and firms
  that were added after a rise are present for their whole history. All excess returns are biased upward vs SPY (the primary benchmark); the
  secondary benchmark (equal-weight basket of the same universe) shares the bias and so partly neutralises it. A KEEP would need to be read with this.
- Insider data: SEC Insider Transactions Data Sets 2014q1..2026q1 (49 quarters; 2026q2 onward not yet published), Form 4 and 4/A only, non-derivative
  table, mapped via ISSUERCIK (SEC company_tickers.json, universe CIK column, symbol as filed; a predecessor CIK that filed under the same symbol is joined
  only if it shares >= 3 reporting owners with the current CIK and its filing span overlaps the current CIK's by <= 30 days, so reorganisations are joined and
  unrelated reuse of a symbol is not; a few legitimate predecessors are therefore missed, e.g. JCI before 2016). Table built by `mt insider-data build`
  (mt/insiderdata.py) on 2026-12-05: 827,035 lines, 334,011 filings, 2014-01-02..2026-03-31, 519 issuers with filings, 0 unmapped tickers,
  11 mapped without any Form 4 (ASML, CCEP, FDXF, FER, HONA, NBIS, PDD, SHOP, SPCX, TRI, VYLR); events.csv.gz sha256 9914a2ccd1bbf9fff9e3a54d3f2e3f157b79e7a6985021f2361b678d1801441b. Unmapped / no-filing names are listed in the results.
- Time of an event = FILING_DATE only. Rows used are `primary` owner rows (first listed reporting owner of a filing: joint filings repeat the same
  transactions under every owner). Only filings that are NOT 4/A can TRIGGER an event, except an orphan 4/A (no original in the table), which triggers
  on its own filing date. A 4/A replaces the lines of its original (same issuer, owner, original filing date, trans date, code, security) in every
  window evaluated on or after the 4/A's filing date (`insiderdata.asof_view`), and such a replaced line keeps the ORIGINAL filing date as its
  position in the 30-day window (a correcting 4/A is not a new purchase).
- Prices: Yahoo daily bars (split-adjusted OHLC, volume; adjclose) via the same chart endpoint as `predict.load_series`. Adjusted open =
  open x adjclose/close (dividend adjusted). Calendar = SPY trading days. Last bar 2026-12-04.

## Execution (fixed)
- Entry = the OPEN of the first trading day strictly AFTER the filing date (next-day open; the filing time of day is unknown, so the filing day is
  never traded). Exit = the open 21 trading days after the entry open (hold 21 trading days). 63-day exit reported as SECONDARY (not deciding; overlaps
  between events of one ticker are allowed there). An event needs valid adjusted opens for the stock and SPY at entry and exit, else it is dropped
  and counted (events whose exit lies beyond the last bar are unmatured and dropped).
- Return of an event = stock open-to-open adjusted return. Excess = stock minus SPY over the same dates (decision). Secondary: minus the
  equal-weight same-universe basket (all universe names with valid opens at both dates; not deciding).
- Costs per side: 10 bp for large names, 25 bp otherwise; round trip = 2 sides. LARGE = top 150 of the universe by 60-trading-day average dollar volume
  (close x volume) ending on the filing date. This is the stated proxy for "above $50B market cap" (no point-in-time market cap is available keyless;
  150 is a round number fixed here, not calibrated against any market-cap list). Net excess = excess - round-trip cost.
- I-C is a NEGATIVE flag with no shorting: its score is -(excess) - round-trip cost (conservative: costs charged as if implemented as an underweight).
  Scores below are "net" for all four signals in this sense.

## Signals (family of 4, Bonferroni alpha = 0.05/4 = 0.0125 -> 98.75% bootstrap CI)
All windows are calendar days ending on the event filing date, inclusive, built from `asof_view` at that date (no later filing). Value = shares x price
of open-market lines with price > 0. One event per ticker per 30 calendar days (after an event on filing date f, triggers on dates <= f+30 are
ignored); additionally an event is dropped if its entry precedes the previous event's exit for that ticker (so overlapping holds count once).
- I-A cluster buy: code P, >= 3 distinct reporting-owner CIKs in the 30 days ending on the filing date, total value >= $100,000. Event = the
  filing that completes the cluster (first trigger date satisfying it).
- I-B CEO or CFO purchase: a filing (date f) where an owner whose title matches CEO / Chief Executive or CFO / Chief Financial / Principal Financial
  (insiderdata role flags) has code-P lines in that filing with total value >= $250,000, or (value >= $50,000 and bought shares >= 1% of the holdings
  before the purchase; holdings before = shares owned after the latest line of that owner/security/direct-indirect group minus the shares bought; a
  non-positive holding before counts as >= 1%).
- I-C discretionary net selling (tested as NEGATIVE excess): code S lines that are NOT 10b5-1 (neither `plan_10b5_1` nor `plan_10b5_1_filing`),
  >= 3 distinct sellers in the 30 days ending on the filing date, and net value (discretionary S value minus all code-P value in the same window)
  >= $1,000,000. Codes G, F, M, A, D, J etc. are never counted. Event = the first filing date satisfying it.
- I-D I-A or I-B (raw triggers, before their own 30-day suppression) when the adjusted close on the filing date is >= 20% below the highest adjusted
  close of the 252 trading days ending that day (close <= 0.8 x high); then the 30-day suppression is applied to the I-D list itself.

## Split and keep rule (fixed)
- Per signal, eligible events (valid prices, matured, after the overlap rule) sorted by filing date, ticker. DEVELOP = filing dates before the date of
  the event at index round(0.6 N) (a filing date never straddles); UNSEEN = the rest (the last ~40%). No parameter was tuned on either part.
- Statistic: mean net excess per event (21d). Inference on UNSEEN: month-block bootstrap = `predict.boot_idx` stationary bootstrap over calendar months of
  entry (all months between the first and last unseen entry, months without events count with zero events), mean block 3, 2000 draws, seed 11,
  statistic = sum of net excess / number of events. CI 98.75% = percentiles 0.625 and 99.375. One-sided p = (1 + #{draws with mean* - mean >= mean}) / 2001
  (centered, as `predict.boot_compare`).
- Annualised excess (pt/yr): chronological simulation of an equal-weight basket of at most 20 simultaneously open positions, each worth 1/20 of
  capital; an event is taken if fewer than 20 positions are open at its entry (events in entry-date, ticker order; a position closing at an open is
  free for an entry at the same open); idle capital earns SPY (zero excess). Annual excess = (sum of net excess of the taken UNSEEN events / 20) /
  years, years = (last exit date - first entry date of the taken unseen events) / 365.25. (= mean net excess per event x taken events per year / 20.)
- KEEP requires ALL of: (1) >= 100 UNSEEN events; (2) UNSEEN mean net excess > 0; (3) the 98.75% bootstrap CI lower bound > 0; (4) DEVELOP mean net
  excess > 0 (sign agrees); (5) annualised excess >= +1.0 pt/yr. Otherwise the verdict is NO-EDGE OOS.
- Each of the 4 signals records one trial in the shared trials ledger (`$MT_DATA/trials.jsonl`, signal I-A..I-D). Reported but not deciding:
  gross excess, 63-day, vs equal-weight basket, by cost bucket, per-year means, events per year, develop results.

## Not done / limits (stated up front)
No point-in-time index membership, no delisted names, no point-in-time market cap, intraday filing time unknown (hence the next-day open entry),
NONDERIV_HOLDING table not used (holdings are read from the transaction line), derivative table not read, 2026q2 onward insider data not published
yet (events end 2026-03-31). A result of "no edge" is a valid result.
