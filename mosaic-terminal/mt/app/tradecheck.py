"""Trade check: a pre-trade checklist for an order the user places by hand. Never trades.

check() is pure: every input is an argument, nothing is fetched (trade_date defaults to today). Rules come from the user's own plan:
  - after-tax estimate for a +10% gain, Virginia + federal: short-term 29.75%, long-term 20.75% (same as lab.py).
    Long-term once held MORE than one year: from entry_date by calendar arithmetic (leap years included); from hold_days alone, more than 365 days.
  - 1%-loss rule: shares x price x stop_pct should not lose more than 1% of the account; max shares = 1% / (price x stop)
  - concentration: one conviction bet <= 10% of the account, all conviction bets together <= 10%. Core index names (SPY, VOO, QQQM)
    and the S1 sleeve (QQQ, QLD: the symbols of the built-in S1 default) are not conviction bets; the S1 sleeve gets its own line.
  - leverage: leveraged ETFs are flagged; gross exposure (multiplier-weighted) capped at 1.5x
  - wash sale (IRS Pub 550): selling at a loss WARNs; buying a symbol that had a loss sale within 30 days (recent_sales) WARNs.
Output is always a dict; bad inputs become FAIL checks instead of exceptions.
"""
import math
import re
from datetime import date, timedelta

TAX_ST, TAX_LT = 0.2975, 0.2075
LT_DAYS = 365                       # hold_days only: long-term once held MORE than 365 days (lab.py rule)
GAIN_TEST = 10.0                    # % gain used for the after-tax estimate
RISK_PCT = 1.0                      # % of account that a stop-out may cost
DEFAULT_STOP = 8.0                  # % stop used when none is given
BET_CAP = 10.0                      # % of account: one conviction bet, and all conviction bets together
GROSS_CAP = 150.0                   # % of account: multiplier-weighted gross exposure
CORE = frozenset({"QQQ", "SPY", "VOO", "QQQM"})
S1_SYMS = frozenset({"QQQ", "QLD"})  # S1 sleeve = symbols of mt/positions.py S1_DEFAULT (a test keeps the two equal)
WASH_DAYS = 30
WASH_TEXT = ("Wash-sale: buying the same or substantially identical security within 30 days before or after the sale "
             "disallows the loss (IRS Pub 550)")
SIDES = ("buy", "sell")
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


def _date(x):
    if isinstance(x, date):
        return x
    if not isinstance(x, str) or not x.strip():
        return None
    try:
        return date.fromisoformat(x.strip())
    except ValueError:
        return None


def _anniversary(d):
    """Same calendar date one year later. Feb 29 goes to Mar 1, the later date, so the long-term test stays conservative."""
    try:
        return d.replace(year=d.year + 1)
    except ValueError:
        return date(d.year + 1, 3, 1)


def _bucket(sym):
    if sym in S1_SYMS:
        return "s1"
    return "core" if sym in CORE else "conviction"


def _recent(recent):
    """recent_sales -> ([(symbol, date, loss)], warnings). A loss is loss=true or loss_usd > 0."""
    if recent in (None, ""):
        return [], []
    if not isinstance(recent, list):
        return [], ["recent_sales must be a list of {symbol, date, loss}: ignored"]
    good, bad = [], 0
    for r in recent:
        s = _symbol(r.get("symbol")) if isinstance(r, dict) else None
        d = _date(r.get("date")) if isinstance(r, dict) else None
        if s is None or d is None:
            bad += 1
            continue
        loss = r.get("loss") in (True, "true", "yes", 1) or (_num(r.get("loss_usd")) or 0) > 0
        good.append((s, d, bool(loss)))
    warns = [f"{bad} recent_sales entr{'y' if bad == 1 else 'ies'} ignored: need symbol and date YYYY-MM-DD"] if bad else []
    return good, warns


def resolve_account(param, holdings_account):
    """Account size: the holdings file when it has one, else the parameter. -> (usd or None, source)."""
    h = _num(holdings_account)
    if h and h > 0:
        return h, "holdings"
    p = _num(param)
    if p and p > 0:
        return p, "param"
    return None, None


def check(symbol, shares, price, hold_days, account_usd, holdings, stop_pct=None, side="buy", entry_date=None, trade_date=None,
          cost_basis=None, recent_sales=None, s1_held_usd=None):
    """Run the checklist for an order of `shares` of `symbol` at `price`.

    side: "buy" (default) or "sell". A sell skips the sizing and bet caps (they are buy rules) and runs the wash-sale check.
    hold_days: days already held (0 for a new buy); None means unknown (treated as short-term, with a WARN).
    entry_date: acquisition date YYYY-MM-DD; when given, the holding period is date arithmetic to trade_date and hold_days is ignored.
    trade_date: date of the order, YYYY-MM-DD (default today).
    account_usd: total account value in USD (None when unknown).
    holdings: current positions as [{"symbol": str, "value": usd, "shares": n, "cost": usd}]; [] when none held, None when unknown.
    stop_pct: planned stop-loss as a percent of price (8 means 8%); default 8. Ignored for a sell.
    cost_basis: sell only, cost per share; when omitted, holdings cost / shares is used.
    recent_sales: [{"symbol", "date", "loss"}] earlier sales; a buy WARNs when a loss sale of the same symbol is within 30 days.
    s1_held_usd: current S1 sleeve value (QQQ + QLD) when known from the S1 default; else taken from holdings.
    """
    checks = []

    def add(cid, label, status, detail):
        checks.append({"id": cid, "label": label, "status": status, "sign": SIGN[status], "detail": detail})

    sym, sh, px = _symbol(symbol), _num(shares), _num(price)
    acct = _num(account_usd)
    acct = acct if acct and acct > 0 else None
    side_s = str(side if side not in (None, "") else "buy").strip().lower()
    side_ok = side_s in SIDES
    sell = side_s == "sell"
    td = _date(trade_date) if trade_date not in (None, "") else None
    trade_bad = trade_date not in (None, "") and td is None
    td = td or date.today()
    ed = _date(entry_date) if entry_date not in (None, "") else None
    entry_bad = entry_date not in (None, "") and (ed is None or ed > td)
    hd = _int(hold_days)
    hold_bad = hold_days not in (None, "") and (hd is None or hd < 0)
    stop_given = stop_pct not in (None, "")
    stop = _num(stop_pct) if stop_given else DEFAULT_STOP
    stop_bad = stop is None or stop <= 0 or stop >= 100
    stop_use = DEFAULT_STOP if stop_bad else stop
    held, unpriced, lots = [], [], {}
    for h in holdings or []:
        s = _symbol(h.get("symbol")) if isinstance(h, dict) else None
        v = _num(h.get("value")) if isinstance(h, dict) else None
        if s and v is not None:
            held.append((s, v))
        elif s:
            unpriced.append(s)
        if s and isinstance(h, dict):
            c, n = _num(h.get("cost")), _num(h.get("shares"))
            if c and n and c > 0 and n > 0:
                lots.setdefault(s, [0.0, 0.0])
                lots[s][0] += c
                lots[s][1] += n
    recent, recent_warn = _recent(recent_sales)

    out = {"symbol": sym, "side": side_s if side_ok else None, "shares": sh, "price": px, "hold_days": hd, "account_usd": acct,
           "entry_date": ed.isoformat() if ed else None, "trade_date": td.isoformat(),
           "stop_pct": None if stop_bad else stop, "stop_source": "param" if stop_given else "default", "position_usd": None,
           "pct_of_account": None, "after_tax": None, "size": None, "concentration": None, "leverage": None, "s1_sleeve": None,
           "wash_sale": None, "checks": checks, "overall": None, "warnings": list(recent_warn),
           "rules": {"gain_test_pct": GAIN_TEST, "tax_short": TAX_ST, "tax_long": TAX_LT, "risk_pct": RISK_PCT,
                     "bet_cap_pct": BET_CAP, "gross_cap_pct": GROSS_CAP, "core": sorted(CORE), "s1_syms": sorted(S1_SYMS),
                     "wash_days": WASH_DAYS}}

    # ---- inputs
    if not side_ok:
        add("side", "Side", "FAIL", "must be buy or sell")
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
    if trade_bad:
        add("date", "Trade date", "FAIL", "must be YYYY-MM-DD")
    if entry_bad:
        add("entry", "Entry date", "FAIL", "must be YYYY-MM-DD and not after the trade date" if ed is None or ed > td
            else "must be YYYY-MM-DD and not after the trade date")
    if hold_bad:
        add("hold", "Hold days", "FAIL", "must be a whole number of days, 0 or more")
    if stop_bad and not sell:
        add("stop", "Stop", "FAIL", "must be above 0 and below 100 (percent)")
    if acct is None:
        add("account", "Account size", "WARN", "unknown: no holdings file and no account value given, so % checks are skipped")
        out["warnings"].append("account size unknown")

    if sym is None or not side_ok or trade_bad or sh is None or sh <= 0 or px is None or px <= 0 or (stop_bad and not sell):
        out["overall"] = _overall(checks)
        return out

    # ---- position and holding period (a product that underflows to 0 or overflows to inf cannot be sized or shown)
    pos = sh * px
    per_share = px * stop_use / 100
    ok = pos > 0 and per_share > 0 and math.isfinite(pos) and math.isfinite(per_share)
    if ok and acct:
        ok = math.isfinite(pos / acct * 100) and math.isfinite(acct * RISK_PCT / 100 / per_share)
    if not ok:
        add("size", "Position size", "FAIL", "shares x price is out of range: cannot size this order")
        out["overall"] = _overall(checks)
        return out
    out["position_usd"] = round(pos, 2)
    out["pct_of_account"] = round(pos / acct * 100, 2) if acct else None
    if ed is not None and not entry_bad:
        hd = (td - ed).days
        anniv = _anniversary(ed)
        term = "long" if td > anniv else "short"
        days_lt = 0 if term == "long" else (anniv + timedelta(days=1) - td).days
        out["hold_days"] = hd
        if hold_days not in (None, "") and not hold_bad and _int(hold_days) != hd:
            out["warnings"].append(f"hold_days {_int(hold_days)} ignored: entry_date gives {hd} days")
    elif hd is None:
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
    if sell:
        if term == "long":
            add("tax", "Holding period", "PASS", f"long-term lot: {TAX_LT * 100:.2f}% on gains")
        else:
            add("tax", "Holding period", "WARN", f"short-term lot: {TAX_ST * 100:.2f}% on gains; "
                + (f"{days_lt} days to long-term ({TAX_LT * 100:.2f}%)" if days_lt is not None else "hold days unknown"))
    elif term == "long":
        add("tax", "After tax (+10%)", "PASS", f"long-term {TAX_LT * 100:.2f}%: net +{out['after_tax']['net_pct']:.2f}% of position")
    else:
        add("tax", "After tax (+10%)", "WARN",
            f"short-term {TAX_ST * 100:.2f}%: net +{out['after_tax']['net_pct']:.2f}% of position; "
            + (f"{days_lt} days to long-term ({TAX_LT * 100:.2f}%)" if days_lt is not None else "hold days unknown"))

    # ---- buy only: 1%-loss sizing (the stop-out loss must fit the budget; the whole-share max is shown for reference)
    budget = acct * RISK_PCT / 100 if acct else None
    if sell:
        out["size"] = None
    elif acct:
        max_sh = math.floor(budget / per_share + 1e-9)
        loss = sh * per_share
        out["size"] = {"max_shares": max_sh, "risk_budget_usd": round(budget, 2), "loss_at_stop_usd": round(loss, 2),
                       "loss_pct_of_account": round(loss / acct * 100, 3), "stop_pct": stop_use}
        verdict = "PASS" if loss <= budget * (1 + 1e-9) else "FAIL"
        add("size", "1% loss rule", verdict, f"{sh:g} sh loses ${loss:,.0f} ({loss / acct * 100:.2f}% of account) at -{stop_use:g}% stop; whole-share max {max_sh}")
    else:
        add("size", "1% loss rule", "WARN", "needs an account size")

    # ---- holdings: existing positions count only when the holdings are known and every line is priced
    if holdings is None:
        add("held", "Holdings", "WARN", "unknown (no holdings file, or it could not be read): existing positions are not counted")
    elif unpriced:
        add("held", "Holdings", "WARN", "no price for " + ", ".join(sorted(set(unpriced))) + ": left out of the caps")

    # ---- S1 sleeve: its own bucket, outside the conviction cap, shown as a line
    bucket = _bucket(sym)
    same_before = sum(v for s, v in held if s == sym)
    nc_before = sum(v for s, v in held if _bucket(s) == "conviction")
    if s1_held_usd is not None:
        s1_before = _num(s1_held_usd)
    elif holdings is not None:
        s1_before = sum(v for s, v in held if s in S1_SYMS)
    else:
        s1_before = None
    s1_after = None
    if s1_before is not None:
        delta = 0.0
        if sym in S1_SYMS:
            delta = -min(pos, s1_before) if sell else pos
        s1_after = max(0.0, s1_before + delta)
    s1_pct = round(s1_after / acct * 100, 2) if acct and s1_after is not None else None
    if acct is None:
        s1_line = "S1 sleeve: account size unknown"
    elif s1_after is None:
        s1_line = "S1 sleeve: holdings unknown"
    else:
        s1_line = f"S1 sleeve: {s1_pct:.2f}% of account"
    out["s1_sleeve"] = {"usd_before": None if s1_before is None else round(s1_before, 2),
                        "usd_after": None if s1_after is None else round(s1_after, 2), "pct_of_account": s1_pct, "line": s1_line}
    if s1_pct is None:
        add("s1", "S1 sleeve", "WARN", s1_line.split(": ", 1)[1])
    else:
        add("s1", "S1 sleeve", "PASS", f"{s1_pct:.2f}% of account after this order · not counted toward the {BET_CAP:g}% conviction cap")

    # ---- buy only: concentration (S1 sleeve and core index names are outside the conviction bucket)
    exempt = bucket != "conviction"
    if sell:
        out["concentration"] = None
    elif acct:
        nc_after = nc_before + (0 if exempt else pos)
        single = (same_before + pos) / acct * 100
        total = nc_after / acct * 100
        out["concentration"] = {"bucket": bucket, "core_exempt": exempt, "single_pct": round(single, 2),
                                "conviction_total_pct": round(total, 2), "held_before_usd": round(same_before, 2),
                                "conviction_before_usd": round(nc_before, 2)}
        if exempt:
            add("single", "Single bet <= 10%", "PASS", f"{sym} is in the S1 sleeve: exempt" if bucket == "s1" else f"{sym} is a core index: exempt")
        elif single <= BET_CAP:
            add("single", "Single bet <= 10%", "PASS", f"{single:.2f}% of account after this buy")
        else:
            add("single", "Single bet <= 10%", "FAIL", f"{single:.2f}% of account after this buy (cap {BET_CAP:g}%)")
        if total <= BET_CAP:
            add("total", "Conviction bets <= 10%", "PASS", f"{total:.2f}% of account in conviction bets after this buy (S1 sleeve and core index excluded)")
        else:
            add("total", "Conviction bets <= 10%", "FAIL", f"{total:.2f}% of account in conviction bets after this buy (cap {BET_CAP:g}%)")
    else:
        add("single", "Single bet <= 10%", "WARN", "needs an account size")
        add("total", "Conviction bets <= 10%", "WARN", "needs an account size")

    # ---- buy only: leverage (the gross cap applies to the S1 sleeve too)
    if not sell:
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

    # ---- wash sale
    if sell:
        cb = _num(cost_basis) if cost_basis not in (None, "") else None
        if cost_basis not in (None, "") and (cb is None or cb <= 0):
            out["warnings"].append("cost_basis must be a positive number per share: ignored")
            cb = None
        if cb is not None:
            basis, basis_src = cb, "cost_basis"
        elif sym in lots:
            basis, basis_src = lots[sym][0] / lots[sym][1], "holdings"
        else:
            basis, basis_src = None, None
        if basis is None:
            add("wash", "Wash-sale", "WARN", "cost basis unknown: enter cost_basis (per share) to tell whether this sale is at a loss")
            out["wash_sale"] = {"basis_per_share": None, "at_loss": None}
        elif px < basis:
            add("wash", "Wash-sale", "WARN", f"{WASH_TEXT}. Sale ${px:,.2f} vs basis ${basis:,.2f} per share ({basis_src}): a loss")
            out["wash_sale"] = {"basis_per_share": round(basis, 4), "at_loss": True, "basis_source": basis_src}
        else:
            add("wash", "Wash-sale", "PASS", f"sale ${px:,.2f} vs basis ${basis:,.2f} per share: not at a loss, nothing to disallow")
            out["wash_sale"] = {"basis_per_share": round(basis, 4), "at_loss": False, "basis_source": basis_src}
    elif isinstance(recent_sales, list):   # an empty list is a real answer: no recent sales
        hits = [(d, abs((td - d).days)) for s, d, loss in recent if s == sym and loss and abs((td - d).days) <= WASH_DAYS]
        if hits:
            when = "; ".join(f"loss sale {d.isoformat()}, {n} days {'before' if d < td else 'after'} this buy" for d, n in hits)
            add("wash", "Wash-sale", "WARN", f"{WASH_TEXT}. {sym}: {when}")
            out["wash_sale"] = {"at_loss": True, "matches": [d.isoformat() for d, _ in hits]}
        else:
            add("wash", "Wash-sale", "PASS", f"no loss sale of {sym} within {WASH_DAYS} days of {td.isoformat()}")
            out["wash_sale"] = {"at_loss": False, "matches": []}
    else:
        out["warnings"].append(f"recent_sales not given: a loss sale of {sym} in the last {WASH_DAYS} days is not checked")

    out["overall"] = _overall(checks)
    return out


def _overall(checks):
    worst = max((_RANK[c["status"]] for c in checks), default=0)
    return {0: "PASS", 1: "WARN", 2: "FAIL"}[worst]
