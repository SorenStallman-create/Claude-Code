# Data hunt pre-registration (written 2026-12-05 BEFORE any candidate was run)

Goal: better inputs for the 21-trading-day volatility/tail forecast (predict-v3, "v1" = EWMA 0.94 + 1y realized, 50/50 in variance, filtered
historical simulation). Direction is not a goal. HAR, VIX-blend on index ETFs, scale calibration, GPD tails are already rejected and are not rerun.
Only connectivity/format checks were done before this file was written; no forecast, skill or coverage number has been looked at.

## Setup (fixed)
- Universe (25): AAPL MSFT NVDA AMZN GOOGL META JPM BAC XOM CVX JNJ PFE UNH PG KO WMT HD CAT BA DIS INTC CSCO PEP MRK TXN.
  Symbols lacking data for the full window are dropped and listed (not replaced).
- Prices: Yahoo daily via `mt.predict.load_series` (adj close for returns, as v1). h = 21.
- Reference: v1 variance `blend2 = 0.5*EWMA + 0.5*realized_1y` (identical to `predict.fhs_prepare(d,h,"blend")`).
- Origins: month-end bars with date >= 2017-01-01 and target realized, common to all candidates and the reference.
  Develop = first 60% of origins, UNSEEN = last 40% (by date). Pooled over symbols.
- Candidate model (all three, same machinery): ratio target `y = RVnext/blend2 - 1`, where RVnext = mean r^2 over the next h bars.
  Per-symbol expanding OLS on DAILY origins s <= t-h (target realized by t), >= 500 fitted origins, features known at close of s.
  Prediction `p` clipped to [-0.5, 2.0]; forecast variance = blend2*(1+p). Before enough fit data -> v1 (ratio 0).
  Then the SAME filtered historical simulation as v1 (`predict.forecast_at`, method vol=blend, cal off, empirical tails) with the candidate
  sigma used for standardizing every past window and for today's scale.
- Metrics (unseen, pooled over symbols, per origin-month averaged across symbols, paired block bootstrap of origin months, block 3, 2000
  draws, 95% CI): QLIKE skill = 1 - mean QLIKE(candidate)/mean QLIKE(v1), QLIKE on daily vol vs realized next-h vol (as predict.evaluate).
  Coverage_90 = pooled share of outcomes inside candidate p05-p95.

## Candidates (max 3; each recorded as one trial in $MT_DATA/trials.jsonl; family of 3, Bonferroni alpha = 0.05/3 = 0.0167 -> the
bootstrap CI used for "kept" is the 98.33% one, i.e. percentiles 0.83 / 99.17)
(a) Earnings flag. Event dates = SEC EDGAR 8-K filings with Item 2.02 (submissions API incl. older pages). NO LEAK: the expected next date at
    origin s is (the 2.02 filing date ~1 year earlier, same quarter, +364 days), using only filings dated <= s; if absent, last filing + 91 days.
    Feature: `F = 1` if the expected date falls in (s, s+h bars]; X = [1, F]. (An "oracle actual date" diagnostic may be shown, labelled as not
    tradable, and not counted as a candidate.)
(b) FINRA daily short-volume ratio (CNMS files, ShortVolume/TotalVolume per symbol, file for date d is public after close of d; we use it
    with a 1-trading-day lag to be safe). Feature: x = mean ratio last 21 days - mean ratio last 126 days. X = [1, x]. Data from 2014.
(c) Market vol term for single stocks. Feature A = log(VIX_close_s^2/252 / blend2_s), feature B = log(SPY 22d realized var / blend2_s).
    VIX/SPY same-date close (same convention as predict iv_aligned). X = [1, A, B].

## Keep rule (all required)
1. unseen pooled QLIKE skill CI (98.33%) lower bound > 0; 2. develop pooled QLIKE skill > 0 (no sign flip);
3. unseen pooled coverage_90 of candidate within 90 +/- 3 (v1 is expected to be ~86-88: reported alongside);
4. unseen pooled pinball skill vs v1 >= 0.
If none passes: v1 stays; results published as negative. No re-specification after seeing results.

## AMENDMENT 1 (2026-12-05, still before any candidate result was seen; found by a format/availability probe only)
FINRA's public CDN serves daily short-volume files only from 2019-01 (2018 and earlier return 403). With >= 500 fit origins per symbol (b) cannot
predict before ~2021-09. Therefore the PRIMARY origin set for the keep rule, for all three candidates, is month-ends >= 2022-01-01 (develop = first
60%, unseen = last 40%, so the unseen part is only ~2-3 years: power is low and this is stated up front). For (a) and (c) a SUPPLEMENTARY run on
month-ends >= 2017-01-01 is reported but does not decide the keep rule. Everything else unchanged.
