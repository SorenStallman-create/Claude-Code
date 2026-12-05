"""Point-in-time Form 4 event table from the SEC "Insider Transactions Data Sets" (bulk quarterly zips).

    mt insider-data build [--from 2014q1] [--universe PATH] [--refresh]   download zips, build the event table
    mt insider-data status                                                 what is cached / built, coverage, unmapped names
    mt insider-data events SYM [--days N] [--code P]                       a symbol's rows from the built table

Source: https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/YYYYqN_form345.zip (tsv: SUBMISSION,
REPORTINGOWNER, NONDERIV_TRANS, FOOTNOTES; NONDERIV_HOLDING is not needed: holdings come from the transaction line itself).

POINT-IN-TIME RULES (the whole point of this module)
- The only knowable time of a Form 4 is its FILING_DATE (SUBMISSION). `trans_date` is kept as data but never used to order events.
- One row per (filing x reporting owner x transaction line). `primary` is True for the first listed owner of an accession; joint filings
  list the same transactions under every owner, so signals count `primary` rows only.
- Every field of a row is a function of that filing alone (plus the static issuer-CIK -> ticker map). A 4/A is its OWN row with
  is_amendment=True and orig_filing_date (the DATE_OF_ORIG_SUB it states about itself); the original rows are never edited and carry no
  "superseded by" field, because that would be information from after their filing date. Supersession is applied only by
  `asof_view(rows, date)`, which honours 4/As filed on or before `date`.
- 10b5-1: `plan_10b5_1` = AFF10B5ONE checkbox (only in the data from 2023) or a footnote on THIS transaction line mentioning 10b5-1;
  `plan_10b5_1_filing` = any footnote of the filing mentions 10b5-1 (broader, used to exclude plan sales conservatively).
Form 3 and Form 5 rows are excluded (Form 5 is annual and late). Derivative tables are not read.
"""
import csv
import gzip
import io
import json
import re
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import core, paths
from .core import MTError, emit, fmt_num, get, get_bytes, get_json, header, table

BASE = "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{}_form345.zip"
FIRST_Q = (2014, 1)
SRC = "SEC Insider Transactions Data Sets (Form 4, bulk quarterly zips)"
FIELDS = ["accession", "form", "is_amendment", "filing_date", "orig_filing_date", "period", "issuer_cik", "issuer_name", "issuer_symbol",
          "ticker", "insider_cik", "insider", "primary", "n_owners", "is_director", "is_officer", "is_10pct", "is_ceo", "is_cfo", "title",
          "trans_date", "code", "acq_disp", "security", "shares", "price", "value", "owned_after", "direct", "plan_10b5_1",
          "plan_10b5_1_filing"]
BOOLS = {"is_amendment", "primary", "is_director", "is_officer", "is_10pct", "is_ceo", "is_cfo", "plan_10b5_1", "plan_10b5_1_filing"}
FLOATS = {"shares", "price", "value", "owned_after"}
INTS = {"n_owners"}
_MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
_RX_10B51 = re.compile(r"10b5-?1", re.I)
_RX_CEO = re.compile(r"\b(ceo|chief\s+executive)\b", re.I)
_RX_CFO = re.compile(r"\b(cfo|chief\s+financial|principal\s+financial)\b", re.I)
_RX_SPLIT = re.compile(r"[,;\s]+")


# ---------------------------------------------------------------- paths
def zip_dir():
    return core.CACHE_DIR / "insider345"


def data_path():
    return paths.data_dir() / "insider"


def events_file():
    return data_path() / "events.csv.gz"


def meta_file():
    return data_path() / "meta.json"


def results_files():
    """Where the locked-protocol results live: the data dir first (a copy), then the repo's tools/insider/."""
    return [data_path() / "results_I1.json", Path(__file__).resolve().parents[1] / "tools" / "insider" / "results_I1.json"]


def default_universe():
    return Path(__file__).resolve().parents[1] / "tools" / "insider" / "universe.csv"


# ---------------------------------------------------------------- small parsers
def parse_date(s):
    """'31-MAR-2026' (SEC) or an ISO date -> 'YYYY-MM-DD' ('' when blank/unparseable)."""
    s = (s or "").strip()
    if not s:
        return ""
    m = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", s)
    if m and m.group(2).upper() in _MON:
        return f"{int(m.group(3)):04d}-{_MON[m.group(2).upper()]:02d}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T].*)?", s)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""


def _f(s):
    try:
        v = float(s)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _cik(s):
    try:
        return int(str(s).strip())
    except (TypeError, ValueError):
        return None


def _truthy(s):
    return str(s or "").strip().lower() in ("1", "true", "y", "yes")


def role_flags(relationship, title):
    rel = {x.strip().lower() for x in (relationship or "").split(",") if x.strip()}
    t = title or ""
    return {"is_director": "director" in rel, "is_officer": "officer" in rel, "is_10pct": "tenpercentowner" in rel,
            "is_ceo": bool(_RX_CEO.search(t)), "is_cfo": bool(_RX_CFO.search(t))}


def quarters(today=None, start=FIRST_Q):
    today = today or date.today()
    out, y, q = [], start[0], start[1]
    while (y, q) <= (today.year, (today.month - 1) // 3 + 1):
        out.append((y, q))
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)
    return out


def qname(yq):
    return f"{yq[0]}q{yq[1]}"


def parse_q(s):
    m = re.fullmatch(r"(\d{4})q([1-4])", s.strip().lower())
    if not m:
        raise MTError(f"bad quarter '{s}' (want e.g. 2014q1)")
    return int(m.group(1)), int(m.group(2))


# ---------------------------------------------------------------- download
def download(qs, refresh=False, log=None):
    """Cache each quarter's zip under $MT_CACHE/insider345. A 404 means the quarter is not published (yet): reported, not fatal.
    -> (have [qname], missing [qname])."""
    d = zip_dir()
    d.mkdir(parents=True, exist_ok=True)
    have, missing = [], []
    for yq in qs:
        n = qname(yq)
        f = d / f"{n}_form345.zip"
        if f.exists() and not refresh and zipfile.is_zipfile(f):
            have.append(n)
            continue
        try:
            time.sleep(0.15)
            b = get_bytes(BASE.format(n), sec=True, timeout=180)
        except MTError as e:
            if e.status == 404:
                missing.append(n)
                if log:
                    log(f"{n}: not published (404)")
                continue
            raise
        tmp = f.with_suffix(".part")
        tmp.write_bytes(b)
        tmp.replace(f)
        have.append(n)
        if log:
            log(f"{n}: {len(b) / 1e6:.1f} MB")
    return have, missing


# ---------------------------------------------------------------- zip reading
def _tsv(z, name):
    """Stream a tsv member of an open ZipFile as dicts. Lenient on encoding; QUOTE_NONE because free text holds quote characters."""
    try:
        raw = z.read(name)                                        # members are <= ~45 MB
    except KeyError:
        return
    yield from csv.DictReader(io.StringIO(raw.decode("utf-8", errors="replace"), newline=""), delimiter="\t", quoting=csv.QUOTE_NONE)


def scan_symbols(z):
    """-> {symbol: {cik: {n, first, last, name}}} from SUBMISSION (the symbol AS FILED, with first/last filing date and issuer name),
    used to map tickers whose issuer CIK changed (holding-company reorganisations) or that the SEC list no longer carries."""
    out = {}
    for r in _tsv(z, "SUBMISSION.tsv"):
        if r.get("DOCUMENT_TYPE") not in ("4", "4/A"):
            continue
        s, c, fd = (r.get("ISSUERTRADINGSYMBOL") or "").strip().upper(), _cik(r.get("ISSUERCIK")), parse_date(r.get("FILING_DATE"))
        if s and c and fd:
            e = out.setdefault(s, {}).setdefault(c, {"n": 0, "first": fd, "last": fd, "name": ""})
            e["n"] += 1
            e["first"], e["last"] = min(e["first"], fd), max(e["last"], fd)
            e["name"] = (r.get("ISSUERNAME") or "").strip() or e["name"]
    return out


def merge_symbols(parts):
    """Combine scan_symbols() results of several quarters."""
    out = {}
    for part in parts:
        for s, cks in part.items():
            for c, e in cks.items():
                m = out.setdefault(s, {}).setdefault(c, {"n": 0, "first": e["first"], "last": e["last"], "name": ""})
                m["n"] += e["n"]
                m["first"], m["last"] = min(m["first"], e["first"]), max(m["last"], e["last"])
                m["name"] = e["name"] or m["name"]
    return out


def read_quarter(z, cik_to_ticker, qlabel=""):
    """Event rows (list of dict, FIELDS) for filings by issuers in cik_to_ticker (int CIK -> ticker; None = every issuer)."""
    subs = {}
    for r in _tsv(z, "SUBMISSION.tsv"):
        dt_ = r.get("DOCUMENT_TYPE")
        if dt_ not in ("4", "4/A"):
            continue
        ck = _cik(r.get("ISSUERCIK"))
        if cik_to_ticker is not None and ck not in cik_to_ticker:
            continue
        fd = parse_date(r.get("FILING_DATE"))
        if not fd:
            continue
        subs[r["ACCESSION_NUMBER"]] = {
            "form": dt_, "filing_date": fd, "period": parse_date(r.get("PERIOD_OF_REPORT")),
            "orig": parse_date(r.get("DATE_OF_ORIG_SUB")) if dt_ == "4/A" else "", "issuer_cik": ck,
            "issuer_name": (r.get("ISSUERNAME") or "").strip(), "issuer_symbol": (r.get("ISSUERTRADINGSYMBOL") or "").strip().upper(),
            "aff": _truthy(r.get("AFF10B5ONE"))}
    if not subs:
        return []
    owners = {}
    for r in _tsv(z, "REPORTINGOWNER.tsv"):
        a = r.get("ACCESSION_NUMBER")
        if a in subs:
            owners.setdefault(a, []).append(r)
    fn_hit, fn_any = {}, {}
    for r in _tsv(z, "FOOTNOTES.tsv"):
        a = r.get("ACCESSION_NUMBER")
        if a in subs and _RX_10B51.search(r.get("FOOTNOTE_TXT") or ""):
            fn_hit.setdefault(a, set()).add((r.get("FOOTNOTE_ID") or "").strip())
            fn_any[a] = True
    rows = []
    for t in _tsv(z, "NONDERIV_TRANS.tsv"):
        a = t.get("ACCESSION_NUMBER")
        s = subs.get(a)
        if s is None or (t.get("TRANS_FORM_TYPE") or "4") not in ("4", ""):
            continue                                            # Form 5 lines inside a Form 4 data set are excluded
        own = owners.get(a) or [{}]
        sh, px = _f(t.get("TRANS_SHARES")), _f(t.get("TRANS_PRICEPERSHARE"))
        fids = set()
        for k, v in t.items():
            if k and k.endswith("_FN") and v:
                fids.update(x for x in _RX_SPLIT.split(v) if x)
        row_plan = s["aff"] or bool(fids & fn_hit.get(a, set()))
        for i, o in enumerate(own):
            fl = role_flags(o.get("RPTOWNER_RELATIONSHIP"), o.get("RPTOWNER_TITLE"))
            rows.append({
                "accession": a, "form": s["form"], "is_amendment": s["form"] == "4/A", "filing_date": s["filing_date"],
                "orig_filing_date": s["orig"], "period": s["period"], "issuer_cik": s["issuer_cik"], "issuer_name": s["issuer_name"],
                "issuer_symbol": s["issuer_symbol"], "ticker": (cik_to_ticker or {}).get(s["issuer_cik"], ""),
                "insider_cik": _cik(o.get("RPTOWNERCIK")), "insider": (o.get("RPTOWNERNAME") or "").strip(), "primary": i == 0,
                "n_owners": len(own), **fl, "title": (o.get("RPTOWNER_TITLE") or "").strip(),
                "trans_date": parse_date(t.get("TRANS_DATE")), "code": (t.get("TRANS_CODE") or "").strip().upper(),
                "acq_disp": (t.get("TRANS_ACQUIRED_DISP_CD") or "").strip().upper(), "security": (t.get("SECURITY_TITLE") or "").strip(),
                "shares": sh, "price": px, "value": round(sh * px, 2) if sh is not None and px else None,
                "owned_after": _f(t.get("SHRS_OWND_FOLWNG_TRANS")), "direct": (t.get("DIRECT_INDIRECT_OWNERSHIP") or "").strip().upper(),
                "plan_10b5_1": row_plan, "plan_10b5_1_filing": bool(s["aff"] or fn_any.get(a))})
    return rows


# ---------------------------------------------------------------- universe + ticker mapping
def load_universe(path=None):
    """universe.csv -> list of dict(ticker, name, cik (int|None), in_sp500, in_ndx). Order = file order."""
    p = Path(path) if path else default_universe()
    if not p.exists():
        raise MTError(f"universe file missing: {p} (see tools/insider/universe.csv)")
    out = []
    for r in csv.DictReader(p.read_text(encoding="utf-8").splitlines()):
        t = (r.get("ticker") or "").strip().upper().replace(".", "-")
        if t:
            out.append({"ticker": t, "name": r.get("name", ""), "cik": _cik(r.get("cik")), "in_sp500": _truthy(r.get("in_sp500")),
                        "in_ndx": _truthy(r.get("in_ndx"))})
    return out


def sec_ticker_map():
    """{TICKER: cik} from SEC company_tickers.json (current symbols; dots as dashes)."""
    j = get_json("https://www.sec.gov/files/company_tickers.json", sec=True, ttl=86400)
    rows = list(j.values()) if isinstance(j, dict) else j
    out = {}
    for r in rows:
        out.setdefault(str(r["ticker"]).upper().replace(".", "-"), int(r["cik_str"]))
    return out


def _squash(name):
    return "".join(re.findall(r"[a-z0-9]+", (name or "").lower()))


def _name_match(uni_name, issuer_name):
    """First 6 squashed characters agree ('ExxonMobil' ~ 'EXXON MOBIL CORP', 'Walt Disney' ~ 'WALT DISNEY CO/')."""
    a, b = _squash(uni_name), _squash(issuer_name)
    return len(a) >= 4 and len(b) >= 4 and (b.startswith(a[:6]) or a.startswith(b[:6]))


def _days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def build_map(universe, sec_map, filed_symbols):
    """-> (cik_to_ticker {cik: primary ticker}, info {ticker: {cik, via, extra_ciks}}, unmapped [ticker], alts {primary: [other tickers sharing the CIK]}).
    Primary CIK, in order of evidence: SEC company_tickers.json (current symbol) -> the CIK column of the universe file -> the symbol AS FILED
    on Form 4s (the CIK with most filings). EXTRA CIKs (an issuer that re-incorporated or was reorganised under a new CIK keeps its ticker;
    e.g. old and new Exxon, Disney, BlackRock, Alphabet): any other CIK that filed under the same symbol (>= 3 filings) AND either its issuer
    name starts like the universe name (first 6 letters/digits), or its filing span is disjoint from and within 180 days of the primary CIK's
    span. These are CANDIDATES only: `prune_extras` then drops any candidate that shares fewer than 3 reporting owners with the primary
    CIK (a ticker handed from one company to an unrelated one, e.g. IR, CB, DOW, DOC, has no insiders in common). A second class of one issuer (GOOG/GOOGL) shares the CIK: the first-listed
    ticker is primary; the others are recorded in `alts`."""
    c2t, info, unmapped, alts = {}, {}, [], {}
    prim = {}
    for u in universe:                                       # pass 1: primary CIKs (an extra may never steal another ticker's primary CIK)
        t = u["ticker"]
        ck, via = sec_map.get(t), "sec_tickers"
        if ck is None and u.get("cik"):
            ck, via = u["cik"], "universe_cik"
        if ck is None and filed_symbols.get(t):
            ck, via = max(filed_symbols[t].items(), key=lambda kv: kv[1]["n"])[0], "filed_symbol"
        if ck is None:
            unmapped.append(t)
            continue
        info[t] = {"cik": ck, "via": via, "extra_ciks": []}
        if ck in c2t:
            alts.setdefault(c2t[ck], []).append(t)
        else:
            c2t[ck] = t
        prim[t] = ck
    taken = set(c2t)
    for u in universe:                                       # pass 2: candidate predecessor / alternate CIKs
        t = u["ticker"]
        if t not in info or c2t.get(info[t]["cik"]) != t:
            continue
        ck, extra = info[t]["cik"], []
        pe = (filed_symbols.get(t) or {}).get(ck)
        for c2, e in sorted((filed_symbols.get(t) or {}).items()):
            if c2 == ck or c2 in taken or e["n"] < 3:
                continue
            by_name = _name_match(u.get("name"), e["name"])
            adjacent = pe is not None and (e["last"] <= pe["first"] or pe["last"] <= e["first"]) and \
                min(abs(_days_between(e["last"], pe["first"])), abs(_days_between(pe["last"], e["first"]))) <= 180
            if by_name or adjacent:
                extra.append(c2)
        if u.get("cik") and u["cik"] != ck and u["cik"] not in extra and u["cik"] not in taken:
            extra.append(u["cik"])
        info[t]["extra_ciks"] = extra
        for c2 in extra:
            c2t.setdefault(c2, t)
    return c2t, info, unmapped, alts


def prune_extras(rows, info, c2t, min_common=3, max_overlap_days=30):
    """Keep an extra (predecessor) CIK only when (a) it shares >= min_common reporting-owner CIKs with the primary CIK of the same ticker
    (a reorganisation keeps its people; a symbol handed to an unrelated company does not) AND (b) its filing span overlaps the primary's by at
    most max_overlap_days (a predecessor ends where the successor starts; two issuers filing at the same time are different companies or
    co-registrants and would double count). When the primary CIK has no filings at all (a brand-new holding-company CIK) a candidate is kept.
    -> (rows, c2t, dropped {ticker: [cik]})."""
    owners, span = {}, {}
    for r in rows:
        c = r["issuer_cik"]
        owners.setdefault(c, set()).add(r["insider_cik"])
        a, b = span.get(c, (r["filing_date"], r["filing_date"]))
        span[c] = (min(a, r["filing_date"]), max(b, r["filing_date"]))
    dropped = {}
    for t, i in info.items():
        for c in list(i["extra_ciks"]):
            prim = owners.get(i["cik"])
            if not prim:
                continue
            ov = 0
            if i["cik"] in span and c in span:
                lo, hi = max(span[i["cik"]][0], span[c][0]), min(span[i["cik"]][1], span[c][1])
                ov = max(0, _days_between(lo, hi)) if lo <= hi else 0
            if len(prim & owners.get(c, set())) < min_common or ov > max_overlap_days:
                dropped.setdefault(t, []).append(c)
                i["extra_ciks"].remove(c)
                c2t.pop(c, None)
    keep = [r for r in rows if r["issuer_cik"] in c2t]
    return keep, c2t, dropped


# ---------------------------------------------------------------- table I/O
def _enc(r):
    out = []
    for k in FIELDS:
        v = r.get(k)
        out.append("" if v is None else ("1" if v is True else "0" if v is False else repr(v) if isinstance(v, float) else v))
    return out


def _dec(rec):
    r = {}
    for k in FIELDS:
        v = rec.get(k, "")
        if k in BOOLS:
            r[k] = v == "1"
        elif k in FLOATS:
            r[k] = _f(v)
        elif k in INTS:
            r[k] = int(v) if v else 1
        elif k in ("issuer_cik", "insider_cik"):
            r[k] = _cik(v)
        else:
            r[k] = v
    return r


def write_events(rows, path=None):
    p = Path(path) if path else events_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(FIELDS)
        for r in rows:
            w.writerow(_enc(r))
    tmp.replace(p)
    return p


def read_events(path=None):
    p = Path(path) if path else events_file()
    if not p.exists():
        raise MTError(f"no event table at {p}: run  mt insider-data build")
    with gzip.open(p, "rt", encoding="utf-8", newline="") as fh:
        return [_dec(r) for r in csv.DictReader(fh)]


def sort_key(r):
    return (r["filing_date"], r["accession"], r["insider_cik"] or 0, r["trans_date"], r["code"])


def build(qs=None, universe_path=None, refresh=False, log=None, out=None, zips=None, sec_map=None, universe=None):
    """Download (unless `zips` is given: {qname: path}), map, read every quarter, write the table and meta.json. -> meta dict."""
    uni = universe if universe is not None else load_universe(universe_path)
    if zips is None:
        have, missing = download(qs or quarters(), refresh=refresh, log=log)
        zips = {n: zip_dir() / f"{n}_form345.zip" for n in have}
    else:
        have, missing = sorted(zips), []
    want = {u["ticker"] for u in uni}
    parts = []
    for n in sorted(zips):
        with zipfile.ZipFile(zips[n]) as z:
            parts.append({s: c for s, c in scan_symbols(z).items() if s in want})
    filed = merge_symbols(parts)
    c2t, info, unmapped, alts = build_map(uni, sec_map if sec_map is not None else sec_ticker_map(), filed)
    rows, per_q = [], {}
    for n in sorted(zips):
        with zipfile.ZipFile(zips[n]) as z:
            part = read_quarter(z, c2t, n)
        per_q[n] = len(part)
        rows.extend(part)
        if log:
            log(f"{n}: {len(part)} rows")
    rows, c2t, dropped_extras = prune_extras(rows, info, c2t)
    rows.sort(key=sort_key)
    p = write_events(rows, out)
    fds = [r["filing_date"] for r in rows]
    meta = {"built_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "source": SRC, "quarters": sorted(zips),
            "quarters_missing": missing, "rows": len(rows), "filings": len({r["accession"] for r in rows}),
            "first_filing": min(fds) if fds else None, "last_filing": max(fds) if fds else None,
            "universe_tickers": len(uni), "mapped_tickers": len(info), "extra_ciks": {t: i["extra_ciks"] for t, i in info.items() if i["extra_ciks"]}, "extra_ciks_dropped_no_common_insiders": dropped_extras,
            "mapped_no_rows": sorted(t for t in info if t not in {r["ticker"] for r in rows} and t not in sum(alts.values(), [])), "mapped_issuers": len(c2t), "unmapped": sorted(unmapped),
            "alt_class_tickers": alts, "map_via": {v: sum(1 for i in info.values() if i["via"] == v) for v in {i["via"] for i in info.values()}},
            "rows_per_quarter": per_q, "issuers_with_rows": len({r["issuer_cik"] for r in rows}),
            "survivorship_caveat": "universe = CURRENT index constituents (survivorship-biased)"}
    mp = Path(out).with_name("meta.json") if out else meta_file()
    mp.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


# ---------------------------------------------------------------- point-in-time view
def _gkey(r):
    d = r["orig_filing_date"] if r["is_amendment"] and r["orig_filing_date"] else r["filing_date"]
    return (r["issuer_cik"], r["insider_cik"], d, r["trans_date"], r["code"], r["security"])


def asof_view(rows, asof):
    """What was knowable at the close of `asof` (ISO date): rows filed on or before it; an original row is replaced by the lines of the
    latest 4/A filed on or before `asof` for the same (issuer, owner, original filing date, trans date, code, security). A 4/A that has no
    original in the data (orphan) simply stands. Each returned row is a copy with `eff_date`: the filing date at which this information
    FIRST appeared (the original's filing date for a replacing 4/A, else the row's own filing date). Pure function of (rows, asof): never
    reads a later filing."""
    groups = {}
    for r in rows:
        if r["filing_date"] <= asof:
            groups.setdefault(_gkey(r), []).append(r)
    out = []
    for g in groups.values():
        am = [r for r in g if r["is_amendment"]]
        orig = [r for r in g if not r["is_amendment"]]
        if am:
            latest = max((r["filing_date"], r["accession"]) for r in am)
            eff = min(r["filing_date"] for r in orig) if orig else None
            out.extend({**r, "eff_date": eff or r["filing_date"]} for r in am if (r["filing_date"], r["accession"]) == latest)
        else:
            out.extend({**r, "eff_date": r["filing_date"]} for r in orig)
    out.sort(key=sort_key)
    return out


# ---------------------------------------------------------------- signal tags (verdicts of the locked protocol I1)
def load_results():
    for p in results_files():
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(j, dict) and j.get("signals"):
                return j
        except (OSError, ValueError):
            continue
    return None


def _p_txt(p):
    return "n/a" if p is None else f"{p:.2f}" if p >= 0.005 else "<0.01"


def signal_tags(sym, results=None):
    """-> list of one-line verdict strings, one per signal of the locked I1 protocol, e.g.
    'I-A cluster buy: NO-EDGE OOS (n=212, p=0.41)'. n = unseen events, p = one-sided bootstrap p of the unseen mean. [] when the
    protocol results are not available. Verdicts are about the signal on the whole tested universe, not about `sym`."""
    res = results if results is not None else load_results()
    if not res:
        return []
    out = []
    for key in sorted(res["signals"]):
        s = res["signals"][key]
        u = s.get("unseen") or {}
        out.append(f"{key} {s.get('label', '')}: {s.get('verdict', '?')} (n={u.get('n', 0)}, p={_p_txt(u.get('p'))})")
    return out


def signal_tag(sym, results=None):
    """One line for `mt insider`: the signal verdicts joined by '; ' ('' when no results). Mentions when `sym` is outside the tested universe."""
    res = results if results is not None else load_results()
    tags = signal_tags(sym, res)
    if not tags:
        return ""
    line = "; ".join(tags)
    uni = {t.upper() for t in (res.get("universe_tickers") or [])}
    s = (sym or "").upper().replace(".", "-")
    if uni and s not in uni:
        line += " [symbol not in tested universe]"
    return f"Insider signal tests (I1, OOS, survivorship-biased universe): {line}"


# ---------------------------------------------------------------- CLI
def run_build(args):
    qs = quarters(start=parse_q(args.start)) if args.start else quarters()
    meta = build(qs=qs, universe_path=args.universe, refresh=args.refresh, log=lambda m: print(m, file=sys.stderr))
    emit(args, {**meta, "source": SRC, "as_of": meta["last_filing"], "retrieved_utc": meta["built_utc"], "warnings": []}, _render_status)


def status_data():
    zs = sorted(p.name[:6] for p in zip_dir().glob("*_form345.zip")) if zip_dir().exists() else []
    meta = None
    try:
        meta = json.loads(meta_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    warns = []
    if not meta:
        warns.append("no event table built: run  mt insider-data build")
    elif meta.get("unmapped"):
        warns.append(f"{len(meta['unmapped'])} universe tickers could not be mapped to an issuer CIK")
    return {"zip_dir": str(zip_dir()), "zips_cached": zs, "table": str(events_file()) if events_file().exists() else None, "meta": meta,
            "source": SRC, "as_of": (meta or {}).get("last_filing"), "retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "warnings": warns}


def _render_status(d):
    m = d.get("meta") if "meta" in d else d
    header("insider-data status")
    print(f"zips cached: {len(d.get('zips_cached', [])) or len(m.get('quarters', []))}  ({zip_dir()})")
    if not m:
        print("no event table built")
    else:
        print(f"table: {m['rows']:,} rows, {m['filings']:,} Form 4/4A filings, {m['first_filing']} .. {m['last_filing']}")
        print(f"quarters: {m['quarters'][0]}..{m['quarters'][-1]} ({len(m['quarters'])})" + (f"; not published: {', '.join(m['quarters_missing'])}" if m.get("quarters_missing") else ""))
        print(f"universe: {m['universe_tickers']} tickers -> {m['mapped_tickers']} mapped to {m['mapped_issuers']} issuers ({m['issuers_with_rows']} with filings); via {m['map_via']}")
        print(f"unmapped ({len(m['unmapped'])}): {' '.join(m['unmapped']) or '-'}")
        print(f"note: {m['survivorship_caveat']}")
    for w in d.get("warnings", []):
        print(f"  ! {w}")
    print(f"\nSource: {SRC} | as of {d.get('as_of')}")


def run_status(args):
    emit(args, status_data(), _render_status)


def run_events(args):
    rows = read_events()
    s = args.symbol.upper().replace(".", "-")
    cutoff = (date.today() - timedelta(days=args.days)).isoformat()
    sel = [r for r in rows if r["ticker"] == s and r["filing_date"] >= cutoff and (not args.code or r["code"] == args.code.upper())
           and (args.all_owners or r["primary"])]
    sel.sort(key=sort_key, reverse=True)
    data = {"ticker": s, "days": args.days, "count": len(sel), "events": sel[:args.n], "source": SRC,
            "as_of": max((r["filing_date"] for r in rows), default=None), "retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "warnings": [] if sel else [f"no rows for {s} in the last {args.days} days (table covers up to its as_of date)"]}

    def render(d):
        header(f"{d['ticker']} Form 4 events (point-in-time, by filing date)")
        rows_ = [{"filed": r["filing_date"], "tx": r["trans_date"], "insider": r["insider"][:22],
                  "role": ("CEO " if r["is_ceo"] else "") + ("CFO " if r["is_cfo"] else "") + ("Dir " if r["is_director"] else "") + ("Off " if r["is_officer"] else "") + ("10% " if r["is_10pct"] else ""),
                  "code": r["code"] + ("/A" if r["is_amendment"] else ""), "shares": fmt_num(r["shares"], 0), "price": "-" if r["price"] is None else f"{r['price']:.2f}",
                  "value": fmt_num(r["value"], 0), "after": fmt_num(r["owned_after"], 0), "plan": "10b5-1" if r["plan_10b5_1"] else ("10b5-1?" if r["plan_10b5_1_filing"] else "")}
                 for r in d["events"]]
        table(rows_, ["filed", "tx", "insider", "role", "code", "shares", "price", "value", "after", "plan"], right=("shares", "price", "value", "after"))
        print(f"\n{len(d['events'])} of {d['count']} rows. Universe is current index constituents (survivorship-biased).")
        for w in d["warnings"]:
            print(f"  ! {w}")
        print(f"\nSource: {SRC} | as of {d['as_of']}")

    emit(args, data, render)


def register(sub):
    p = sub.add_parser("insider-data", help="point-in-time Form 4 event table from the SEC bulk data sets (build | status | events SYM)")
    s2 = p.add_subparsers(dest="idcmd", metavar="build|status|events")
    b = s2.add_parser("build", help="download the quarterly zips (cached) and build the event table for the universe")
    b.add_argument("--from", dest="start", help="first quarter, e.g. 2014q1 (default 2014q1)")
    b.add_argument("--universe", help="universe csv (default tools/insider/universe.csv)")
    b.add_argument("--refresh", action="store_true", help="re-download cached zips")
    b.add_argument("--json", action="store_true")
    b.set_defaults(func=run_build)
    st = s2.add_parser("status", help="cache, table, coverage and unmapped names")
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=run_status)
    e = s2.add_parser("events", help="a symbol's rows from the built table (primary owner rows unless --all-owners)")
    e.add_argument("symbol")
    e.add_argument("--days", type=int, default=365)
    e.add_argument("--code", help="transaction code filter, e.g. P")
    e.add_argument("-n", type=int, default=40)
    e.add_argument("--all-owners", action="store_true")
    e.add_argument("--json", action="store_true")
    e.set_defaults(func=run_events)
    p.set_defaults(func=lambda a: p.print_help())
