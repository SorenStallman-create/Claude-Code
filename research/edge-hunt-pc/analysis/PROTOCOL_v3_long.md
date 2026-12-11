# PEAD / SUE protocol v3 (long history): AMENDMENT to c_sue2/PROTOCOL_v2.md

Written before any DEV, VAL or SPENT return was computed on the PC price files. Locked by sha256
(computed by the RC session and logged before the run; see section 14).
Parent: c_sue2/PROTOCOL_v2.md, sha256 6d9460598323d8eba0eda82e24c0cad95ccdfc0d20b5f209cf19688b8ffab665.
Everything in v2 applies unless this file says [v3 change] or [v3 addition].
Code: sue_study_long.py, a re-pointed copy of c_sue2/code/backtest_v2.py
(parent sha256 b2e95844f40bda73ed6a2282ba77b0308785668c6f2622c4e9c1438bb5515089).
Inputs on the PC: events_sue_xbrl.csv (sha256 7ce4d2d18ff63586a1a2c8e59819d481b30ba5f3c1037a58329b16e568c0a674)
and universe_1500.json (sha256 a7a2fbb7dde916ae28b64c423a03fdb79a5dfb731b51bd5040378ab9040d98d2).

## 0. Why an amendment, and what is not fresh [v3 change]
- The v2 price cache (api.nasdaq.com) starts 2016-12-12, so DEV windows before 2017 cannot be run on it.
  The PC fetch (mosaic_pc_fetch.py) downloads Yahoo daily bars from 2005 for the same 1,500 names plus SPY
  and QQQ. Using those files adds 2011-2016 as new DEV history.
- Disclosure: v3 is NOT a fresh holdout. v2 already ran day0 in 2017-2019 (as its DEV) and 2020-2022 (as its VAL;
  result NONE, t 0.05 to 0.75). The v3 windows below re-use those years:
  2017-2018 (v3 DEV), 2019 (v3 VAL, seen in v2 DEV) and 2020-2022 (v3 VAL, seen in v2 VAL).
  Only 2011-2016 is new in this amendment. The v3 VAL result is therefore a re-look, and it is labelled that way
  in FINDINGS.md. Its trials count toward N (section 10).
- The brief named DEV as "2011-2016+2017-19". This file uses the single explicit window 2011-2018 (section 1).

## 1. Periods [v3 change]
- DEV: day0 in 2011-01-01 .. 2018-12-31. One pre-registered run.
- VAL: day0 in 2019-01-01 .. 2022-12-31. One run; a re-look (section 0).
- SPENT/EXTRA: day0 in 2023-01-01 .. 2026-12-10. Labelled "SPENT EXTRA, not validation".
- The cut (section 4) needs 100 events in the prior 365 days. Events begin 2010-10-28, so the first cut exists in
  mid-2011 and DEV effectively starts then. Events before 2011 are used only inside the cut.

## 2. Universe and events (unchanged, one known defect kept as in v2)
- universe_1500.json (current listings; 500 micro/small, 400 small-mid, 600 mid/large by mcap_now) and
  events_sue_xbrl.csv as in v2 section 2. Survivorship bias stays (sections 6 and 13).
- Events with blank shares_out are dropped (count reported). Blank SUE rows are dropped (count reported; none expected).
- Known defect, kept and disclosed [decision recorded here]: 504 (symbol, day0) keys carry 765 rows with a different
  period_end but the same filing day. v2 counted each row as an event. v3 also keeps every row (no dedupe), so the
  locked result is the v2 event definition. The number of trades that share (symbol, day0) is reported as
  dup_sym_day0 in every cell. A dedupe rule would be a new amendment and must be locked before any run.

## 3. Prices [v3 change]
- Source: out\prices\<TICKER>.csv written by mosaic_pc_fetch.py (Yahoo daily chart data, from 2005), for every event
  symbol plus SPY and QQQ. Columns used: date, open, high, low, close, volume. adjclose is not used for returns
  (price returns, as v2 section 14).
- Each series is indexed by its own bars (trading-day index). No calendar fill. Rows dated after 2026-12-10 are
  dropped (this removes a partial bar for 2026-12-11 if present). If a date repeats, the last row is kept.
- Non-positive or missing open, high, low or close is set to NaN first (v2 section 3).
- Glitch rule: as v2 section 3, unchanged.
- 3b [v3 addition, data QC]: bar t is a split-mismatch bar if |close_t/close_(t-1) - 1| > 0.40 AND
  |adjclose_t/adjclose_(t-1) - 1| < 0.10 (a price jump that the adjusted series does not show, i.e. an unadjusted split).
  A trade whose hold contains a flagged bar is dropped and counted as split_mismatch_H{H}. The hold is bars E+1..X,
  or E+1..last bar for a penalised exit. The count is expected to be zero if the Yahoo OHLC is split-adjusted, and
  it is reported either way. Without this rule an unadjusted split would produce a false -75% return.

## 4. Signal and entry (unchanged)
- Cut: P90 (numpy linear) of SUE over ALL events (all strata, with or without prices) with day0 in
  [day0 - 365 days, day0 - 1 day]. At least 100 such events, else the event is skipped (count reported).
- Top decile: SUE >= cut.
- i0 = last bar with date <= day0. Entry E = bar i0+1 (open). Need i0 >= 3 and E must exist.
- PIT price floor: open(E) >= $2.00, else dropped and counted.
- Confirmation (confirm=on): CAR(-2,0) = close(i0)/close(i0-3) - 1 > 0. A NaN close means not confirmed.
- Holds H in {5, 20, 40}. Exit bar X = E + H - 1 (bars of the same series), price = close(X). If close(X) is NaN the
  trade is dropped (count).

## 5. Strata (unchanged)
- PIT mcap = shares_out x open(E). micro_small if < $300M. Only micro_small is tested.

## 6. Survivorship penalty (unchanged, v2 section 6)
- Terminal name: last bar date < 2026-12-10. If X lies beyond a terminal name's last bar, the exit price is the last
  valid close x 0.70, X := last bar, flagged "penalised". Entries after a name's last bar are dropped (count).
  Names with no price file are counted and excluded.

## 7. Costs and tax (unchanged)
- Net = gross - 0.0032 (30 bp round trip + 2 bp slippage). Benchmarks carry no cost.
- After-tax = net - 0.2975 x max(net, 0). No loss offset.

## 8. Benchmarks and statistics (unchanged)
- Per-trade excess = net - bench, bench = close(X)/open(E) - 1 for SPY and for QQQ (bench bar on or before each date).
- t-stat is month-clustered: group trades by calendar month of day0; t = mean(monthly means) / (sd(monthly means)/sqrt(M)).
- Reported per cell and window: n, M, mean gross, mean net, mean after-tax, hit rate (net > 0), mean excess vs SPY and
  QQQ with t, max drawdown of the monthly-mean cohort series, penalised count, dup_sym_day0 count, median ADV.

## 9. Account view (unchanged, v2 section 9)
- $20,000 account, 10 slots of $2,000. Trades in order of E, ties by SUE descending then symbol. Duplicate symbol
  check first, then capacity. X < E frees a slot. Rejections counted by reason.
- W_years = (max X - min E)/365.25 over accepted trades. Weekly $ = annual $ / 52.18. Annual % = annual $ / 20,000.
- Benchmarks over the same window (close at max X / open at min E - 1)/W_years. Account alpha = strategy annual % -
  max(SPY, QQQ) annual %. Target +5.0 pt/yr.

## 10. Trials [v3 change]
- Prior: N_prior = 30 (v1 24 cells + v2 6 cells), as v2 section 10.
- v3: the same six micro_small cells (H in {5, 20, 40} x confirm off/on) are re-run on the v3 windows. Each re-run
  is counted as a new trial. N_total = 30 + 6 = 36. The count continues from 30; it does not reset.
- Bar for any single cell: two-sided Bonferroni, t* = inv_cdf(1 - 0.05/(2 x 36)) = 3.197 (sue_study_long.py computes it).
- Not trials: the v1check join check (section 12) and the change of price source (Nasdaq cache to Yahoo PC files),
  which is a data change disclosed in section 0. Any other variant run in this work must be logged in FINDINGS.md
  and increases N.

## 11. Verdict rules (v2 section 11, unchanged rules; t* from section 10)
- Primary cells: micro_small, H = 20, confirm off and on. H = 5 and H = 40 are reported and do not decide the verdict.
- EDGE: for a primary cell, ALL of:
  (a) VAL account alpha vs the better benchmark >= +5.0 pt/yr, after costs, pre-tax;
  (b) VAL month-clustered t of per-trade excess >= t* (3.197) vs BOTH SPY and QQQ;
  (c) DEV mean per-trade excess > 0 vs BOTH SPY and QQQ (same cell);
  (d) SPENT/EXTRA account alpha vs the better benchmark >= 0 (extra look only).
- LEAD: for a primary cell, DEV or VAL has mean net excess > 0 vs BOTH benchmarks with t >= 2 vs BOTH, and EDGE is not met.
- NONE: otherwise.
- The verdict is decided once, on this VAL run. No re-cut, no re-tune, no new cell after the lock.
- Reading rule: because VAL is a re-look (section 0), an EDGE or LEAD here is recorded in FINDINGS.md as
  "VAL re-look", not as a fresh validation.

## 12. Pipeline reproduction check (not a trial)
- Mode v1check: the v1 path (calendar-month cut, day0 >= 2024-01-02, no glitch rule, no penalty, no PIT price floor),
  micro_small H = 20, confirm off.
- On the Nasdaq cache, v1 gave n = 253, mean net 6.36%, SPY alpha t = 2.30, QQQ alpha t = 2.09. The PC Yahoo files
  may give different numbers. Any difference is reported and is not tuned away. This is a join and index check only.

## 13. Known limits (stated in advance)
- Current listings only (universe_1500, 2026-12). Delisted and acquired names are missing. Upward bias, most in
  micro_small. The section 6 penalty is the only correction.
- Price returns only. Dividends are excluded for strategy and benchmarks (small upward bias on alpha vs SPY, about
  1.3 pt/yr of SPY yield at full deployment).
- Entry is the open of the first bar after the 10-Q/10-K filing date, as in v1 and v2. The v2 section 13 timing
  check is not repeated here.
- Section 0 re-use of 2017-2022 data.
- Section 2 duplicate (symbol, day0) rows.

## 14. Lock and run order
- Before any run, the RC session computes and logs the sha256 of this file (PROTOCOL_v3_long.md) and of
  sue_study_long.py in the LOCKLOG, together with the input hashes in the header.
- Run: python sue_study_long.py --root "<Desktop>\mosaic_fetch" --events "<path>\events_sue_xbrl.csv"
  Output: out\analysis_sue_v3\v3_results.json and v3_trades.csv. The join check is run with --mode v1check.
- Any change to a rule after this lock needs a new amendment file and a new lock before the run.
