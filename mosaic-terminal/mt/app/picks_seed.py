"""Last-resort embedded copy of the current picks batch (same rows as data/picks.csv), so a missing data folder never yields an empty Picks view."""
SEED_CSV = """pick_date,ticker,why
2026-12-11,MU,"Earnings confirmed Dec 17 inside the window; 4 straight non-GAAP beats (last +5.0%); -41% off high so expectations reset; Dec 10 selloff had no company-specific bad news. Risk: binary on earnings, insiders only selling (10b5-1)."
2026-12-11,AMAT,"Fell -8.9% Dec 10 on sector WFE-peak note (Needham), no company-specific negative; 4 straight beats (last +2.6%); consensus next qtr EPS 4.37; -59% off high. Bet: sector-wide panic overshoots, rebounds in 1-2 wks. Risk: WFE peak thesis is real."
2026-12-11,KLAC,"Same WFE-note panic (-5.1% Dec 10, -55% off high); 4 straight beats (last +3.6%); brokers avg Buy. Risk: CEO 10b5-1 sales, cycle-peak worry."
2026-12-11,MSFT,"Quality ballast: 4 straight beats (avg ~6.5%), -21% off high, lower beta than semis. Risk: heavy exec selling, hyperscaler multiple compression."
2026-12-11,AAPL,"Ballast: 4 straight beats (+5.8% last), only -4.8% off high so the safest of the five in a continued selloff. Risk: no catalyst in window, COO/director sales not under 10b5-1."
"""
