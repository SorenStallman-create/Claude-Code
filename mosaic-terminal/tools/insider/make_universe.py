"""Build tools/insider/universe.csv = current S&P 500 union Nasdaq-100 from keyless public pages.
Sources: Wikipedia 'List of S&P 500 companies' (table#constituents, has CIK), Wikipedia 'List of NASDAQ-100 companies' (table#constituents),
cross-check/union with api.nasdaq.com list-type/nasdaq100 (index sponsor's own site, newer than the Wikipedia edit).
Run: MT_CONTACT=you@example.com python tools/insider/make_universe.py"""
import csv, json, re, sys
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mt.core import get

OUT = Path(__file__).resolve().parent / "universe.csv"
SP = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NDX = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
NAPI = "https://api.nasdaq.com/api/quote/list-type/nasdaq100"


class Tab(HTMLParser):
    """Rows of the table with the given id: list of lists of cell text."""
    def __init__(self, tid):
        super().__init__(); self.tid, self.on, self.depth, self.rows, self.cell = tid, False, 0, [], None
    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "table":
            if a.get("id") == self.tid: self.on = True
            if self.on: self.depth += 1
        elif self.on and tag == "tr": self.rows.append([])
        elif self.on and tag in ("td", "th"): self.cell = []
    def handle_endtag(self, tag):
        if tag == "table" and self.on:
            self.depth -= 1
            if self.depth == 0: self.on = False
        elif self.on and tag in ("td", "th") and self.cell is not None:
            self.rows[-1].append(re.sub(r"\s+", " ", unescape("".join(self.cell))).strip()); self.cell = None
    def handle_data(self, d):
        if self.on and self.cell is not None: self.cell.append(d)


def table(url):
    t = get(url, ttl=3600)
    edited = (re.findall(r"last edited on ([^<]{0,30}?)(?:,| at)", t) or ["?"])[0]
    p = Tab("constituents"); p.feed(t)
    return p.rows, edited


def norm(s):
    return s.strip().upper().replace(".", "-")


def main():
    sp, sp_ed = table(SP)
    h = sp[0]; iS, iN, iC = h.index("Symbol"), h.index("Security"), h.index("CIK")
    spx = {norm(r[iS]): (r[iN], int(r[iC]) if r[iC].strip().isdigit() else None) for r in sp[1:] if len(r) > iC and r[iS]}
    nd, nd_ed = table(NDX)
    h = nd[0]; iT, iN2 = h.index("Ticker"), h.index("Company")
    ndx_w = {norm(r[iT]): r[iN2] for r in nd[1:] if len(r) > iN2 and r[iT]}
    napi = json.loads(get(NAPI, ttl=3600))
    ndx_n = {norm(r["symbol"]): r["companyName"] for r in napi["data"]["data"]["rows"]}
    napi_date = napi["data"].get("date")
    ndx = {**ndx_w, **{k: v for k, v in ndx_n.items() if k not in ndx_w}}
    rows = []
    for t in list(spx) + [t for t in ndx if t not in spx]:
        src = [s for s, d in (("wiki_sp500", spx), ("wiki_ndx", ndx_w), ("nasdaq_api_ndx", ndx_n)) if t in d]
        rows.append({"ticker": t, "name": (spx.get(t) or (ndx[t], None))[0], "cik": (spx.get(t) or (0, None))[1] or "", "in_sp500": int(t in spx),
                     "in_ndx": int(t in ndx), "sources": "+".join(src), "asof": date.today().isoformat()})
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, list(rows[0])); w.writeheader(); w.writerows(rows)
    meta = {"retrieved": date.today().isoformat(), "wiki_sp500_last_edited": sp_ed, "wiki_ndx_last_edited": nd_ed, "nasdaq_api_date": napi_date,
            "n_sp500": len(spx), "n_ndx_wiki": len(ndx_w), "n_ndx_api": len(ndx_n), "n_ndx_union": len(ndx), "n_union": len(rows),
            "ndx_only_in_wiki": sorted(set(ndx_w) - set(ndx_n)), "ndx_only_in_api": sorted(set(ndx_n) - set(ndx_w)),
            "caveat": "CURRENT constituents applied to 2014-2026 history: survivorship-biased"}
    OUT.with_name("universe.meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
