"""Trade check: a pre-trade checklist for an order the user places by hand. Never trades.

check() is pure: every input is an argument, nothing is fetched. Rules come from the user's own plan:
  - after-tax estimate for a +10% gain, Virginia + federal: short-term (held <= 365 days) 29.75%, long-term 20.75% (same as lab.py)
  - 1%-loss rule: shares x price x stop_pct should not lose more than 1% of the account; max shares = 1% / (price x stop)
  - concentration: one conviction bet <= 10% of the account, all conviction bets together <= 10%; core index names exempt
  - leverage: leveraged ETFs are flagged; gross exposure (multiplier-weighted) capped at 1.5x
Output is always a dict; bad inputs become FAIL checks instead of exceptions.
"""
import math
import re

TAX_ST, TAX_LT = 0.2975, 0.2075
LT_DAYS = 365                       # long-term once held MORE than 365 days (lab.py rule)
GAIN_TEST = 10.0                    # % gain used for the after-tax estimate
RISK_PCT = 1.0                      # % of account that a stop-out may cost
DEFAULT_STOP = 8.0                  # % stop used when none is given
BET_CAP = 10.0                      # % of account: one conviction bet, and all conviction bets together
GROSS_CAP = 150.0                   # % of account: multiplier-weighted gross exposure
CORE = frozenset({"QQQ", "SPY", "VOO", "QQQM"})
LEV = {"QLD": 2, "SSO": 2, "UWM": 2, "SDS": 2, "TQQQ": 3, "UPRO": 3, "SPXL": 3, "SOXL": 3, "TECL": 3, "UDOW": 3, "TNA": 3, "FAS": 3,
       "SQQQ": 3, "SPXU": 3}          # |multiplier|; inverse funds are leveraged too
SIGN = {"PASS": "✓", "WARN": "!", "FAIL": "✗"}
_SYM = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
_RANK = {"PASS": 0, "WARN": 1, "FAIL": 2}


def _num(x):
    if isinstance(x, bool) or x is None or x == "":
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _int(x):
    v = _num(x)
    return None if v is None or v != int(v) else int(v)


def _symbol(s):
    t = str(s or "").strip().upper()
    return t if _SYM.match(t) else None


def resolve_account(param, holdings_account):
    """Account size: the holdings file when it has one, else the parameter. -> (usd or None, source)."""
    h = _num(holdings_account)
    if h and h > 0:
        return h, "holdings"
    p = _num(param)
    if p and p > 0:
        return p, "param"
    return None, None


def check(symbol, shares, price, hold_days, account_usd, holdings, stop_pct=None):
    """Run the checklist for buying `shares` of `symbol` at `price`.

    hold_days: days already held (0 for a new buy); None means unknown (treated as short-term, with a WARN).
    account_usd: total account value in USD (None when unknown).
    holdings: current positions as [{"symbol": str, "value": usd}]; [] when none held, None when unknown (no holdings file).
    stop_pct: planned stop-loss as a percent of price (8 means 8%); default 8.
    """
    checks = []

    def add(cid, label, status, detail):
        checks.append({"id": cid, "label": label, "status": status, "sign": SIGN[status], "detail": detail})

    sym, sh, px = _symbol(symbol), _num(shares), _num(price)
    acct = _num(account_usd)
    acct = acct if acct and acct > 0 else None
    hd = _int(hold_days)
    hold_bad = hold_days not in (None, "") and (hd is None or hd < 0)
    stop_given = stop_pct not in (None, "")
    stop = _num(stop_pct) if stop_given else DEFAULT_STOP
    stop_bad = stop is None or stop <= 0 or stop >= 100
    held, unpriced = [], []
    for h in holdings or []:
        s = _symbol(h.get("symbol")) if isinstance(h, dict) else None
        v = _num(h.get("value")) if isinstance(h, dict) else None
        if s and v is not None:
            held.append((s, v))
        elif s:
            unpriced.append(s)

    out = {"symbol": sym, "shares": sh, "price": px, "hold_days": hd, "account_usd": acct, "stop_pct": None if stop_bad else stop,
           "stop_source": "param" if stop_given else "default", "position_usd": None, "pct_of_account": None,
           "after_tax": None, "size": None, "concentration": None, "leverage": None, "checks": checks, "overall": None,
           "warnings": [], "rules": {"gain_test_pct": GAIN_TEST, "tax_short": TAX_ST, "tax_long": TAX_LT, "risk_pct": RISK_PCT,
                                     "bet_cap_pct": BET_CAP, "gross_cap_pct": GROSS_CAP, "core": sorted(CORE)}}

    # ---- inputs
    if sym is None:
        add("symbol", "Symbol", "FAIL", "not a valid ticker (letters, digits, dot or dash, up to 10 characters)")
    else:
        add("symbol", "Symbol", "PASS", sym)
    if sh is None or sh <= 0:
        add("shares", "Shares", "FAIL", "must be greater than 0" if sh is not None else "missing or not a number")
    else:
        add("shares", "Shares", "PASS", f"{sh:g}")
    if px is None or px <= 0:
        add("price", "Price", "FAIL", "missing or not positive: position checks skipped")
    else:
        add("price", "Price", "PASS", f"${px:,.2f}")
    if hold_bad:
        add("hold", "Hold days", "FAIL", "must be a whole number of days, 0 or more")
    if stop_bad:
        add("stop", "Stop", "FAIL", "must be above 0 and below 100 (percent)")
    if acct is None:
        add("account", "Account size", "WARN", "unknown: no holdings file and no account value given, so % checks are skipped")
        out["warnings"].append("account size unknown")

    if sym is None or sh is None or sh <= 0 or px is None or px <= 0 or stop_bad:
        out["overall"] = _overall(checks)
        return out

    # ---- position and tax (a product that underflows to 0 or overflows to inf cannot be sized or shown)
    pos = sh * px
    per_share = px * stop / 100
    ok = pos > 0 and per_share > 0 and math.isfinite(pos) and math.isfinite(per_share)
    if ok and acct:
        ok = math.isfinite(pos / acct * 100) and math.isfinite(acct * RISK_PCT / 100 / per_share)
    if not ok:
        add("size", "Position size", "FAIL", "shares x price is out of range: cannot size this order")
        out["overall"] = _overall(checks)
        return out
    out["position_usd"] = round(pos, 2)
    out["pct_of_account"] = round(pos / acct * 100, 2) if acct else None
    if hd is None:
        term, days_lt = "short", None
        out["warnings"].append("hold days unknown: short-term tax rate assumed")
    else:
        term = "long" if hd > LT_DAYS else "short"
        days_lt = 0 if term == "long" else LT_DAYS + 1 - hd
    rate = TAX_LT if term == "long" else TAX_ST
    gain = pos * GAIN_TEST / 100
    tax = gain * rate
    net = gain - tax
    out["after_tax"] = {"gain_usd": round(gain, 2), "rate": rate, "term": term, "tax_usd": round(tax, 2), "net_usd": round(net, 2),
                        "net_pct": round(net / pos * 100, 2), "days_to_long_term": days_lt,
                        "net_pct_of_account": round(net / acct * 100, 2) if acct else None}
    if term == "long":
        add("tax", "After tax (+10%)", "PASS", f"long-term {TAX_LT * 100:.2f}%: net +{out['after_tax']['net_pct']:.2f}% of position")
    else:
        add("tax", "After tax (+10%)", "WARN",
            f"short-term {TAX_ST * 100:.2f}%: net +{out['after_tax']['net_pct']:.2f}% of position; "
            + (f"{days_lt} days to long-term ({TAX_LT * 100:.2f}%)" if days_lt is not None else "hold days unknown"))

    # ---- 1%-loss sizing: the stop-out loss must fit the budget; the whole-share max is shown for reference
    budget = acct * RISK_PCT / 100 if acct else None
    if acct:
        max_sh = math.floor(budget / per_share + 1e-9)
        loss = sh * per_share
        out["size"] = {"max_shares": max_sh, "risk_budget_usd": round(budget, 2), "loss_at_stop_usd": round(loss, 2),
                       "loss_pct_of_account": round(loss / acct * 100, 3), "stop_pct": stop}
        verdict = "PASS" if loss <= budget * (1 + 1e-9) else "FAIL"
        add("size", "1% loss rule", verdict, f"{sh:g} sh loses ${loss:,.0f} ({loss / acct * 100:.2f}% of account) at -{stop:g}% stop; whole-share max {max_sh}")
    else:
        add("size", "1% loss rule", "WARN", "needs an account size")

    # ---- concentration (existing positions count only when the holdings are known and every line is priced)
    if holdings is None:
        add("held", "Holdings", "WARN", "unknown (no holdings file, or it could not be read): existing positions are not counted")
    elif unpriced:
        add("held", "Holdings", "WARN", "no price for " + ", ".join(sorted(set(unpriced))) + ": left out of the caps")
    core = sym in CORE
    same_before = sum(v for s, v in held if s == sym)
    nc_before = sum(v for s, v in held if s not in CORE)
    nc_after = nc_before + (0 if core else pos)
    if acct:
        single = (same_before + pos) / acct * 100
        total = nc_after / acct * 100
        out["concentration"] = {"core_exempt": core, "single_pct": round(single, 2), "conviction_total_pct": round(total, 2),
                                "held_before_usd": round(same_before, 2), "conviction_before_usd": round(nc_before, 2)}
        if core:
            add("single", "Single bet <= 10%", "PASS", f"{sym} is a core index: exempt")
        elif single <= BET_CAP:
            add("single", "Single bet <= 10%", "PASS", f"{single:.2f}% of account after this buy")
        else:
            add("single", "Single bet <= 10%", "FAIL", f"{single:.2f}% of account after this buy (cap {BET_CAP:g}%)")
        if total <= BET_CAP:
            add("total", "Conviction bets <= 10%", "PASS", f"{total:.2f}% of account in non-index names after this buy")
        else:
            add("total", "Conviction bets <= 10%", "FAIL", f"{total:.2f}% of account in non-index names after this buy (cap {BET_CAP:g}%)")
    else:
        add("single", "Single bet <= 10%", "WARN", "needs an account size")
        add("total", "Conviction bets <= 10%", "WARN", "needs an account size")

    # ---- leverage
    mult = LEV.get(sym, 1)
    lev_held = sorted({s for s, _ in held if LEV.get(s, 1) > 1})
    gross = sum(abs(v) * LEV.get(s, 1) for s, v in held) + pos * mult
    if acct:
        gross_pct = gross / acct * 100
        out["leverage"] = {"multiplier": mult, "gross_pct": round(gross_pct, 2), "held_leveraged": lev_held}
        if gross_pct <= GROSS_CAP:
            gross_st, gross_detail = "PASS", f"{gross_pct / 100:.2f}x gross of {GROSS_CAP / 100:.1f}x cap"
        else:
            gross_st, gross_detail = "FAIL", f"{gross_pct / 100:.2f}x gross exceeds the {GROSS_CAP / 100:.1f}x cap"
        add("gross", "Gross exposure <= 1.5x", gross_st, gross_detail)
    else:
        add("gross", "Gross exposure <= 1.5x", "WARN", "needs an account size")
    if mult > 1:
        add("lev", "Leverage flag", "WARN", f"{sym} is a {mult}x leveraged fund: it moves {mult}x the index")
    elif lev_held:
        add("lev", "Leverage flag", "WARN", "already holds leveraged " + ", ".join(lev_held))
    else:
        add("lev", "Leverage flag", "PASS", "no leveraged fund involved")

    out["overall"] = _overall(checks)
    return out


def _overall(checks):
    worst = max((_RANK[c["status"]] for c in checks), default=0)
    return {0: "PASS", 1: "WARN", 2: "FAIL"}[worst]
