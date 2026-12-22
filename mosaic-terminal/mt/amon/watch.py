"""What changed in one name. Three levels, fixed rules, and every item says which rule put it there.

    3  beacon    rare and serious: read it now
    2  notable   worth knowing
    1  routine   counted, not shown
"""
import datetime as dt
import html
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from mt.errors import MTError

from . import funds, history

MARKET = "SPY"
WINDOW = 60          # sessions used to learn what a normal day looks like
NOTABLE, BEACON = 2.5, 4.0
MIN_MOVE = 2.0       # %: a tiny move in a very quiet name is not news
LOOKBACK = 190       # calendar days of events

# 8-K item -> (level, plain words). SEC's own item list, ordered by how rare and how serious.
ITEMS = {
    "4.02": (3, "said earlier financial statements can’t be relied on"),
    "1.03": (3, "filed for bankruptcy or receivership"),
    "3.01": (3, "received a delisting notice"),
    "4.01": (3, "changed its auditor"),
    "1.05": (3, "reported a material cybersecurity incident"),
    "2.06": (3, "took a material impairment"),
    "2.04": (3, "had a debt obligation accelerated"),
    "5.01": (3, "reported a change of control"),
    "2.02": (2, "reported results"),
    "5.02": (2, "reported a change in its leadership or their pay"),
    "1.01": (2, "signed a material agreement"),
    "1.02": (2, "ended a material agreement"),
    "2.01": (2, "completed an acquisition or sale"),
    "2.03": (2, "took on a material debt"),
    "2.05": (2, "announced restructuring costs"),
    "3.02": (2, "sold unregistered shares"),
    "3.03": (2, "changed shareholders’ rights"),
    "8.01": (1, "reported another event"),
    "7.01": (1, "shared information with investors"),
    "5.03": (1, "amended its bylaws"),
    "5.07": (1, "reported shareholder votes"),
}
FORMS = {
    "10-K": (2, "filed its annual report"), "10-Q": (2, "filed its quarterly report"), "20-F": (2, "filed its annual report"),
    "NT 10-K": (3, "told the SEC its annual report will be late"), "NT 10-Q": (3, "told the SEC its quarterly report will be late"),
    "10-K/A": (2, "amended its annual report"), "10-Q/A": (2, "amended its quarterly report"),
    "424B5": (2, "priced a securities offering"), "S-4": (2, "registered shares for a merger"),
    "SC 13D": (2, "is party to a 13D: a stake above 5% held with intent to influence"),
    "SCHEDULE 13D": (2, "is party to a 13D: a stake above 5% held with intent to influence"),
    "SC TO-T": (3, "is subject to a tender offer"), "SC 14D9": (3, "answered a tender offer"),
    "DEF 14A": (1, "filed its proxy statement"),
}
READ_AT_MOST = 6     # 8-Ks opened per name for their first sentence


# ---------------------------------------------------------------- price moves
def moves(sym, asset, market, days=LOOKBACK, today=None):
    """Days whose move, after taking out the market's part, is far outside what is normal for this name.

    The market's part is beta x SPY with beta from the 120 sessions BEFORE the day, pulled a third of the way to 1 because
    short betas are noisy (Blume's adjustment), and normal is the spread of the
    leftover over the 60 sessions BEFORE the day, so no day helps to judge itself."""
    today = today or dt.date.today()
    own = sym == MARKET
    if own:
        d, a, m = asset["dates"], asset["adj"], None
    else:
        d, a, m = history.aligned(asset, market)
    if len(a) < 130:
        return []
    r = a[1:] / a[:-1] - 1
    mr = None if own else m[1:] / m[:-1] - 1
    d = d[1:]
    if mr is not None and np.corrcoef(r[-250:], mr[-250:])[0, 1] > 0.94:
        mr = None        # an index fund: judge it on its own move, or nothing would ever be left over
    start = np.datetime64(today - dt.timedelta(days=days))
    out = []
    for i in range(max(121, int(np.searchsorted(d, start))), len(r)):
        part = 0.0
        past = r[i - WINDOW:i]
        if mr is not None:
            x, y = mr[i - 120:i], r[i - 120:i]
            v = x.var()
            b = 2 / 3 * float(((x - x.mean()) * (y - y.mean())).mean() / v) + 1 / 3 if v > 0 else 1.0
            part = b * mr[i]
            past = r[i - WINDOW:i] - b * mr[i - WINDOW:i]
        spread = float(past.std(ddof=1))
        if spread <= 0:
            continue
        z = float((r[i] - part) / spread)
        pct = float(r[i] * 100)
        if abs(z) < NOTABLE or abs(pct) < MIN_MOVE:
            continue
        level = 3 if abs(z) >= BEACON else 2
        day = str(d[i])
        verb = "rose" if pct > 0 else "fell"
        if mr is None:
            text = f"Its usual day is about {spread * 100:.1f}%."
        elif abs(part * 100) < 0.3:
            text = f"The market hardly moved. Its usual day is about {spread * 100:.1f}%."
        else:
            text = f"On a market day like that, {part * 100:+.1f}% would have been ordinary for it.".replace("-", "−")
        out.append({"id": f"{sym}:move:{day}", "date": day, "kind": "move", "level": level, "dir": "up" if pct > 0 else "down",
                    "title": f"{verb} {abs(pct):.1f}%", "text": text, "pct": round(pct, 2), "market_pct": round(part * 100, 2),
                    "times": round(abs(z), 1), "why": f"{abs(z):.1f} times its usual day after removing the market’s part. Beacon at {BEACON:g}, notable at {NOTABLE:g}.",
                    "source": history.SOURCE, "url": None})
    return out


def extremes(sym, asset, days=LOOKBACK, today=None):
    """First close at a one-year low in at least 60 sessions."""
    today = today or dt.date.today()
    c, d = asset["adj"], asset["dates"]
    start = np.datetime64(today - dt.timedelta(days=days))
    out, last = [], -10 ** 6
    for i in range(252, len(c)):
        if c[i] < c[i - 252:i].min():
            if i - last > 60 and d[i] >= start:
                day = str(d[i])
                out.append({"id": f"{sym}:low:{day}", "date": day, "kind": "low", "level": 2, "dir": "down", "title": "closed at its lowest in a year",
                            "text": f"${asset['close'][i]:,.2f}, counting dividends.", "why": "First one-year closing low in at least 60 sessions.",
                            "source": history.SOURCE, "url": None})
            last = i
    return out


# ---------------------------------------------------------------- filings
_LEAD = re.compile(r"^\s*item\s*(\d\.\d\d)\b\.?\s*(.*)$", re.I)
_SKIP = re.compile(r"^(\(?[a-z0-9]{1,3}\)|signature|exhibit|not applicable)", re.I)


def first_words(text, item, limit=340):
    """The first full sentence a company wrote under one 8-K item. Returned verbatim, or None."""
    from .fineprint import sentences
    lines = re.sub(r"(?i)\bitem\s*\n\s*(?=\d\.\d\d)", "Item ", text).split("\n")
    at = next((i for i, ln in enumerate(lines) if (m := _LEAD.match(ln.replace("|", " "))) and m[1] == item), None)
    if at is None:
        return None
    body = []
    rows = [ln.replace("|", " ").strip() for ln in lines[at + 1:at + 27]]
    for ln, after in zip(rows, rows[1:] + [""]):
        if _LEAD.match(ln) or re.match(r"^signatures?$", ln, re.I):
            break
        ln = re.sub(r"^\(\s*[a-z0-9]{1,3}\s*\)\s*", "", ln)
        mid = body and not re.search(r"[.!?:;”\"]$", body[-1])       # still inside a sentence that was broken across lines
        words = re.findall(r"[A-Za-z][\w’'-]*", ln)
        title = not re.search(r"[.!?;:,]$|\b(of|the|and|to|an?|by|with|for|in|as|on|or)$", ln) and not re.match(r"(On|Effective|As of|In) ", ln) and len(ln) < 130 and re.match(r"[A-Z“(]", after) and sum(w[0].isupper() for w in words) >= 0.55 * max(1, len(words))
        if not mid and (len(ln) < 45 or _SKIP.match(ln) or title):
            continue
        body.append(ln)
        if sum(map(len, body)) > 900:
            break
    whole = re.sub(r"\s+", " ", " ".join(body)).strip()
    if not whole:
        return None
    cut = sentences(whole)
    s = cut[0]
    if len(s) < 60 and len(cut) > 1:
        s += " " + cut[1]
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0].rstrip(",;:") + " …"
    return s


def filing_event(sym, r):
    """One EDGAR row -> an event, or None for paperwork nobody needs to hear about."""
    form = r["form"].upper()
    if form in ("8-K", "8-K/A"):
        items = [i.strip() for i in (r.get("items") or "").split(",") if i.strip() in ITEMS]
        if not items:
            return None
        items.sort(key=lambda i: (-ITEMS[i][0], list(ITEMS).index(i)))
        level, words = ITEMS[items[0]]
        if form == "8-K/A":
            level, words = min(level, 2), "amended a report: " + words
        also = [ITEMS[i][1] for i in items[1:] if ITEMS[i][0] >= 2]
        return {"id": f"{sym}:{r['accession']}", "date": r["date"], "kind": "filing", "level": level, "dir": None, "title": words,
                "text": ("Also " + "; ".join(also) + ".") if also else "", "item": items[0], "form": form,
                "why": f"8-K item {items[0]} is ranked {'beacon' if level == 3 else 'notable' if level == 2 else 'routine'}.",
                "source": f"SEC {form}, item {items[0]}", "url": r["url"], "results": "2.02" in items}
    hit = FORMS.get(form)
    if not hit:
        return None
    level, words = hit
    return {"id": f"{sym}:{r['accession']}", "date": r["date"], "kind": "filing", "level": level, "dir": None, "title": words, "text": "", "form": form,
            "why": f"Form {form} is ranked {'beacon' if level == 3 else 'notable' if level == 2 else 'routine'}.", "source": f"SEC form {form}", "url": r["url"], "results": False}


_TOP_JOB = re.compile(r"chief (executive|financial) officer|\\bCEO\\b|\\bCFO\\b", re.I)
_CHANGE = re.compile(r"resign|reinstat|retire|terminat|depart|step(ped|ping)? down|succe(ed|ssor)|appoint|elected", re.I)


def promote(e):
    """A new or departing chief executive or finance chief is rarer and weightier than other leadership filings."""
    q = e.get("quote") or ""
    if e.get("item") == "5.02" and _TOP_JOB.search(q) and _CHANGE.search(q):
        e["level"], e["title"] = 3, "reported a change involving its CEO or CFO"
        e["why"] = "8-K item 5.02 is notable. Raised to beacon because its first sentence names a chief executive or finance chief arriving or leaving."


def filings(sym, days=LOOKBACK, today=None):
    from mt import sec
    today = today or dt.date.today()
    cutoff = (today - dt.timedelta(days=days)).isoformat()
    cik, rows = sec._filings(sym, None, 400)
    events = [e for r in rows if r["date"] >= cutoff and (e := filing_event(sym, r))]
    # An offering often files several prospectus supplements on one day; keep one.
    seen, kept = set(), []
    for e in events:
        k = (e["date"], e["title"])
        if k not in seen:
            seen.add(k)
            kept.append(e)

    def quote(e):
        try:
            text = sec.html_to_text(sec._sec_get(e["url"], ttl=400 * sec.DAY, timeout=40))
            e["quote"] = first_words(text, e["item"])
        except (MTError, OSError, ValueError):
            pass      # the link still works; a missing excerpt is not an error
    todo = [e for e in kept if e.get("item") and e["level"] >= 2 and not e["results"] and e["url"]][:READ_AT_MOST]
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(quote, todo))
    for e in kept:
        promote(e)
    # Results and the matching quarterly or annual report are one piece of news.
    told = {dt.date.fromisoformat(e["date"]) for e in kept if e.get("results")}
    for e in kept:
        if e["form"] in ("10-Q", "10-K") and any(abs((dt.date.fromisoformat(e["date"]) - d).days) <= 2 for d in told):
            e["level"], e["why"] = 1, "Filed within two days of the results already listed."
    results = [r["date"] for r in rows if r["form"] == "8-K" and "2.02" in (r.get("items") or "")]
    return cik, kept, results


def next_results(dates, today=None):
    """When the next results are likely, judged only from when past ones arrived. An estimate, and labelled as one."""
    from mt import read
    today = today or dt.date.today()
    e = read.next_earnings_estimate(dates, today) if dates else None
    if not e or e["overdue"]:
        return None
    return {"date": e["estimate"], "last": e["last"], "basis": f"Estimated from the last {e['n_gaps'] + 1} results dates. Not announced."}


def scan(sym, today=None):
    """Everything notable in one name. A source that fails is reported and never silently dropped."""
    sym = sym.upper()
    asset = history.load(sym)
    market = asset if sym == MARKET else history.load(MARKET)
    events = moves(sym, asset, market, today=today) + extremes(sym, asset, today=today)
    problems, sources, soon, kind = [], [history.SOURCE], None, "other"
    try:
        kind = funds.identity(sym)["kind"]
    except (MTError, OSError) as e:
        problems.append(_plain(e))
    if kind == "company":
        try:
            _, found, results = filings(sym, today=today)
            events += found
            soon = next_results(results, today)
            sources.append("SEC EDGAR filings")
        except (MTError, OSError) as e:
            problems.append(_plain(e))
    # A filing on the day of a move, or the evening before it, belongs next to that move. That is timing, not proof of cause.
    days = [str(x) for x in asset["dates"][-200:]]
    for e in events:
        if e["kind"] != "move" or e["date"] not in days:
            continue
        i = days.index(e["date"])
        near = {e["date"], days[i - 1] if i else None}
        same = [f for f in events if f["kind"] == "filing" and f["date"] in near and f["level"] >= 2]
        if same:
            f = max(same, key=lambda f: (f["level"], f["date"] == e["date"]))
            e["beside"] = {"title": f["title"], "date": f["date"], "url": f["url"], "same_day": f["date"] == e["date"]}
    events.sort(key=lambda e: (e["date"], e["level"]), reverse=True)
    return {"sym": sym, "kind": kind, "events": events, "next_results": soon, "source": " and ".join(sources),
            "as_of": str(asset["dates"][-1]), "warnings": problems}


def _plain(e):
    if "sec.gov" in str(getattr(e, "host", "") or "") and getattr(e, "status", None) in (403, 429):
        return "SEC needs a contact email before it will answer."
    return html.unescape(str(e))[:200]


# ---------------------------------------------------------------- insiders
def insiders(sym, days=90):
    """Open-market trades by officers and directors. Grants, option exercises and tax withholding are left out."""
    from mt import sec
    d = sec._insider_data(sym, 400, days, 40, False)
    trades = [t for t in d["transactions"] if t["code"] in ("P", "S") and t["value"]]
    buys = [t for t in trades if t["code"] == "P"]
    free = [t for t in trades if t["code"] == "S" and not t["plan_10b5_1"]]
    plan = [t for t in trades if t["code"] == "S" and t["plan_10b5_1"]]
    people = lambda rows: sorted({t["insider"] for t in rows if t["insider"]})  # noqa: E731
    total = lambda rows: round(sum(t["value"] for t in rows))  # noqa: E731
    events = []
    note = "Context, not a signal: in Mosaic’s own test on 518 companies, insider trades did not beat the market."
    for rows, verb, floor in ((buys, "bought", 25_000), (free, "sold outside a pre-arranged plan", 2_000_000)):
        if total(rows) >= floor:
            who = people(rows)
            last = max(rows, key=lambda t: t["tx_date"] or t["filed"])
            events.append({"id": f"{sym}:insider:{verb[:6].strip()}:{last['tx_date']}", "date": last["tx_date"] or last["filed"], "kind": "insider", "level": 2,
                           "dir": "up" if rows is buys else "down", "title": f"insiders {verb}",
                           "text": f"{len(who)} {'person' if len(who) == 1 else 'people'}, {_usd(total(rows))} in {days} days.", "why": note,
                           "source": "SEC Form 4", "url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={d['cik']}&type=4&owner=only&count=40"})
    groups = {}
    for t in trades:
        g = groups.setdefault((t["insider"], t["code"], bool(t["plan_10b5_1"])), {"who": t["insider"], "role": t["role"], "side": "bought" if t["code"] == "P" else "sold",
                              "plan": bool(t["plan_10b5_1"]), "value": 0, "shares": 0, "last": ""})
        g["value"] += t["value"]
        g["shares"] += t["shares"] or 0
        g["last"] = max(g["last"], t["tx_date"] or t["filed"])
    rows = sorted(groups.values(), key=lambda g: (g["side"] != "bought", g["plan"], -g["value"]))
    for g in rows:
        g["value"] = round(g["value"])
        g["shares"] = round(g["shares"])
    return {"sym": sym.upper(), "days": days, "bought": total(buys), "sold_free": total(free), "sold_plan": total(plan), "people": rows[:14], "events": events,
            "note": note, "source": "SEC Form 4", "as_of": d.get("as_of"), "warnings": [w for w in d.get("warnings", []) if "cap" in w or "could not" in w]}


def _usd(n):
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= size:
            return f"${n / size:,.1f}{unit}"
    return f"${n:,.0f}"
