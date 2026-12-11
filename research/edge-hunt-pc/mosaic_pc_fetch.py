#!/usr/bin/env python3
"""mosaic_pc_fetch.py: download daily prices and (optionally) Form 4 insider purchases.

Python 3 standard library only. No accounts, no keys. Sends only generic requests.

Step 1 (default): daily prices 2005-01-01 to today for every ticker in universe_1500.json,
                  plus SPY and QQQ, from Yahoo's public chart API. One CSV per ticker
                  in out/prices/.
Step 2 (flag --form4): Form 4 filings 2010 to today from SEC EDGAR. Keeps only
                  non-derivative open-market purchases (transaction code P, acquired A)
                  and writes out/form4/insider_P.csv.

Run from the folder that holds this file (see README_STEPS.md):
    python mosaic_pc_fetch.py                  step 1 only
    python mosaic_pc_fetch.py --form4          step 1, then step 2
    python mosaic_pc_fetch.py --form4-only     step 2 only
    python mosaic_pc_fetch.py --selftest       offline check of the parsers

Re-running is safe: finished tickers and filings are skipped. Ctrl+C stops cleanly.
"""

import argparse
import csv
import datetime as dt
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
UNIVERSE_FILE = os.path.join(HERE, "universe_1500.json")
OUT = os.path.join(HERE, "out")
PRICE_DIR = os.path.join(OUT, "prices")
FORM4_DIR = os.path.join(OUT, "form4")
IDX_DIR = os.path.join(FORM4_DIR, "index")
LOG_DIR = os.path.join(OUT, "logs")
LOG_FILE = os.path.join(LOG_DIR, "run_log.txt")

USER_AGENT = "research-client/1.0 contact: none"
PRICE_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%s"
PRICE_RATE = 2.0          # requests per second to Yahoo
SEC_RATE = 8.0            # requests per second to SEC (SEC allows 10)
EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
SEC_ARCHIVE = "https://www.sec.gov/Archives/edgar/data"
EXTRA_TICKERS = ["SPY", "QQQ"]
PRICE_START_YEAR = 2005
PRICE_COLS = ["date", "open", "high", "low", "close", "adjclose", "volume"]
FORM4_START_DEFAULT = "2010-01-01"
FORM4_COLS = ["filing_date", "issuer_cik", "ticker", "insider_cik", "shares", "price",
              "tx_date", "plan_10b5_1", "accession"]

RESERVED_NAMES = ({"CON", "PRN", "AUX", "NUL"}
                  | {"COM%d" % i for i in range(1, 10)}
                  | {"LPT%d" % i for i in range(1, 10)})
SAFE_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")


class FetchError(Exception):
    pass


# ---------------------------------------------------------------- helpers

def log(msg):
    line = "%s  %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line.encode("ascii", "replace").decode("ascii"), flush=True)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def fmt_secs(s):
    s = int(max(0, s))
    if s >= 86400:
        return "%dd %dh" % (s // 86400, (s % 86400) // 3600)
    if s >= 3600:
        return "%dh %dm" % (s // 3600, (s % 3600) // 60)
    return "%dm %ds" % (s // 60, s % 60)


def safe_name(sym):
    s = "".join(c if c in SAFE_CHARS else "_" for c in sym)
    if s.upper() in RESERVED_NAMES:
        s = "x_" + s
    return s or "_empty"


def read_lines(path):
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        return set(line.strip() for line in f if line.strip())


def write_json_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def weekdays(start, end):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += dt.timedelta(days=1)


class Throttle:
    """Spaces calls so that no more than per_sec calls happen per second."""

    def __init__(self, per_sec):
        self.gap = 1.0 / per_sec
        self.last = 0.0

    def wait(self):
        d = self.last + self.gap - time.monotonic()
        if d > 0:
            time.sleep(d)
        self.last = time.monotonic()


def http_get(url, throttle, tries=4):
    """Return (status, body). Status 0 means a network failure after all tries."""
    status = 0
    for i in range(tries):
        throttle.wait()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:          # must come before URLError
            status = e.code
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(10 * (i + 1))
                continue
            return e.code, b""
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError,
                ConnectionError, OSError):
            status = 0
            if i < tries - 1:
                time.sleep(5 * (i + 1))
                continue
            return 0, b""
    return status, b""


# ---------------------------------------------------------------- step 1: prices

def load_universe():
    if not os.path.exists(UNIVERSE_FILE):
        raise SystemExit("Cannot find universe_1500.json next to this script. "
                         "Put it in the same folder as mosaic_pc_fetch.py.")
    with open(UNIVERSE_FILE, encoding="utf-8") as f:
        rows = json.load(f)
    syms, seen = [], set()
    for r in rows:
        s = str(r.get("symbol", "")).strip().upper()
        if s and s not in seen:
            seen.add(s)
            syms.append(s)
    for extra in EXTRA_TICKERS:
        if extra not in seen:
            seen.add(extra)
            syms.append(extra)
    return syms


def price_query():
    start = int(dt.datetime(PRICE_START_YEAR, 1, 1, tzinfo=dt.timezone.utc).timestamp())
    tomorrow = dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=1)
    end = int(dt.datetime(tomorrow.year, tomorrow.month, tomorrow.day,
                          tzinfo=dt.timezone.utc).timestamp())
    return "?period1=%d&period2=%d&interval=1d&events=div,split" % (start, end)


def _at(arr, i):
    if i >= len(arr) or arr[i] is None:
        return ""
    return arr[i]


def parse_chart(body):
    """Turn a Yahoo chart answer into CSV rows. Returns [] when there is no data."""
    j = json.loads(body.decode("utf-8"))
    res = (j.get("chart") or {}).get("result")
    if not res:
        return []
    r = res[0]
    ts = r.get("timestamp") or []
    ind = r.get("indicators") or {}
    q = (ind.get("quote") or [{}])[0]
    adj = ((ind.get("adjclose") or [{}])[0]).get("adjclose") or []
    o, h, lo = q.get("open") or [], q.get("high") or [], q.get("low") or []
    c, v = q.get("close") or [], q.get("volume") or []
    rows = []
    for i, t in enumerate(ts):
        day = dt.datetime.fromtimestamp(int(t), dt.timezone.utc).date().isoformat()
        rows.append([day, _at(o, i), _at(h, i), _at(lo, i), _at(c, i), _at(adj, i), _at(v, i)])
    return rows


def fetch_price(sym, query, throttle):
    """Return (outcome, detail). outcome is ok, nodata or error. Writes the CSV on ok."""
    ysym = urllib.parse.quote(sym.replace(".", "-"), safe="-")
    st, body = http_get(PRICE_URL % ysym + query, throttle)
    if st in (404, 422):
        return "nodata", "HTTP %d" % st
    if st != 200:
        return "error", "HTTP %d" % st
    try:
        rows = parse_chart(body)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return "error", "unreadable answer"
    if not rows:
        return "nodata", "no rows"
    path = os.path.join(PRICE_DIR, safe_name(sym) + ".csv")
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(PRICE_COLS)
        w.writerows(rows)
    os.replace(tmp, path)
    return "ok", "%d rows" % len(rows)


def download_prices():
    syms = load_universe()
    os.makedirs(PRICE_DIR, exist_ok=True)
    done_file = os.path.join(PRICE_DIR, "_done.txt")
    nodata_file = os.path.join(PRICE_DIR, "_no_data.txt")
    done = read_lines(done_file)
    query = price_query()
    throttle = Throttle(PRICE_RATE)
    pending = [s for s in syms if s not in done]
    log("STEP 1 (prices): %d tickers in list, %d already finished, %d to download."
        % (len(syms), len(syms) - len(pending), len(pending)))
    log("Expected time: about %d minutes at 2 requests per second." % (len(pending) // 110 + 1))

    counts = {"ok": 0, "nodata": 0, "error": 0}
    still_failed = pending
    with open(done_file, "a", encoding="utf-8") as df, \
            open(nodata_file, "a", encoding="utf-8") as nf:
        for attempt in (1, 2):
            if not still_failed:
                break
            if attempt == 2:
                log("Retrying %d tickers that failed, after a 60 second pause." % len(still_failed))
                time.sleep(60)
            failed = []
            total = len(still_failed)
            for n, sym in enumerate(still_failed, 1):
                try:
                    outcome, detail = fetch_price(sym, query, throttle)
                except OSError as e:
                    outcome, detail = "error", "file error: %s" % e
                counts[outcome] += 1
                if outcome == "error":
                    failed.append(sym)
                else:
                    df.write(sym + "\n")
                    df.flush()
                    if outcome == "nodata":
                        nf.write(sym + "\n")
                        nf.flush()
                log("[%d/%d] %s: %s (%s)" % (n, total, sym, outcome, detail))
            still_failed = failed

    if still_failed:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "price_errors.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(still_failed) + "\n")
    log("STEP 1 finished: ok=%d no_data=%d still_failed=%d (failed list: out/logs/price_errors.txt)"
        % (counts["ok"], counts["nodata"], len(still_failed)))


# ---------------------------------------------------------------- step 2: Form 4

def index_day(day, throttle, path):
    """Ask EDGAR full-text search for the Form 4 filings of one day and save them as JSON."""
    rows, frm, total = [], 0, None
    d = day.isoformat()
    while total is None or frm < min(total, 10000):
        q = urllib.parse.urlencode({"forms": "4", "startdt": d, "enddt": d,
                                    "size": 100, "from": frm})
        st, body = http_get(EFTS_URL + "?" + q, throttle)
        if st != 200:
            raise FetchError("search returned HTTP %s" % st)
        try:
            hits = json.loads(body.decode("utf-8"))["hits"]
            total = int(hits["total"]["value"])
            items = hits["hits"]
        except (ValueError, KeyError, TypeError):
            raise FetchError("search answer could not be read")
        if not items:
            break
        for hit in items:
            src = hit.get("_source") or {}
            form = str(src.get("form", src.get("file_type", "4"))).strip().upper()
            _, _, fn = str(hit.get("_id", "")).partition(":")
            if form != "4" or not fn.lower().endswith(".xml") or not src.get("adsh"):
                continue
            rows.append({"adsh": src["adsh"], "xml": fn, "ciks": src.get("ciks") or [],
                         "file_date": src.get("file_date") or d})
        frm += 100
    if total and total > 10000:
        log("WARNING: %d filings on %s; only the first 10000 were listed." % (total, d))
    seen, uniq = set(), []
    for r in rows:
        k = (r["adsh"], r["xml"])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    write_json_atomic(path, uniq)
    return len(uniq)


def _strip_ns(root):
    for el in root.iter():
        if "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def _t(el, path):
    x = el.find(path) if el is not None else None
    return x.text.strip() if x is not None and x.text else ""


def _v(el, path):
    return _t(el, path + "/value")


def _num(s):
    try:
        return float(s.replace(",", "")) if s else ""
    except ValueError:
        return ""


def parse_form4(xml_bytes, row):
    """Return one dict per non-derivative P (bought) row, acquired A."""
    root = _strip_ns(ET.fromstring(xml_bytes))
    issuer = root.find("issuer")
    issuer_cik = _t(issuer, "issuerCik").zfill(10) if issuer is not None else ""
    ticker = _t(issuer, "issuerTradingSymbol") if issuer is not None else ""
    raw_owner_ciks = [_t(o, "reportingOwnerId/rptOwnerCik") for o in root.findall("reportingOwner")]
    owners = sorted(c.zfill(10) for c in raw_owner_ciks if c)
    footnote_text = " ".join((f.text or "") for f in root.iter("footnote")).lower()
    plan = "1" if "10b5-1" in footnote_text else "0"
    table = root.find("nonDerivativeTable")
    if table is None:
        return []
    out = []
    for tx in table.findall("nonDerivativeTransaction"):
        if _t(tx, "transactionCoding/transactionCode") != "P":
            continue
        if _v(tx, "transactionAmounts/transactionAcquiredDisposedCode") != "A":
            continue
        out.append({
            "filing_date": row.get("file_date", ""),
            "issuer_cik": issuer_cik,
            "ticker": ticker,
            "insider_cik": "|".join(owners),
            "shares": _num(_v(tx, "transactionAmounts/transactionShares")),
            "price": _num(_v(tx, "transactionAmounts/transactionPricePerShare")),
            "tx_date": _v(tx, "transactionDate"),
            "plan_10b5_1": plan,
            "accession": row.get("adsh", ""),
        })
    return out


def fetch_filing(row, throttle):
    """Return (outcome, records). outcome is ok, gone (nothing to keep) or retry."""
    acc = str(row.get("adsh", "")).replace("-", "")
    xml_name = str(row.get("xml", ""))
    ciks = [str(c) for c in row.get("ciks", []) if str(c).strip().isdigit()]
    cands = (ciks[-1:] + ciks[:-1])[:3]
    if not cands or not acc or not xml_name:
        return "gone", []
    statuses, body = [], b""
    for c in cands:
        url = "%s/%d/%s/%s" % (SEC_ARCHIVE, int(c), acc, urllib.parse.quote(xml_name))
        st, body = http_get(url, throttle, tries=3)
        statuses.append(st)
        if st == 200:
            break
    if 200 not in statuses:
        if all(s == 404 for s in statuses):
            return "gone", []
        return "retry", []
    try:
        return "ok", parse_form4(body, row)
    except ET.ParseError:
        return "gone", []


def run_index(start, end):
    os.makedirs(IDX_DIR, exist_ok=True)
    throttle = Throttle(SEC_RATE)
    today = dt.date.today()
    days = list(weekdays(start, end))
    log("STEP 2 (Form 4) index: %d weekdays from %s to %s." % (len(days), start, end))
    bad = []
    for n, d in enumerate(days, 1):
        path = os.path.join(IDX_DIR, d.isoformat() + ".json")
        recent = d > today - dt.timedelta(days=3)   # late filings can still arrive
        if os.path.exists(path) and not recent:
            continue
        try:
            index_day(d, throttle, path)
        except FetchError as e:
            bad.append(d.isoformat())
            log("  index %s failed (%s); it will be retried on the next run" % (d, e))
        if n % 200 == 0 or n == len(days):
            log("  index progress: %d of %d weekdays" % (n, len(days)))
    if bad:
        log("STEP 2 index: %d days failed. Run again later to retry them." % len(bad))


def _index_rows(files):
    for f in files:
        with open(os.path.join(IDX_DIR, f), encoding="utf-8") as fh:
            for row in json.load(fh):
                yield str(row.get("adsh", "")) + "|" + str(row.get("xml", "")), row


def run_fetch():
    os.makedirs(FORM4_DIR, exist_ok=True)
    done_file = os.path.join(FORM4_DIR, "_done.txt")
    csv_path = os.path.join(FORM4_DIR, "insider_P.csv")
    done = read_lines(done_file)
    files = sorted(f for f in os.listdir(IDX_DIR) if f.endswith(".json"))
    total = 0
    for f in files:
        with open(os.path.join(IDX_DIR, f), encoding="utf-8") as fh:
            total += len(json.load(fh))
    log("STEP 2 (Form 4) download: %d filings listed in %d days, %d already done."
        % (total, len(files), len(done)))
    log("This step downloads one SEC file per filing. It is the long part: expect days.")
    throttle = Throttle(SEC_RATE)
    new_file = not os.path.exists(csv_path)
    stats = {"ok": 0, "gone": 0, "retry": 0, "purchases": 0}
    checked, t0 = 0, time.time()
    retry_rows = []
    with open(csv_path, "a", newline="", encoding="utf-8") as cf, \
            open(done_file, "a", encoding="utf-8") as df:
        w = csv.DictWriter(cf, fieldnames=FORM4_COLS, extrasaction="ignore")
        if new_file:
            w.writeheader()
            cf.flush()
        for pass_no in (1, 2):
            if pass_no == 1:
                work = _index_rows(files)
            else:
                if not retry_rows:
                    break
                log("Retrying %d filings with temporary errors, after a 60 second pause."
                    % len(retry_rows))
                time.sleep(60)
                work, retry_rows = retry_rows, []
            for key, row in work:
                if key in done:
                    continue
                checked += 1
                outcome, recs = fetch_filing(row, throttle)
                if outcome == "retry":
                    stats["retry"] += 1
                    retry_rows.append((key, row))
                else:
                    for r in recs:
                        w.writerow(r)
                    cf.flush()
                    df.write(key + "\n")
                    df.flush()
                    done.add(key)
                    stats[outcome] += 1
                    stats["purchases"] += len(recs)
                if checked % 500 == 0:
                    rate = checked / max(1e-6, time.time() - t0)
                    eta = (total - len(done)) / max(1e-6, rate)
                    log("  Form 4: %d filings done, purchases=%d, temp errors=%d, %.1f/s, about %s left"
                        % (len(done), stats["purchases"], stats["retry"], rate, fmt_secs(eta)))
    log("STEP 2 finished: filings ok=%d, not found=%d, still failing=%d, purchases written=%d"
        % (stats["ok"], stats["gone"], len(retry_rows), stats["purchases"]))
    log("Output: out/form4/insider_P.csv")


def run_form4(start, end):
    run_index(start, end)
    run_fetch()


# ---------------------------------------------------------------- selftest

SELFTEST_XML = b"""<?xml version="1.0"?>
<ownershipDocument>
  <periodOfReport>2019-01-02</periodOfReport>
  <issuer><issuerCik>0000123456</issuerCik><issuerName>EXAMPLE CO</issuerName>
    <issuerTradingSymbol>EXM</issuerTradingSymbol></issuer>
  <reportingOwner>
    <reportingOwnerId><rptOwnerCik>0000999001</rptOwnerCik><rptOwnerName>EXAMPLE OWNER</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isDirector>1</isDirector><isOfficer>0</isOfficer>
      <isTenPercentOwner>0</isTenPercentOwner><officerTitle></officerTitle></reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2018-12-28</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>1,000</value></transactionShares>
        <transactionPricePerShare><value>2.50</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2018-12-28</value></transactionDate>
      <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>200</value></transactionShares>
        <transactionPricePerShare><value>2.60</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
  <footnotes><footnote id="F1">Purchase made under a 10b5-1 trading plan.</footnote></footnotes>
</ownershipDocument>
"""


def selftest():
    recs = parse_form4(SELFTEST_XML, {"adsh": "0000000000-19-000001", "file_date": "2019-01-03"})
    assert len(recs) == 1, recs
    r = recs[0]
    assert r["issuer_cik"] == "0000123456" and r["ticker"] == "EXM", r
    assert r["insider_cik"] == "0000999001", r
    assert r["shares"] == 1000.0 and r["price"] == 2.5 and r["plan_10b5_1"] == "1", r
    assert r["filing_date"] == "2019-01-03" and r["tx_date"] == "2018-12-28", r
    rows = parse_chart(b'{"chart":{"result":[{"timestamp":[1546300800],"indicators":'
                       b'{"quote":[{"open":[1.0],"high":[2.0],"low":[0.5],"close":[1.5],'
                       b'"volume":[100]}],"adjclose":[{"adjclose":[1.4]}]}}],"error":null}}')
    assert rows == [["2019-01-01", 1.0, 2.0, 0.5, 1.5, 1.4, 100]], rows
    assert parse_chart(b'{"chart":{"result":null,"error":{"code":"Not Found"}}}') == []
    assert safe_name("CON") == "x_CON" and safe_name("BRK.B") == "BRK.B"
    print("selftest OK (synthetic data only, no network used)")


# ---------------------------------------------------------------- main

def parse_date(s):
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise SystemExit("Date must look like 2010-01-01, got: %s" % s)


def main():
    ap = argparse.ArgumentParser(description="Download prices (step 1) and Form 4 purchases (step 2).")
    ap.add_argument("--form4", action="store_true",
                    help="also run step 2 (Form 4 insider purchases). Very long.")
    ap.add_argument("--form4-only", action="store_true", help="run only step 2, skip prices")
    ap.add_argument("--form4-start", default=FORM4_START_DEFAULT, help="default 2010-01-01")
    ap.add_argument("--form4-end", default=None, help="default today")
    ap.add_argument("--selftest", action="store_true", help="offline check, no downloads")
    a = ap.parse_args()

    if a.selftest:
        selftest()
        return 0

    start = parse_date(a.form4_start)
    end = parse_date(a.form4_end) if a.form4_end else dt.date.today()
    if start > end:
        raise SystemExit("--form4-start is after --form4-end")

    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    log("mosaic_pc_fetch started. Output folder: %s" % OUT)
    try:
        if not a.form4_only:
            download_prices()
        if a.form4 or a.form4_only:
            run_form4(start, end)
    except KeyboardInterrupt:
        log("Stopped by Ctrl+C. Run the same command again to continue where it stopped.")
        return 1
    except FetchError as e:
        log("STOPPED: %s. Run the same command again later." % e)
        return 1
    log("All done in %s." % fmt_secs(time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
