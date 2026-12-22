"""Amon Sûl, offline. Nothing here touches a network or a real holdings file."""
import datetime as dt
import json
import shutil
import subprocess
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import pytest

from mt.amon import api, fineprint, funds, history, mac, storms, store, watch
from mt.errors import MTError

ROOT = Path(__file__).resolve().parents[1]


def series(closes, end="2026-12-21", sym="X"):
    n = len(closes)
    last = np.datetime64(end)
    days = np.array([d for d in np.arange(last - np.timedelta64(2 * n, "D"), last + np.timedelta64(1, "D")) if (d.astype(object).weekday() < 5)])[-n:]
    a = np.asarray(closes, float)
    return {"symbol": sym, "dates": days, "close": a, "adj": a.copy(), "meta": {"currency": "USD"}, "warnings": []}


def walk(n=400, seed=1, size=0.01, market=None, beta=0.0):
    r = np.random.default_rng(seed).normal(0, size, n)
    if market is not None:
        r = r + beta * market
    return r, 100 * np.cumprod(1 + r)


# ---------------------------------------------------------------- the private file
def test_book_round_trip_drops_unknown_keys_and_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path))
    assert store.load() == store.empty()
    saved = store.save({"positions": [{"sym": "brk.b", "shares": "2.5", "cost": 400, "bought": "2025-01-02", "why": " x ", "account": "SECRET"}], "seen": "2026-01-01", "evil": 1})
    p = saved["positions"][0]
    assert (p["sym"], p["shares"], p["why"]) == ("BRK-B", 2.5, "x")
    text = store.path().read_text(encoding="utf-8")
    assert "SECRET" not in text and "evil" not in text and store.load() == saved


@pytest.mark.parametrize("row", [{"sym": "A B", "shares": 1}, {"sym": "A", "shares": 0}, {"sym": "A", "shares": "NaN"}, {"sym": "A", "shares": True},
                                 {"sym": "A", "shares": 1, "bought": "2999-01-01"}, {"sym": "A", "shares": 1, "cost": -1}, {"sym": "<script>", "shares": 1}])
def test_book_refuses_bad_rows(row):
    with pytest.raises(MTError):
        store.clean({"positions": [row]})


def test_unreadable_book_is_reported_and_never_silently_replaced(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path))
    f = store.path()
    f.parent.mkdir(parents=True)
    f.write_text("{not json", encoding="utf-8")
    with pytest.raises(MTError, match="could not be read"):
        store.load()
    store.save({"positions": []})
    kept = list(f.parent.glob("*.unreadable-*"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "{not json"


# ---------------------------------------------------------------- funds
def test_company_names_match_across_spellings_but_never_by_guess():
    listed = {}
    for cik, title in ((1, "AMAZON COM INC"), (2, "O REILLY AUTOMOTIVE INC"), (3, "SCHWAB CHARLES CORP"), (4, "HORTON D R INC /DE/"), (5, "VERTEX PHARMACEUTICALS INC / MA"),
                       (6, "TARGET CORP"), (7, "Target Group Inc."), (8, "COCA COLA CO"), (9, "US BANCORP \\DE\\")):
        for i, k in enumerate(funds.keys(title)):
            listed.setdefault((i if not k.startswith("~") else 2, k), []).append(cik)
    names = {k: v[0] for k, v in listed.items() if len(set(v)) == 1}
    for text, cik in (("Amazon.com, Inc.", 1), ("O'Reilly Automotive Inc", 2), ("Charles Schwab Corp/The", 3), ("DR Horton Inc", 4), ("Vertex Pharmaceuticals Inc.", 5),
                      ("Target Corp", 6), ("Coca-Cola Co/The", 8), ("US Bancorp", 9), ("Some Other Firm", None)):
        assert funds.match(text, names) == cik, text


def _holding(name, pct, cat="EC", side="Long"):
    return f"<invstOrSec><name>{name}</name><pctVal>{pct}</pctVal><payoffProfile>{side}</payoffProfile><assetCat>{cat}</assetCat></invstOrSec>"


def test_nport_merges_share_classes_and_refuses_to_open_swap_funds():
    ids = {"Alphabet Inc": (9, "GOOGL", None)}
    resolve = lambda r: ids.get(r["name"], (None, None, None))  # noqa: E731
    facts, rows = funds.parse("<seriesName>F &amp; Co</seriesName><repPdDate>2026-09-30</repPdDate>" + _holding("Alphabet Inc", 3) + _holding("Alphabet Inc", 2.5) + _holding("Other", 90) + _holding("Cash", 4, "STIV"))
    out = funds.summarise(rows, resolve)
    assert facts["series"] == "F & Co" and out["opaque"] is None and out["other_pct"] == 4.5
    assert next(h for h in out["holdings"] if h["sym"] == "GOOGL")["pct"] == 5.5
    assert "contracts" in funds.summarise([{**rows[0], "pct": 60.0}, {**rows[0], "cat": "DE", "pct": 40.0}], resolve)["opaque"]
    assert "bonds" in funds.summarise([{**rows[0], "cat": "DBT", "pct": 99.0}], resolve)["opaque"]


# ---------------------------------------------------------------- the watch
def test_a_jump_is_found_after_removing_the_market_and_a_market_day_is_not():
    mr, m = walk(seed=2)
    mr[-10], mr[-30] = 0.06, 0.0
    r, _ = walk(seed=3, size=0.006, market=mr, beta=1.5)
    r[-30] = 0.09
    mk, a = series(100 * np.cumprod(1 + mr)), series(100 * np.cumprod(1 + r))
    got = watch.moves("X", a, mk, today=dt.date(2026, 12, 22))
    days = {e["date"]: e for e in got}
    assert str(a["dates"][-30]) in days and days[str(a["dates"][-30])]["level"] == 3 and days[str(a["dates"][-30])]["title"] == "rose 9.0%"
    assert str(a["dates"][-10]) not in days, "a day the whole market jumped is not news about this company"


def test_no_day_helps_to_judge_itself():
    mr, m = walk(seed=2)
    r, _ = walk(seed=4)
    r[-1] = 0.2
    e1 = watch.moves("X", series(100 * np.cumprod(1 + r)), series(m), today=dt.date(2026, 12, 22))
    r2 = r.copy()
    r2[-1] = 0.5
    e2 = watch.moves("X", series(100 * np.cumprod(1 + r2)), series(m), today=dt.date(2026, 12, 22))
    usual = lambda e: e[-1]["pct"] / e[-1]["times"]  # noqa: E731
    assert abs(usual(e1) - usual(e2)) < 0.06      # same yardstick whatever the last day did


def test_filing_rules():
    row = {"date": "2026-12-01", "accession": "a", "url": "https://www.sec.gov/x", "items": "8.01,4.02,9.01", "form": "8-K"}
    assert watch.filing_event("X", row)["level"] == 3 and watch.filing_event("X", row)["item"] == "4.02"
    assert watch.filing_event("X", {**row, "items": "9.01"}) is None and watch.filing_event("X", {**row, "form": "4"}) is None
    assert watch.filing_event("X", {**row, "form": "NT 10-Q", "items": ""})["level"] == 3
    assert watch.filing_event("X", {**row, "items": "2.02,9.01"})["results"] is True


COKE = """Item
5.02. | Departure of Directors or Certain Officers; Election of Directors; Appointment of Certain Officers; Compensatory
Arrangements of Certain Officers.
On December 9, 2026, the Board of Directors (the “Board”) of
The Coca-Cola Company (the “Company”) increased the size of the Board to 13 members and elected Howard G. Buffett as a Director
of the Company, effective immediately. Mr. Buffett previously served on the Board from late 2010 to 2017.
SIGNATURES"""


def test_an_excerpt_is_a_whole_sentence_even_when_the_filing_breaks_its_lines():
    q = watch.first_words(COKE, "5.02")
    assert q.startswith("On December 9, 2026, the Board of Directors") and q.endswith("effective immediately.")
    amd = "Item 5.02 Departure of Directors\nAppointment of Mark Papermaster as President and Chief Technology Officer\nOn December 8, 2026, Advanced Micro Devices, Inc. (“AMD”) announced that Mark Papermaster has been appointed as President.\n"
    assert watch.first_words(amd, "5.02").startswith("On December 8, 2026, Advanced Micro Devices, Inc. (“AMD”) announced")
    assert watch.first_words("nothing here", "5.02") is None


def test_only_a_named_top_job_changing_hands_is_raised():
    e = {"item": "5.02", "level": 2, "title": "t", "why": "", "quote": "The Board accepted the resignation of A as Chief Executive Officer."}
    watch.promote(e)
    assert e["level"] == 3
    pay = {"item": "5.02", "level": 2, "title": "t", "why": "", "quote": "The Committee approved certain compensation changes for executive officers."}
    watch.promote(pay)
    assert pay["level"] == 2


def test_results_date_is_an_estimate_and_says_so():
    e = watch.next_results(["2026-02-20", "2026-05-20", "2026-08-20", "2026-11-19"], dt.date(2026, 12, 22))
    assert e["date"] > "2027-02-01" and "Not announced" in e["basis"]
    assert watch.next_results(["2020-01-01", "2020-04-01", "2020-07-01"], dt.date(2026, 12, 22)) is None


# ---------------------------------------------------------------- fine print
def test_fine_print_finds_what_is_new_reworded_and_gone():
    same = "Our business depends on many factors that we cannot control, including weather, supply and demand. "
    old = same + "\n" + "We rely on a small number of vendors for the parts used in our widgets and machines. " + "\n" + "Our fax machines may fail and customers may be unable to place orders with us at all."
    new = same + "\n" + "We rely on two vendors in one region for nearly all the parts used in our widgets and machines. " + "\n" + "Tariffs on imported aluminium could raise what we pay and we may not pass that on to buyers."
    d = fineprint.compare(new, old)
    assert [a["text"][:7] for a in d["added"]] == ["Tariffs"] and len(d["reworded"]) == 1 and d["reworded"][0]["was"].startswith("We rely on a small")
    assert [g["text"][:7] for g in d["removed"]] == ["Our fax"] and 30 < d["new_pct"] < 45
    may = "An outage at our main plant could reduce our sales and may delay shipments to buyers in many regions."
    did = "An outage at our main plant has reduced our sales and has delayed shipments to buyers in many regions."
    assert [f["was"] for f in fineprint.compare(did, may)["firmer"]] == [may] and not fineprint.compare(may, did)["firmer"]
    clean = fineprint.compare(old, old)
    assert clean["new_pct"] == 0 and not clean["added"] and not clean["removed"]


def test_section_skips_the_table_of_contents():
    body = "Item 1A. Risk Factors\n" + "This is a risk that matters a great deal to us. " * 120
    text = "Item 1A. Risk Factors 12\nItem 1B. Unresolved Staff Comments 30\nItem 2. Properties 31\nPart I\n" + body + "\nItem 1B. Unresolved Staff Comments\nNone.\n"
    assert fineprint.section(text).startswith("Item 1A") and "None" not in fineprint.section(text) and len(fineprint.section(text)) > 4000
    assert fineprint.section("no items at all") is None


def test_supplier_sentences_need_reliance_and_the_right_direction():
    text = "\n".join(["We rely on Taiwan Semiconductor Manufacturing Company, or TSMC, to manufacture all of our chips.",
                      "Our customers include Amazon Web Services and they depend on us for a great many things.",
                      "We compete with Samsung, Micron Technology and others, and depend on winning new business.",
                      "In 2024 we sponsored a local event together with Boeing and several other companies in town."])
    assert list(fineprint.named_suppliers("X", text)) == ["TSM"]


def test_the_register_keeps_whose_words_they_are():
    rows = fineprint.register()["links"]
    assert len(rows) > 100 and all(r["quote"] and r["url"].startswith("https://www.sec.gov/") and r["from"] in (r["by"], r["to"]) for r in rows)
    assert any(r["by"] == "TSM" and r["to"] == "NVDA" and r["from"] == "NVDA" for r in rows)


# ---------------------------------------------------------------- storms
def test_storm_uses_the_real_path_or_a_labelled_stand_in(monkeypatch):
    days = np.array([d for d in np.arange(np.datetime64("1999-01-04"), np.datetime64("2026-12-19")) if d.astype(object).weekday() < 5])
    r = np.random.default_rng(5).normal(0.0002, 0.01, len(days))
    spy = {"dates": days, "adj": np.cumprod(1 + r), "close": np.cumprod(1 + r), "meta": {}, "warnings": []}
    late = days >= np.datetime64("2023-01-02")
    young = {"dates": days[late], "adj": np.cumprod(1 + 2 * r[late]), "close": np.cumprod(1 + 2 * r[late]), "meta": {}, "warnings": []}
    monkeypatch.setattr(history, "load", lambda s: spy if s == "SPY" else young)
    m, a = storms.market(), storms.replay("NEW")
    assert abs(a["beta"] - 2) < 0.02
    assert a["storms"]["gfc"]["real"] is False and a["storms"]["tariff25"]["real"] is True
    s = next(x for x in m["storms"] if x["id"] == "gfc")
    assert len(s["path"]) == len(s["dates"]) == len(a["storms"]["gfc"]["path"]) and s["path"][0] == 1 and a["storms"]["gfc"]["end"] > 0
    assert storms.replay("SPY")["storms"]["gfc"]["path"] == s["path"]


# ---------------------------------------------------------------- the host
def call(origin, method, path, body=None, **headers):
    u = urlsplit(origin)
    c = HTTPConnection(u.hostname, u.port, timeout=10)
    try:
        c.request(method, path, body=body, headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        c.close()


def test_host_serves_only_this_computer_and_can_never_submit(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path))
    with api.running(0) as o:
        code, head, body = call(o, "GET", "/")
        assert code == 200 and "Amon Sûl".encode() in body and "script-src 'self'" in head["Content-Security-Policy"]
        for p in ("/js/app.js", "/amon.css", "/fonts/encode-sans.woff2", "/data/land.json", "/data/places.json"):
            assert call(o, "GET", p)[0] == 200, p
        for p in ("/../store.py", "/js/../../store.py", "/%2e%2e/store.py", "/data/../store.py", "/store.py", "/js/", "//etc/passwd"):
            assert call(o, "GET", p)[0] == 404, p
        assert call(o, "GET", "/api/book", Host="evil.example")[0] == 403
        assert call(o, "GET", "/api/book", Origin="https://evil.example")[0] == 403
        assert call(o, "GET", "/api/book", Sec_Fetch_Site="cross-site")[0] == 403
        good = json.dumps({"positions": [{"sym": "KO", "shares": 3}]})
        assert call(o, "PUT", "/api/book", good, Origin=o)[0] == 403                                # no app header
        assert call(o, "PUT", "/api/book", good, X_Amon="1")[0] == 403                             # no origin
        assert call(o, "PUT", "/api/book", good, X_Amon="1", Origin="https://evil.example")[0] == 403
        assert call(o, "PUT", "/api/orders", good, X_Amon="1", Origin=o)[0] == 404
        assert call(o, "PUT", "/api/book", "x" * (api.MAX_BODY + 1), X_Amon="1", Origin=o)[0] == 413
        for m in ("POST", "DELETE", "PATCH"):
            assert call(o, m, "/api/book", good, X_Amon="1", Origin=o)[0] == 405
        assert call(o, "PUT", "/api/book", good, X_Amon="1", Origin=o)[0] == 200
        assert json.loads(call(o, "GET", "/api/book")[2])["data"]["positions"][0]["sym"] == "KO"
        bad = call(o, "PUT", "/api/book", json.dumps({"positions": [{"sym": "KO", "shares": -1}]}), X_Amon="1", Origin=o)
        assert bad[0] == 400 and "out of range" in json.loads(bad[2])["error"]
        assert not any("order" in r or "trade" in r for r in (*api.GET, *api.PUT))


def test_failures_are_words_not_tracebacks(monkeypatch):
    sec = MTError("HTTP 403 forbidden from www.sec.gov", host="www.sec.gov", status=403)
    assert api.failure(sec)["code"] == "contact" and "email" in api.failure(sec)["error"]
    assert "Traceback" not in api.failure(ValueError("/home/me/secret"))["error"] and "secret" not in api.failure(ValueError("/home/me/secret"))["error"]


def test_a_taken_port_is_an_error():
    with api.running(0) as o, pytest.raises(api.PortTaken):
        with api.running(urlsplit(o).port):
            pytest.fail("joined a server it did not start")


def test_mac_app_uses_the_new_host_and_page(monkeypatch):
    seen = {}
    monkeypatch.setattr(mac.shell, "main", lambda argv, host, window: seen.update(host=host, **window) or 0)
    assert mac.main([]) == 0 and seen["host"] is mac.host and seen["entry"] == "/"
    with mac.host(0) as o:
        assert b'id="main"' in call(o, "GET", seen["entry"])[2]


def test_everything_the_page_needs_is_packaged():
    spec = (ROOT / "packaging" / "macos" / "amon-sul.spec").read_text(encoding="utf-8")
    assert '"static", "data"' in spec and "globe_links.json" in spec
    toml = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "amon/static/**/*" in toml and "amon/data/*.json" in toml and '"mt.amon"' in toml
    page = (ROOT / "mt" / "amon" / "static" / "index.html").read_text(encoding="utf-8")
    assert "http://" not in page and "https://" not in page, "the page must work with no outside files"


def test_page_arithmetic():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    major = int(subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip().lstrip("v").split(".")[0])
    if major < 22:
        pytest.skip("needs node 22 or newer to read the page's modules")
    r = subprocess.run([node, "--test", str(ROOT / "tests" / "js" / "amon_math.test.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout[-3000:]
