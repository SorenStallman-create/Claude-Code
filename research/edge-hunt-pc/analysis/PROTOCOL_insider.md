# PROTOCOL: insider cluster buys (angle A), pre-registered 2026-12-11

Written before any return was computed. No return-based look has been taken. Trial count N = 0.

## 1. Question
Do stocks with a cluster of insider open-market purchases show excess returns over the next 1-4 weeks, net of costs, relative to a size-matched benchmark and to SPY/QQQ?

## 2. Data (point-in-time)
- Universe and filings: SEC Form 4 filings (form type "4" only; "4/A" amendments ignored), enumerated by filing date from EFTS (efts.sec.gov search-index, one query per calendar day). Filing date (file_date) is used as the acceptance date. For Section 16 forms it is the same day when accepted before the 22:00 ET cutoff, otherwise the next business day.
- Transactions: non-derivative table only, transactionCode = "P" and transactionAcquiredDisposedCode = "A". Derivative-table purchases are excluded.
- Insider identity: the set of reporting-owner CIKs on the filing (sorted, joined). Joint filings count as one insider group.
- Ticker: issuerTradingSymbol as printed on the filing, used only to map to prices.
- Prices: daily OHLC from a free source (see FINDINGS for what is reachable). Delisted names must be included when available. Missing prices mean the event is dropped and counted in the report.
- Size: market cap at entry = entry-day open x shares outstanding (dei:EntityCommonStockSharesOutstanding, latest 10-Q/10-K cover filed before entry, from data.sec.gov companyfacts). Buckets: micro < $300M; small $300M-$2B; mid $2B-$10B; large > $10B.

## 3. Signal (cluster)
- Let a buy be one P transaction by one insider group, with transaction date t and filing date f.
- Cluster trigger on day D (= filing date of the filing that makes the condition true): at least 3 distinct insider groups have a buy with transaction date in [D-13 calendar days, D] AND each of those buys was filed on or before D.
- One event per issuer per 60 calendar days (a later trigger inside 60 days is dropped).
- Size filter: sum of (shares x price) across the cluster's buys >= $100,000.
- Price filter: price on the trigger day >= $2.00.

## 4. Trade
- Entry: open of the first trading day strictly after D (the "next open after acceptance" rule).
- Exit: close after H trading days. Primary H = 20 (4 weeks). Secondary H = 5 and H = 10, reported but not used to pick the winner.
- Position size: $20,000 notional per event, long only, no leverage, no shorts.
- Costs: 10 bp round trip for large and mid; 30 bp round trip for micro and small; plus 1 bp per side slippage. Costs are deducted once per trade.
- Tax: 29.75% on positive net gains (short-term). Losses are not carried. Report pre-tax and after-tax.

## 5. Benchmarks
- B1 (primary, same-size): equal-weighted mean return of all listed common stocks in the same size bucket over the same entry and exit dates. Stocks with no price on those dates are dropped.
- B2: SPY and QQQ returns over the same window.
- Excess return = trade net return minus B1 (primary). Alpha vs SPY and QQQ is reported as annualized excess over the same windows.
- "Better of QQQ/SPY" for the bar = whichever has the higher total return over the period.

## 6. Splits
- DEV: 2009-01-01 to 2018-12-31. Used for design checks.
- VAL: 2019-01-01 to 2022-12-31. One look only.
- 2023-2026: spent. Not used for the verdict. May be shown as an extra look, labelled "SPENT, extra look".

## 7. Statistics reported (each split)
- N events, N trades after drops, mean net return per trade (pre- and after-tax), mean $ per trade on $20k, average trades per week.
- Average weekly $ per $20k (total net $ / weeks in split).
- Annualized excess return (pct per year) vs max(SPY, QQQ) and vs B1, net of costs.
- t-stat of per-trade excess return vs B1 (mean / (sd / sqrt n)), with one event per issuer per 60 days.
- Hit rate (fraction of trades with positive net return).
- Max drawdown of the equal-weighted running portfolio, sequential by exit date.
- Capacity note: median dollar volume of traded names vs $20k.

## 8. Bar and verdict (fixed now, not loosened)
- Target: net-of-cost excess return >= +5 percentage points per year over max(SPY, QQQ), pre-tax.
- EDGE: the target is met in DEV and in VAL (primary H = 20), the VAL t-stat vs B1 >= 2.0, and the H = 5 and H = 10 VAL excess returns have the same sign as H = 20. The after-tax figure is reported beside it.
- LEAD: the target is met in one of DEV or VAL, or the VAL t-stat is between 1.5 and 2.0.
- NONE: everything else. Also NONE if the trial count N makes the VAL result insignificant after Bonferroni (threshold 0.05 / N).
- Verdict "NOT TESTED" applies when prices are missing; it is not a NONE.

## 9. Trial count
Each variant evaluated on returns increments N: the 3 horizons, the 10b5-1 sensitivity (plan-footnoted buys excluded), and any change to the cluster threshold (3 buyers), window (14 days), or size filter ($100k). This protocol defines: H in {5, 10, 20}; 10b5-1 sensitivity; and the single threshold set above. N is recorded in FINDINGS.md at the end.

## 10. Known limits
- Form 4 dates are filing dates, not the minute of acceptance. The rule above is conservative to one trading day.
- Nasdaq insider-trades and historical pages show recent activity only and are not a substitute for this dataset.
- Shares outstanding from companyfacts is missing for many small issuers. Those events fall to "size unknown" and are reported separately, not assigned to a bucket.
