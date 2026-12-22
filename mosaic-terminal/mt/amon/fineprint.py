"""What a company changed in its own warnings.

Annual reports repeat most of last year's risk factors word for word, so the useful part is what is new.
This compares Item 1A of the two latest 10-Ks sentence by sentence. Every passage returned is the company's own text."""
import re
from collections import Counter

from mt.errors import MTError

SOURCE = "SEC 10-K, Item 1A"
SAME, REWORDED = 0.85, 0.5
_ITEM = {n: re.compile(rf"(?im)^\W*item\s*{n}\b\.?") for n in ("1a", "1b", "1c", "2")}
_ABBR = re.compile(r"\b(U\.S|U\.K|E\.U|Inc|Corp|Co|Ltd|No|Nos|Mr|Ms|Dr|vs|e\.g|i\.e|etc|St|Jr|Sr|approx|L\.P|N\.V|S\.A|[A-Z])\.$")
_STOP = set("""a an and any are as at be because been but by can could did do does each for from had has have how if in into is it its may might more most no nor not of on
or other our ours over own shall should so some such than that the their them then there these they this those through to under until up upon us was we were what when which while who
will with would you your also including include includes certain related additional new use used using result results operations business financial condition adversely affect affected
adverse impact impacts harm materially material significant significantly increase increased increases future risks risk could products product customers customer company companies
addition example well number subject within between both among further various part time party parties third many against based others one two three all particular required require
requires provide provided continue ability able cause effect factors like make made need due same able unable fail failure successfully effectively respect negatively negative
foregoing across several ongoing side allow allows arrangements commercial technologies greater continues whether where upon however therefore become becomes resulting increasingly
fiscal year years quarter annual report form item table contents""".split())


def section(text):
    """Item 1A from the text of a 10-K, or None. The table of contents names it first, so take the longest candidate."""
    starts = [m.start() for m in _ITEM["1a"].finditer(text)]
    ends = sorted(m.start() for n in ("1b", "1c", "2") for m in _ITEM[n].finditer(text))
    best = ""
    for s in starts:
        e = next((x for x in ends if x > s), None)
        if e and e - s > len(best):
            best = text[s:e]
    return best if len(best) > 4000 else None


def paragraphs(sec):
    out = []
    for ln in sec.split("\n"):
        ln = re.sub(r"\s+", " ", ln.replace("|", " ")).strip(" •·●▪-–—\t")
        if len(ln) < 40 or re.fullmatch(r"[\d\s.]+", ln) or re.match(r"(?i)^(table of contents|item\s*1a)", ln):
            continue
        # A paragraph split across a page break stops without punctuation, often on a small word.
        if out and not re.search(r"[.!?:;”\"]$", out[-1]) and (ln[0].islower() or re.search(r"\b(to|the|of|and|in|a|an|for|by|with|or|our|as|on|from|its|that|are|is)$", out[-1])):
            out[-1] += " " + ln
        else:
            out.append(ln)
    return out


def sentences(par):
    out, buf = [], ""
    for piece in re.split(r"(?<=[.!?;])\s+(?=[A-Z“\"(•])", par):
        buf = f"{buf} {piece}".strip()
        if _ABBR.search(buf):
            continue
        out.append(buf)
        buf = ""
    if buf:
        out.append(buf)
    return out


_HEDGE = re.compile(r"\b(may|might|could|can|if|would|potential(?:ly)?|possible|possibly)\b", re.I)
_FACT = re.compile(r"\b(has|have|had|will|did|was|were|is|are|continues?|experienced|incurred|resulted|caused|began|became)\b", re.I)


def firmer(new, old):
    """A warning that stopped being hypothetical: the same sentence with fewer mays and coulds and more hases and wills."""
    a, b = Counter(w.lower() for w in _HEDGE.findall(new)), Counter(w.lower() for w in _HEDGE.findall(old))
    c, d = Counter(w.lower() for w in _FACT.findall(new)), Counter(w.lower() for w in _FACT.findall(old))
    return sum((b - a).values()) > 0 and not (a - b) and sum((c - d).values()) > 0


def _bag(s):
    return frozenset(re.findall(r"[a-z][a-z'’-]+|\d[\d,.]*", s.lower()))


def compare(new_text, old_text):
    """Two Item 1A texts -> passages that are new, reworded or gone, and how much of the section changed."""
    old = [s for p in paragraphs(old_text) for s in sentences(p)]
    bags = [_bag(s) for s in old]
    index = {}
    for i, b in enumerate(bags):
        for w in b:
            index.setdefault(w, []).append(i)
    used = [0.0] * len(old)

    def nearest(s):
        b = _bag(s)
        if not b:
            return 1.0, None
        shared = Counter()
        for w in b:
            rows = index.get(w, ())
            if len(rows) < max(40, len(old) // 4):       # skip words that appear everywhere
                shared.update(rows)
        best, at = 0.0, None
        for i, _ in shared.most_common(12):
            j = len(b & bags[i]) / len(b | bags[i])
            if j > best:
                best, at = j, i
        return best, at

    words = new_words = 0
    added, reworded, hard = [], [], []
    for p in paragraphs(new_text):
        fresh, changed, n = [], [], 0
        for s in sentences(p):
            k = len(s.split())
            n += k
            score, at = nearest(s)
            if at is not None:
                used[at] = max(used[at], score)
            if score >= 0.6 and s != old[at] and firmer(s, old[at]):
                hard.append({"text": s, "was": old[at], "words": k})
                continue
            if score >= SAME:
                continue
            (changed if score >= REWORDED else fresh).append((s, at if score >= REWORDED else None, k))
        words += n
        new_words += sum(k for *_, k in fresh)
        if fresh:
            whole = sum(k for *_, k in fresh) >= 0.6 * n
            added.append({"text": p if whole else " ".join(s for s, *_ in fresh), "whole": whole, "words": sum(k for *_, k in fresh)})
        for s, at, k in changed:
            reworded.append({"text": s, "was": old[at], "words": k})
    gone = [{"text": s, "words": len(s.split())} for s, u in zip(old, used) if u < REWORDED and len(s.split()) >= 8]
    old_words = sum(len(s.split()) for s in old)
    return {"added": added, "firmer": hard, "reworded": reworded, "removed": gone, "words": words, "old_words": old_words,
            "new_pct": round(100 * new_words / words, 1) if words else 0.0,
            "gone_pct": round(100 * sum(g["words"] for g in gone) / old_words, 1) if old_words else 0.0}


def vocabulary(new_text, old_text, top=8):
    """Words the company now uses much more often, per 10,000 words so a longer report does not count as a change."""
    def count(t):
        w = re.findall(r"[a-z]{4,}", re.sub(r"[’']s\b", "", t.lower()))
        return Counter(w), max(1, len(w))
    a, na = count(new_text)
    b, nb = count(old_text)
    rows = []
    for w, n in a.items():
        if w in _STOP or n < 5:
            continue
        rate, was = n / na * 1e4, b[w] / nb * 1e4
        if rate >= 2 * was and n - b[w] >= 4:
            rows.append((n - b[w], w, n, b[w]))
    rows.sort(key=lambda r: (-r[0], r[1]))
    return [{"word": w, "now": n, "was": m} for _, w, n, m in rows[:top]]


def _annual(sym, n):
    from mt import sec
    _, rows = sec._filings(sym, "10-K", 8)
    rows = [r for r in rows if r["form"] == "10-K" and r["url"]][:n]
    if len(rows) < n:
        raise MTError(f"{sym} hasn’t filed {'two annual reports' if n == 2 else 'an annual report'} on form 10-K.")
    return rows


def text_of(row):
    from mt import sec
    return sec.html_to_text(sec._sec_get(row["url"], ttl=400 * sec.DAY, timeout=60))


def changes(sym):
    now, before = _annual(sym, 2)
    a, b = section(text_of(now)), section(text_of(before))
    if not a or not b:
        raise MTError(f"{sym}: the risk section couldn’t be separated from the rest of the report. Open the filing to read it.")
    d = compare(a, b)
    rank = lambda rows: sorted(rows, key=lambda r: -r["words"])  # noqa: E731
    return {"sym": sym.upper(), "now": {"filed": now["date"], "url": now["url"]}, "before": {"filed": before["date"], "url": before["url"]},
            "new_pct": d["new_pct"], "gone_pct": d["gone_pct"], "words": d["words"], "old_words": d["old_words"],
            "counts": {k: len(d[k]) for k in ("added", "firmer", "reworded", "removed")},
            "added": rank(d["added"])[:14], "firmer": rank(d["firmer"])[:14], "reworded": rank(d["reworded"])[:10], "removed": rank(d["removed"])[:10],
            "vocabulary": vocabulary(a, b), "source": SOURCE, "as_of": now["date"]}


# ---------------------------------------------------------------- suppliers a company names
# Only firms that many others lean on. Each pattern must be distinctive enough that a match is that firm.
NAMED = {
    "TSM": r"TSMC|Taiwan Semiconductor", "SSNLF": r"Samsung", "HYNIX": r"(?i:SK ?hynix)", "MU": r"Micron Technology|Micron,? (?:and|Samsung|SK)", "FOXC": r"Foxconn|Hon Hai",
    "GFS": r"(?i:GlobalFoundries)", "UMC": r"United Microelectronics|\bUMC\b", "ASML": r"\bASML\b", "ARM": r"\bArm (?:Limited|Holdings|Ltd)", "ASX": r"ASE Technology|Advanced Semiconductor Engineering",
    "AMKR": r"\bAmkor", "FLEX": r"Flextronics|\bFlex Ltd", "JBL": r"\bJabil", "NVDA": r"\bNVIDIA", "AVGO": r"\bBroadcom",
    "AMZN": r"Amazon Web Services|\bAWS\b", "MSFT": r"Microsoft Azure|\bAzure\b", "GOOGL": r"Google Cloud", "ORCL": r"Oracle Cloud",
    "BA": r"\bBoeing", "AIR.PA": r"\bAirbus", "GE": r"GE Aerospace", "RTX": r"Pratt (?:&|and) Whitney|\bRTX\b", "UPS": r"\bUPS\b|United Parcel", "FDX": r"\bFedEx",
    "MCK": r"\bMcKesson", "COR": r"\bCencora|AmerisourceBergen", "CAH": r"\bCardinal Health",
}
_NAMED = {k: re.compile(v) for k, v in NAMED.items()}
_RELIES = re.compile(r"rel(?:y|ies|iance|iant) (?:\w+ ){0,3}(?:on|upon)|depend(?:s|ent|ence)? (?:\w+ ){0,3}(?:on|upon)|sole[- ]source|single[- ]source|limited number of (?:\w+ ){0,2}(?:suppliers|vendors|manufacturers|foundr)|"
                     r"foundr|contract manufactur|third[- ]party (?:manufactur|supplier|cloud|data cent)|suppliers?,? (?:such as|including|like)|supplied by|manufactured by|purchase[sd]? .{0,60}\bfrom\b|hosted (?:by|on)|"
                     r"provided by|cloud (?:infrastructure|computing|service) provider", re.I)
_OTHER_WAY = re.compile(r"compet|our customers|customers? (?:such as|including)|net sales|of (?:our )?(?:total |net )?revenue|sales to|we (?:sell|supply|provide)|litigation|lawsuit|patent infring|complaint|plaintiff|"
                        r"index\b|distribut", re.I)


def named_suppliers(sym, text):
    """Sentences in which a company says it relies on one of the firms above. Verbatim, matched by rule, not checked by a person."""
    found = {}
    for par in paragraphs(text):
        if not any(rx.search(par) for rx in _NAMED.values()):
            continue
        for s in sentences(par):
            if len(s) > 900 or not _RELIES.search(s) or _OTHER_WAY.search(s):
                continue
            cues = [m.start() for m in _RELIES.finditer(s)]
            for who, rx in _NAMED.items():
                m = rx.search(s)
                if m and who != sym and who not in found and min(abs(m.start() - c) for c in cues) <= 200:
                    found[who] = s
    return found


def suppliers(sym):
    row = _annual(sym, 1)[0]
    hits = named_suppliers(sym.upper(), text_of(row))
    return {"sym": sym.upper(), "links": [{"by": k, "to": sym.upper(), "quote": q, "url": row["url"], "filed": row["date"], "from": sym.upper()} for k, q in hits.items()],
            "filed": row["date"], "url": row["url"], "source": "SEC 10-K", "as_of": row["date"]}


def register():
    """Links this project had already matched in filings (tools/globe/build_links.py), in the same shape. `from` is whose filing it was."""
    import json
    from pathlib import Path
    d = json.loads((Path(__file__).resolve().parents[1] / "app" / "data" / "globe_links.json").read_text(encoding="utf-8"))
    rows = []
    for x in d["supply"]:
        filed = re.search(r"\d{4}-\d\d-\d\d", x["src"])
        rows.append({"by": x["a"], "to": x["b"], "quote": x["q"], "url": x["url"], "filed": filed[0] if filed else None, "from": x["b"] if x["b"] in x["disclosed_by"] else x["disclosed_by"][0]})
    return {"links": rows, "built": d["built"], "source": "SEC annual reports, matched by rule", "as_of": d["built"]}
