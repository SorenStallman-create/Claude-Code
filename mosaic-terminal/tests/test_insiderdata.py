"""insiderdata.py + tools/insider/run_i1.py tests. Offline: a tiny synthetic SEC bulk zip (SUBMISSION, REPORTINGOWNER, NONDERIV_TRANS, FOOTNOTES),
no network. Covers parsing, 10b5-1 levels, joint filers, Form 3/5 exclusion, 4/A handling, the point-in-time (leak) guarantees, ticker mapping,
the CLI, the signal tag + its wiring into `mt insider`, and the protocol I1 runner (triggers, split, bootstrap, annualisation, planted signal)."""
import copy
import importlib.util
import io
import json
import zipfile
from argparse import Namespace
from pathlib import Path

import numpy as np
import pytest

from mt import cli, core, insiderdata as I, sec


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MT_COLOR", "0")
    monkeypatch.setattr(core, "CACHE_DIR", tmp_path / "cache")


# ---------------------------------------------------------------- synthetic zip
SUB_COLS = ["ACCESSION_NUMBER", "FILING_DATE", "PERIOD_OF_REPORT", "DATE_OF_ORIG_SUB", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERNAME", "ISSUERTRADINGSYMBOL", "AFF10B5ONE"]
OWN_COLS = ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP", "RPTOWNER_TITLE"]
TX_COLS = ["ACCESSION_NUMBER", "NONDERIV_TRANS_SK", "SECURITY_TITLE", "SECURITY_TITLE_FN", "TRANS_DATE", "TRANS_FORM_TYPE", "TRANS_CODE", "TRANS_SHARES", "TRANS_SHARES_FN",
           "TRANS_PRICEPERSHARE", "TRANS_PRICEPERSHARE_FN", "TRANS_ACQUIRED_DISP_CD", "SHRS_OWND_FOLWNG_TRANS", "DIRECT_INDIRECT_OWNERSHIP"]
FN_COLS = ["ACCESSION_NUMBER", "FOOTNOTE_ID", "FOOTNOTE_TXT"]


def tsv(cols, recs):
    return "\n".join(["\t".join(cols)] + ["\t".join(str(r.get(c, "")) for c in cols) for r in recs]) + "\n"


def filing(acc, filed, owners, txs, doc="4", issuer=1000, sym="ACME", period=None, orig="", aff="0", notes=()):
    return {"acc": acc, "filed": filed, "doc": doc, "issuer": issuer, "sym": sym, "period": period or filed, "orig": orig, "aff": aff,
            "owners": owners, "txs": txs, "notes": list(notes)}


def own(cik, name, rel="Officer", title=""):
    return {"RPTOWNERCIK": cik, "RPTOWNERNAME": name, "RPTOWNER_RELATIONSHIP": rel, "RPTOWNER_TITLE": title}


def tx(date, code, sh, px, after, **kw):
    return {"TRANS_DATE": date, "TRANS_CODE": code, "TRANS_SHARES": sh, "TRANS_PRICEPERSHARE": px, "SHRS_OWND_FOLWNG_TRANS": after,
            "SECURITY_TITLE": "Common Stock", "TRANS_ACQUIRED_DISP_CD": "A" if code == "P" else "D", "DIRECT_INDIRECT_OWNERSHIP": "D", "TRANS_FORM_TYPE": "4", **kw}


def make_zip(filings, path):
    subs, owns, txs, fns = [], [], [], []
    k = 0
    for f in filings:
        subs.append({"ACCESSION_NUMBER": f["acc"], "FILING_DATE": f["filed"], "PERIOD_OF_REPORT": f["period"], "DATE_OF_ORIG_SUB": f["orig"], "DOCUMENT_TYPE": f["doc"],
                     "ISSUERCIK": f"{f['issuer']:010d}", "ISSUERNAME": "Acme Corp" if f["issuer"] == 1000 else "Other Co", "ISSUERTRADINGSYMBOL": f["sym"], "AFF10B5ONE": f["aff"]})
        for o in f["owners"]:
            owns.append({"ACCESSION_NUMBER": f["acc"], **o})
        for t in f["txs"]:
            k += 1
            txs.append({"ACCESSION_NUMBER": f["acc"], "NONDERIV_TRANS_SK": k, **t})
        for i, n in enumerate(f["notes"], 1):
            fns.append({"ACCESSION_NUMBER": f["acc"], "FOOTNOTE_ID": f"F{i}", "FOOTNOTE_TXT": n})
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("SUBMISSION.tsv", tsv(SUB_COLS, subs))
        z.writestr("REPORTINGOWNER.tsv", tsv(OWN_COLS, owns))
        z.writestr("NONDERIV_TRANS.tsv", tsv(TX_COLS, txs))
        z.writestr("FOOTNOTES.tsv", tsv(FN_COLS, fns))
        z.writestr("NONDERIV_HOLDING.tsv", "ACCESSION_NUMBER\tNONDERIV_HOLDING_SK\n")
    return path


CEO = own(111, "Ceo Person", "Director,Officer", "President and Chief Executive Officer")
CFO = own(112, "Cfo Person", "Officer", "EVP & CFO")
DIRA = own(113, "Dir A", "Director")
DIRB = own(114, "Dir B", "Director")
FUND = own(900, "Big Fund LP", "TenPercentOwner")


def base_filings():
    return [
        filing("0001-20-000001", "05-JAN-2020", [CEO], [tx("02-JAN-2020", "P", "1000.0", "50.0", "11000.0")]),
        filing("0001-20-000002", "06-JAN-2020", [DIRA], [tx("03-JAN-2020", "P", "500.0", "50.0", "5500.0")]),
        filing("0001-20-000003", "07-JAN-2020", [DIRB, FUND], [tx("06-JAN-2020", "P", "2000.0", "50.0", "9000.0")]),
        filing("0001-20-000004", "10-JAN-2020", [CFO], [tx("08-JAN-2020", "S", "300.0", "55.0", "700.0", TRANS_PRICEPERSHARE_FN="F1"),
                                                      tx("08-JAN-2020", "S", "200.0", "56.0", "500.0")], notes=["Sold under a Rule 10b5-1 trading plan adopted on 1 Nov 2019."]),
        filing("0001-20-000005", "11-JAN-2020", [CEO], [tx("09-JAN-2020", "S", "100.0", "57.0", "10900.0")], aff="true"),
        filing("0001-20-000006", "12-JAN-2020", [CEO], [tx("09-JAN-2020", "P", "10.0", "1.0", "10.0")], doc="3"),
        filing("0001-20-000007", "13-JAN-2020", [CEO], [tx("09-JAN-2020", "P", "10.0", "1.0", "10.0")], doc="5"),
        filing("0001-20-000008", "14-JAN-2020", [CEO], [tx("09-JAN-2020", "P", "10.0", "1.0", "10.0")], issuer=9999, sym="NOPE"),
        filing("0001-20-000009", "15-JAN-2020", [CEO], [tx("14-JAN-2020", "M", "100.0", "10.0", "11000.0"), tx("14-JAN-2020", "F", "40.0", "58.0", "10960.0", TRANS_FORM_TYPE="4")]),
        # 4/A of filing 1: shares corrected 1000 -> 1500, filed 20 Jan
        filing("0001-20-000010", "20-JAN-2020", [CEO], [tx("02-JAN-2020", "P", "1500.0", "50.0", "11500.0")], doc="4/A", orig="05-JAN-2020"),
        # orphan 4/A: no original in the data
        filing("0001-20-000011", "25-JAN-2020", [DIRA], [tx("21-JAN-2020", "P", "100.0", "52.0", "5600.0")], doc="4/A", orig="22-JAN-2020"),
    ]


@pytest.fixture
def zpath(tmp_path):
    return make_zip(base_filings(), tmp_path / "2020q1_form345.zip")


def read(zp, mapping=None):
    with zipfile.ZipFile(zp) as z:
        return I.read_quarter(z, mapping if mapping is not None else {1000: "ACME"})


# ---------------------------------------------------------------- parsing
def test_parse_date_and_quarters():
    assert I.parse_date("31-MAR-2026") == "2026-03-31" and I.parse_date("2026-03-31") == "2026-03-31"
    assert I.parse_date("") == "" and I.parse_date("garbage") == ""
    assert I.quarters(today=__import__("datetime").date(2015, 5, 1)) == [(2014, 1), (2014, 2), (2014, 3), (2014, 4), (2015, 1), (2015, 2)]
    assert I.parse_q("2014Q1") == (2014, 1)
    with pytest.raises(core.MTError):
        I.parse_q("2014")


def test_role_flags():
    f = I.role_flags("Director,Officer", "President and Chief Executive Officer")
    assert f["is_director"] and f["is_officer"] and f["is_ceo"] and not f["is_cfo"] and not f["is_10pct"]
    assert I.role_flags("Officer", "EVP & CFO")["is_cfo"] and I.role_flags("Officer", "Principal Financial Officer")["is_cfo"]
    assert I.role_flags("TenPercentOwner", "")["is_10pct"] and not I.role_flags("Director", "Chief Executive Officer of a subsidiary")["is_officer"]
    assert not I.role_flags("Officer", "Chief Technology Officer")["is_ceo"]


def test_read_quarter_rows_and_exclusions(zpath):
    rows = read(zpath)
    accs = {r["accession"] for r in rows}
    assert "0001-20-000006" not in accs and "0001-20-000007" not in accs        # Form 3 and Form 5
    assert "0001-20-000008" not in accs                                          # issuer outside the universe
    r1 = next(r for r in rows if r["accession"] == "0001-20-000001")
    assert (r1["ticker"], r1["filing_date"], r1["trans_date"], r1["code"], r1["shares"], r1["price"], r1["value"], r1["owned_after"]) == \
           ("ACME", "2020-01-05", "2020-01-02", "P", 1000.0, 50.0, 50000.0, 11000.0)
    assert r1["is_ceo"] and r1["is_director"] and r1["is_officer"] and r1["primary"] and r1["n_owners"] == 1 and not r1["is_amendment"]
    assert r1["insider_cik"] == 111 and r1["insider"] == "Ceo Person" and r1["issuer_symbol"] == "ACME"


def test_joint_filing_primary_flag(zpath):
    rows = [r for r in read(zpath) if r["accession"] == "0001-20-000003"]
    assert len(rows) == 2 and [r["primary"] for r in rows] == [True, False] and all(r["n_owners"] == 2 for r in rows)
    assert rows[0]["insider"] == "Dir B" and rows[1]["is_10pct"] and not rows[0]["is_10pct"]


def test_10b5_1_levels(zpath):
    rows = {(r["accession"], r["price"]): r for r in read(zpath)}
    plan_line, other_line = rows[("0001-20-000004", 55.0)], rows[("0001-20-000004", 56.0)]
    assert plan_line["plan_10b5_1"] and plan_line["plan_10b5_1_filing"]          # the footnote is attached to this line
    assert not other_line["plan_10b5_1"] and other_line["plan_10b5_1_filing"]    # same filing mentions it, not this line: conservative flag only
    aff = rows[("0001-20-000005", 57.0)]
    assert aff["plan_10b5_1"] and aff["plan_10b5_1_filing"]                      # AFF10B5ONE checkbox (2023+ data)
    assert not rows[("0001-20-000001", 50.0)]["plan_10b5_1"] and not rows[("0001-20-000001", 50.0)]["plan_10b5_1_filing"]


def test_table_roundtrip(tmp_path, zpath):
    rows = sorted(read(zpath), key=I.sort_key)
    p = I.write_events(rows, tmp_path / "t.csv.gz")
    back = I.read_events(p)
    assert back == rows
    assert isinstance(back[0]["shares"], float) and isinstance(back[0]["is_ceo"], bool) and isinstance(back[0]["insider_cik"], int)


# ---------------------------------------------------------------- 4/A + point in time
def test_amendment_is_its_own_row_with_orig_date(zpath):
    rows = read(zpath)
    am = next(r for r in rows if r["accession"] == "0001-20-000010")
    assert am["is_amendment"] and am["form"] == "4/A" and am["orig_filing_date"] == "2020-01-05" and am["filing_date"] == "2020-01-20" and am["shares"] == 1500.0
    orig = next(r for r in rows if r["accession"] == "0001-20-000001")
    assert orig["shares"] == 1000.0 and orig["orig_filing_date"] == "" and not orig["is_amendment"]       # the original row is never edited
    assert not any(k for k in orig if "supersed" in k or "amended" in k or "later" in k or "final" in k)


def test_asof_view_applies_only_amendments_already_filed(zpath):
    rows = read(zpath)
    before = I.asof_view(rows, "2020-01-19")
    a = [r for r in before if r["insider_cik"] == 111 and r["code"] == "P"]
    assert len(a) == 1 and a[0]["shares"] == 1000.0 and a[0]["eff_date"] == "2020-01-05"
    after = I.asof_view(rows, "2020-01-20")
    a = [r for r in after if r["insider_cik"] == 111 and r["code"] == "P"]
    assert len(a) == 1 and a[0]["shares"] == 1500.0 and a[0]["accession"] == "0001-20-000010"
    assert a[0]["eff_date"] == "2020-01-05"                                      # information position = the original's filing date
    assert all(r["filing_date"] <= "2020-01-19" for r in before)
    orphan = [r for r in I.asof_view(rows, "2020-01-31") if r["accession"] == "0001-20-000011"]
    assert len(orphan) == 1 and orphan[0]["eff_date"] == "2020-01-25"           # orphan 4/A stands on its own date


def test_leak_rows_do_not_depend_on_later_filings(tmp_path):
    """Build the table from all filings and from only the filings up to a cutoff: every row filed up to the cutoff is identical, and the
    as-of view at each cutoff date is the same function of earlier filings only."""
    full = read(make_zip(base_filings(), tmp_path / "a.zip"))
    for cutoff in ("2020-01-07", "2020-01-15", "2020-01-20", "2020-01-24"):
        part = read(make_zip([f for f in base_filings() if I.parse_date(f["filed"]) <= cutoff], tmp_path / "b.zip"))
        assert [r for r in full if r["filing_date"] <= cutoff] == part
        assert I.asof_view(full, cutoff) == I.asof_view(part, cutoff)
    for r in full:
        assert r["trans_date"] <= r["filing_date"] or r["is_amendment"]           # nothing dated after its own filing in this fixture
        assert set(r) == set(I.FIELDS)


def test_leak_field_set_has_no_forward_looking_names():
    bad = ("next", "future", "fwd", "ret", "later", "supersed", "final", "outcome", "label")
    assert not [f for f in I.FIELDS if any(b in f for b in bad)]


# ---------------------------------------------------------------- mapping + build
UNI = [{"ticker": "ACME", "name": "Acme Corp", "cik": None, "in_sp500": True, "in_ndx": False},
       {"ticker": "OLDT", "name": "Renamed Co", "cik": None, "in_sp500": True, "in_ndx": False},
       {"ticker": "ZZZ", "name": "Zed", "cik": None, "in_sp500": False, "in_ndx": True}]


def test_build_map_sec_filed_symbol_and_unmapped():
    filed = {"OLDT": {5555: {"n": 40, "first": "2014-01-02", "last": "2020-02-01", "name": "Renamed Co"}}}
    c2t, info, unmapped, alts = I.build_map(UNI, {"ACME": 1000}, filed)
    assert c2t == {1000: "ACME", 5555: "OLDT"} and info["OLDT"]["via"] == "filed_symbol" and unmapped == ["ZZZ"] and alts == {}


def test_build_map_second_class_and_predecessor_cik():
    uni = UNI[:1] + [{"ticker": "ACMEB", "name": "Acme Corp", "cik": None, "in_sp500": True, "in_ndx": False}]
    filed = {"ACME": {1000: {"n": 50, "first": "2018-03-01", "last": "2026-01-01", "name": "Acme Corp"},
                      777: {"n": 30, "first": "2014-01-02", "last": "2018-02-20", "name": "Acme Holdings Inc"}}}
    c2t, info, unmapped, alts = I.build_map(uni, {"ACME": 1000, "ACMEB": 1000}, filed)
    assert alts == {"ACME": ["ACMEB"]} and c2t[777] == "ACME" and info["ACME"]["extra_ciks"] == [777]


def test_prune_extras_requires_common_insiders_and_disjoint_span():
    def row(cik, ins, d):
        return {"issuer_cik": cik, "insider_cik": ins, "filing_date": d}
    rows = [row(1, i, "2019-01-01") for i in (1, 2, 3, 4)] + [row(1, 1, "2021-01-01")] + [row(2, i, "2016-01-01") for i in (1, 2, 3, 9)] + [row(2, 1, "2018-12-01")] \
        + [row(3, i, "2016-01-01") for i in (7, 8, 9)] + [row(4, i, "2019-06-01") for i in (1, 2, 3)] + [row(4, 1, "2020-06-01")]
    info = {"T": {"cik": 1, "via": "x", "extra_ciks": [2, 3, 4]}}
    c2t = {1: "T", 2: "T", 3: "T", 4: "T"}
    keep, c2t2, dropped = I.prune_extras(rows, info, c2t)
    assert dropped == {"T": [3, 4]} and set(c2t2) == {1, 2}         # 3: no shared insiders (symbol reuse), 4: concurrent filer (same span)
    assert {r["issuer_cik"] for r in keep} == {1, 2}


def test_build_end_to_end_and_status(tmp_path, zpath, monkeypatch):
    out = tmp_path / "out" / "events.csv.gz"
    meta = I.build(zips={"2020q1": zpath}, sec_map={"ACME": 1000}, universe=UNI[:2] + UNI[2:], out=out)
    assert meta["rows"] == len(I.read_events(out)) and meta["unmapped"] == ["OLDT", "ZZZ"] and meta["first_filing"] == "2020-01-05" and meta["last_filing"] == "2020-01-25"
    assert meta["filings"] == 8 and meta["mapped_issuers"] == 1
    assert (out.parent / "meta.json").exists()
    monkeypatch.setattr(I, "events_file", lambda: out)
    monkeypatch.setattr(I, "meta_file", lambda: out.parent / "meta.json")
    st = I.status_data()
    assert st["table"] and st["meta"]["rows"] == meta["rows"] and any("could not be mapped" in w for w in st["warnings"]) and st["as_of"] == "2020-01-25"


def test_download_skips_cached_and_reports_404(tmp_path, monkeypatch):
    d = tmp_path / "cache" / "insider345"
    d.mkdir(parents=True)
    make_zip(base_filings(), d / "2014q1_form345.zip")
    calls = []

    def fake(url, sec=False, timeout=0, **kw):
        calls.append(url)
        raise core.MTError("nf", status=404)
    monkeypatch.setattr(I, "get_bytes", fake)
    monkeypatch.setattr(I.time, "sleep", lambda s: None)
    have, missing = I.download([(2014, 1), (2014, 2)])
    assert have == ["2014q1"] and missing == ["2014q2"] and len(calls) == 1 and "2014q2_form345.zip" in calls[0]


def test_cli_registered_and_events_command(tmp_path, zpath, monkeypatch, capsys):
    assert "insiderdata" in cli.MODULES
    out = tmp_path / "ev" / "events.csv.gz"
    I.build(zips={"2020q1": zpath}, sec_map={"ACME": 1000}, universe=UNI[:1], out=out)
    monkeypatch.setattr(I, "events_file", lambda: out)
    monkeypatch.setattr(I, "meta_file", lambda: out.parent / "meta.json")
    monkeypatch.setattr(I, "date", type("D", (), {"today": staticmethod(lambda: __import__("datetime").date(2020, 2, 1)), "fromisoformat": __import__("datetime").date.fromisoformat}))
    assert cli.main(["insider-data", "events", "ACME", "--days", "60", "--code", "P", "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["ticker"] == "ACME" and j["count"] >= 3 and all(e["code"] == "P" and e["primary"] for e in j["events"]) and j["source"] and j["as_of"] == "2020-01-25"
    assert cli.main(["insider-data", "events", "ACME", "--days", "60"]) == 0
    txt = capsys.readouterr().out
    assert "Ceo Person" in txt and "Source:" in txt and "survivorship" in txt
    assert cli.main(["insider-data", "status"]) == 0 and "insider-data status" in capsys.readouterr().out


# ---------------------------------------------------------------- signal tag
RES = {"universe_tickers": ["NVDA", "AAPL"], "signals": {
    "I-A": {"label": "cluster buy", "verdict": "NO-EDGE OOS", "unseen": {"n": 212, "p": 0.41}},
    "I-B": {"label": "CEO/CFO buy", "verdict": "KEEP", "unseen": {"n": 150, "p": 0.0004}},
    "I-C": {"label": "discretionary net selling (avoid flag)", "verdict": "NO-EDGE OOS", "unseen": {"n": 0, "p": None}}}}


def test_signal_tag_text():
    tags = I.signal_tags("NVDA", RES)
    assert tags[0] == "I-A cluster buy: NO-EDGE OOS (n=212, p=0.41)"
    assert tags[1] == "I-B CEO/CFO buy: KEEP (n=150, p=<0.01)" and tags[2].endswith("(n=0, p=n/a)")
    line = I.signal_tag("NVDA", RES)
    assert "I-A cluster buy: NO-EDGE OOS (n=212, p=0.41)" in line and "not in tested universe" not in line and "survivorship" in line
    assert "[symbol not in tested universe]" in I.signal_tag("ZZZZ", RES)
    assert I.signal_tags("NVDA", {"signals": {}}) == []


def test_signal_tag_loads_results_file_and_is_empty_without(tmp_path, monkeypatch):
    monkeypatch.setattr(I, "results_files", lambda: [tmp_path / "none.json", tmp_path / "r.json"])
    assert I.signal_tags("NVDA") == [] and I.signal_tag("NVDA") == ""
    (tmp_path / "r.json").write_text(json.dumps(RES))
    assert I.signal_tags("aapl")[0].startswith("I-A cluster buy")


# ---------------------------------------------------------------- wiring into `mt insider`
def _fake_insider(ticker="NVDA"):
    return {"ticker": ticker, "cik": 1, "summary": {"window_days": 90, "filings_scanned": 0, "open_mkt_buy_value": 0, "open_mkt_sell_value": 0, "net_value": 0,
                                                  "buy_count": 0, "sell_count": 0}, "transactions": [], "total_transactions": 0, "warnings": [],
            "source": "x", "as_of": "2026-01-01", "retrieved_utc": "t"}


def test_mt_insider_prints_tag_and_json_key(monkeypatch, capsys):
    monkeypatch.setattr(sec, "_insider_data", lambda *a, **k: _fake_insider())
    monkeypatch.setattr(I, "load_results", lambda: RES)
    assert cli.main(["insider", "NVDA"]) == 0
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if "I-A cluster buy: NO-EDGE OOS (n=212, p=0.41)" in ln]
    assert len(lines) == 1 and out.index(lines[0]) < out.index("Source:")
    assert cli.main(["insider", "NVDA", "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["signal_tags"][0] == "I-A cluster buy: NO-EDGE OOS (n=212, p=0.41)" and j["ticker"] == "NVDA" and "summary" in j and "transactions" in j


def test_mt_insider_unchanged_without_results(monkeypatch, capsys):
    monkeypatch.setattr(sec, "_insider_data", lambda *a, **k: _fake_insider())
    monkeypatch.setattr(I, "load_results", lambda: None)
    assert cli.main(["insider", "NVDA"]) == 0
    assert "Insider signal tests" not in capsys.readouterr().out
    assert cli.main(["insider", "NVDA", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["signal_tags"] == []


# ---------------------------------------------------------------- protocol I1 runner
def _load_runner():
    spec = importlib.util.spec_from_file_location("run_i1", Path(__file__).resolve().parents[1] / "tools" / "insider" / "run_i1.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


R = _load_runner()


def prow(acc, filed, cik, code="P", sh=1000.0, px=50.0, ceo=False, cfo=False, plan=False, amend=False, orig="", after=None, tdate=None, ticker="AAA", sec_="Common"):
    return {"accession": acc, "form": "4/A" if amend else "4", "is_amendment": amend, "filing_date": filed, "orig_filing_date": orig, "period": filed, "issuer_cik": 1,
            "issuer_name": "x", "issuer_symbol": ticker, "ticker": ticker, "insider_cik": cik, "insider": f"I{cik}", "primary": True, "n_owners": 1, "is_director": False,
            "is_officer": True, "is_10pct": False, "is_ceo": ceo, "is_cfo": cfo, "title": "", "trans_date": tdate or filed, "code": code, "acq_disp": "A", "security": sec_,
            "shares": sh, "price": px, "value": sh * px, "owned_after": after, "direct": "D", "plan_10b5_1": plan, "plan_10b5_1_filing": plan}


def test_runner_cluster_buy_needs_three_distinct_insiders_and_value():
    rows = [prow("a1", "2020-01-02", 1), prow("a2", "2020-01-10", 2), prow("a3", "2020-01-20", 1)]       # insider 1 twice: only 2 distinct
    assert R.raw_triggers(R.ticker_rows(rows)["AAA"])["I-A"] == []
    rows.append(prow("a4", "2020-01-31", 3))                                       # third insider, still within 30 days of 2020-01-02? 29 days
    tr = R.raw_triggers(R.ticker_rows(rows)["AAA"])["I-A"]
    assert tr == ["2020-01-31"]
    small = [prow(f"s{i}", f"2020-01-0{i}", i, sh=10.0, px=10.0) for i in (1, 2, 3)]                  # 3 insiders, $300 total
    assert R.raw_triggers(R.ticker_rows(small)["AAA"])["I-A"] == []
    old = [prow("o1", "2020-01-01", 1), prow("o2", "2020-01-15", 2), prow("o3", "2020-02-05", 3)]       # first is 35 days before the third
    assert R.raw_triggers(R.ticker_rows(old)["AAA"])["I-A"] == []


def test_runner_amendment_never_triggers_but_replaces_in_window():
    rows = [prow("a1", "2020-01-02", 1, sh=900.0), prow("a2", "2020-01-10", 2, sh=900.0), prow("a3", "2020-01-20", 3, sh=1.0, px=1.0)]
    assert R.raw_triggers(R.ticker_rows(rows)["AAA"])["I-A"] == []                 # total value is only 45k+45k+1 < 100k
    rows.append(prow("am", "2020-01-28", 3, sh=1000.0, px=50.0, amend=True, orig="2020-01-20", tdate="2020-01-20"))       # 4/A corrects insider 3 to $50k (total 140k)
    assert R.raw_triggers(R.ticker_rows(rows)["AAA"])["I-A"] == []                 # the 4/A date is not a trigger date
    rows.append(prow("a5", "2020-01-30", 4, sh=1.0, px=1.0))                       # a later real filing: window now sees the corrected line
    assert R.raw_triggers(R.ticker_rows(rows)["AAA"])["I-A"] == ["2020-01-30"]
    # information before the 4/A was filed must not have used it
    assert R.raw_triggers(R.ticker_rows(rows[:3] + [prow("a5", "2020-01-27", 4, sh=1.0, px=1.0)])["AAA"])["I-A"] == []


def test_runner_ceo_cfo_buy_value_and_holding_pct():
    big = [prow("c1", "2020-03-02", 1, ceo=True, sh=5000.0, px=60.0, after=105000.0)]                # $300k
    assert R.raw_triggers(R.ticker_rows(big)["AAA"])["I-B"] == ["2020-03-02"]
    low = [prow("c2", "2020-03-02", 1, ceo=True, sh=1000.0, px=60.0, after=10_000_000.0)]            # $60k, 0.01% of holdings
    assert R.raw_triggers(R.ticker_rows(low)["AAA"])["I-B"] == []
    pct = [prow("c3", "2020-03-02", 1, cfo=True, sh=1000.0, px=60.0, after=51000.0)]                 # $60k, 2% of the 50k held before
    assert R.raw_triggers(R.ticker_rows(pct)["AAA"])["I-B"] == ["2020-03-02"]
    tiny = [prow("c4", "2020-03-02", 1, cfo=True, sh=100.0, px=60.0, after=100.0)]                   # $6k even though 100% of holdings: below the $50k floor
    assert R.raw_triggers(R.ticker_rows(tiny)["AAA"])["I-B"] == []
    notceo = [prow("c5", "2020-03-02", 1, sh=5000.0, px=60.0, after=105000.0)]
    assert R.raw_triggers(R.ticker_rows(notceo)["AAA"])["I-B"] == []


def test_runner_discretionary_selling_excludes_plan_sales_and_nets_buys():
    s = [prow(f"s{i}", f"2020-04-0{i}", i, code="S", sh=10000.0, px=20.0) for i in (1, 2, 3)]        # $600k only
    assert R.raw_triggers(R.ticker_rows(s)["AAA"])["I-C"] == []
    s = [prow(f"s{i}", f"2020-04-0{i}", i, code="S", sh=20000.0, px=20.0) for i in (1, 2, 3)]        # $1.2M
    assert R.raw_triggers(R.ticker_rows(s)["AAA"])["I-C"] == ["2020-04-03"]
    plan = [dict(r, plan_10b5_1=(r["insider_cik"] == 3), plan_10b5_1_filing=(r["insider_cik"] == 3)) for r in s]
    assert R.raw_triggers(R.ticker_rows(plan)["AAA"])["I-C"] == []                                    # only 2 discretionary sellers
    netted = s + [prow("b1", "2020-04-02", 9, code="P", sh=30000.0, px=20.0)]                         # a $600k buy nets the selling below $1M
    assert R.raw_triggers(R.ticker_rows(netted)["AAA"])["I-C"] == []
    other_codes = [prow(f"g{i}", f"2020-04-0{i}", i, code="G", sh=50000.0, px=20.0) for i in (1, 2, 3)]
    assert R.ticker_rows(other_codes) == {}                                                           # G, F, M, A etc. never enter a signal


def test_runner_suppress_one_event_per_30_days():
    d = ["2020-01-01", "2020-01-20", "2020-01-31", "2020-02-05", "2020-03-10"]
    assert R.suppress(d) == ["2020-01-01", "2020-02-05", "2020-03-10"]          # day 30 after the last kept event is still suppressed


def _world(n_names=30, n_days=700, seed=3, edge_events=None, edge=0.0):
    """Synthetic world on a business-day calendar: random walks; `edge_events` = [(col, bar)] get +edge over the 21 bars after bar+1."""
    g = np.random.default_rng(seed)
    D = np.arange(np.datetime64("2019-01-01"), np.datetime64("2019-01-01") + np.timedelta64(int(n_days * 1.5), "D"))
    D = D[((D.astype(int) + 4) % 7) < 5][:n_days]
    r = g.normal(0.0004, 0.012, (n_days, n_names))
    for j, i in edge_events or []:
        r[i + 2:i + 2 + 21, j] += edge / 21
    AO = 50 * np.cumprod(1 + r, 0)
    spy = 100 * np.cumprod(1 + g.normal(0.0004, 0.008, n_days))
    DV = np.full((n_days, n_names), 1e7)
    DV[:, 10:] = 1e5                                                                                  # names 0-9 "large", the rest small
    return {"dates": D, "tickers": [f"T{j:02d}" for j in range(n_names)], "AO": AO, "AC": AO.copy(), "DV": DV, "SPY_AO": spy, "errors": {}}


def _trig(world, idx_pairs):
    out = {}
    for j, i in idx_pairs:
        out.setdefault(world["tickers"][j], {"I-A": [], "I-B": [], "I-C": []})["I-A"].append(str(world["dates"][i]))
    return out


def test_runner_entry_is_next_open_after_filing_and_costs_and_overlap(monkeypatch):
    monkeypatch.setattr(R, "LARGE_RANK", 10)
    w = _world()
    f = 100
    ev, dropped = R.make_events(_trig(w, [(0, f), (0, f + 25)]), w)           # second trigger is 35 calendar days later: not suppressed, but its entry (f+26) > exit (f+22)
    a = ev["I-A"]
    assert len(a) == 2 and a[0]["e"] == f + 1 and a[0]["x"] == f + 1 + 21
    assert a[0]["ret"] == pytest.approx(w["AO"][f + 22, 0] / w["AO"][f + 1, 0] - 1) and a[0]["spy"] == pytest.approx(w["SPY_AO"][f + 22] / w["SPY_AO"][f + 1] - 1)
    assert a[0]["large"] and a[0]["rt_cost"] == pytest.approx(0.0020)
    ev, _ = R.make_events(_trig(w, [(20, f)]), w)
    assert not ev["I-A"][0]["large"] and ev["I-A"][0]["rt_cost"] == pytest.approx(0.0050)
    ev, dropped = R.make_events(_trig(w, [(0, f), (0, f + 8)]), w)             # 8 bars later: suppressed (<= 30 days)
    assert len(ev["I-A"]) == 1
    ev, dropped = R.make_events(_trig(w, [(0, 690)]), w)
    assert ev["I-A"] == [] and dropped["I-A"]["unmatured"] == 1


def test_runner_filing_on_weekend_enters_next_trading_open():
    w = _world()
    d = w["dates"]
    i = next(k for k in range(100, 200) if (d[k].astype(int) + 4) % 7 == 4)                        # a Friday bar
    f = str(d[i] + np.timedelta64(1, "D"))                                                       # the Saturday
    tr = {"T00": {"I-A": [f], "I-B": [], "I-C": []}}
    ev, _ = R.make_events(tr, w)
    assert ev["I-A"][0]["e"] == i + 1


def test_runner_drawdown_filter_for_I_D():
    w = _world()
    j, i = 3, 400
    w["AO"][:, j] = 100.0
    w["AC"][:, j] = 100.0
    w["AC"][i - 30:, j] = 70.0                                                                      # 30% below the 252-bar high from bar i-30 on
    w["AO"][i - 30:, j] = 70.0
    tr = {"T03": {"I-A": [str(w["dates"][i])], "I-B": [], "I-C": []}, "T04": {"I-A": [str(w["dates"][i])], "I-B": [], "I-C": []}}
    ev, _ = R.make_events(tr, w)
    assert [e["ticker"] for e in ev["I-D"]] == ["T03"] and len(ev["I-A"]) == 2


def test_runner_split_and_scores():
    evs = [{"filing": f"2020-01-{d:02d}", "ticker": "A", "e": d, "x": d + 21, "entry": f"2020-02-{d:02d}", "exit": f"2020-03-{d:02d}", "ret": 0.0, "spy": 0.0,
            "ew": 0.0, "rt_cost": 0.002, "large": True, "ret63": float("nan"), "spy63": float("nan"), "ew63": float("nan")} for d in range(1, 11)]
    dev, uns, sd = R.split(evs)
    assert (len(dev), len(uns), sd) == (6, 4, "2020-01-07") and dev[-1]["filing"] < sd <= uns[0]["filing"]
    assert R.score(evs[0], "I-A") == pytest.approx(-0.002) and R.score(dict(evs[0], ret=0.03), "I-C") == pytest.approx(-0.03 - 0.002)
    assert R.score(dict(evs[0], ret=0.03), "I-A", kind="gross") == pytest.approx(0.03)


def test_runner_bootstrap_ci_and_p():
    g = np.random.default_rng(0)
    entry = [f"{2020 + k // 12}-{k % 12 + 1:02d}-15" for k in range(48) for _ in range(5)]
    pos = R.boot_mean(g.normal(0.02, 0.03, len(entry)), entry)
    assert pos["lo"] > 0 and pos["p"] < 0.01 and pos["lo"] < pos["mean"] < pos["hi"]
    null = R.boot_mean(g.normal(0.0, 0.03, len(entry)), entry)
    assert null["lo"] < 0 < null["hi"] and null["p"] > 0.05


def test_runner_basket_annualisation_cap_and_formula():
    evs = [{"ticker": f"T{i}", "e": 10 + i // 30, "x": 31 + i // 30, "entry": "2021-01-01", "exit": "2022-01-01"} for i in range(60)]   # 60 simultaneous
    sc = [0.01] * 60
    ann, taken, years = R.basket_annual(evs, sc)
    assert taken == 20 and years == pytest.approx(365 / 365.25)
    assert ann == pytest.approx(100 * (20 * 0.01 / 20) / years)
    assert R.basket_annual([], []) == (0.0, 0, 0.0)
    seq = [{"ticker": "A", "e": 0, "x": 21, "entry": "2021-01-01", "exit": "2021-02-01"}, {"ticker": "B", "e": 21, "x": 42, "entry": "2021-02-01", "exit": "2021-03-01"}]
    assert R.basket_annual(seq, [0.1, 0.1])[1] == 2


def _planted_pipeline(edge, seed):
    n_names, T = 40, 1500
    rng = np.random.default_rng(seed)
    ev_pairs = sorted({(int(rng.integers(0, n_names)), int(rng.integers(60, T - 40))) for _ in range(900)}, key=lambda p: p[1])
    w = _world(n_names=n_names, n_days=T, seed=seed, edge_events=[(j, i) for j, i in ev_pairs], edge=edge)
    ev, dropped = R.make_events(_trig(w, ev_pairs), w)
    return R.summarize("I-A", ev["I-A"]), ev["I-A"]


def test_runner_planted_edge_is_kept_and_noise_is_not():
    good, ev = _planted_pipeline(0.08, 5)
    assert good["unseen"]["n"] >= 100 and good["verdict"] == "KEEP" and good["unseen"]["ci_lo"] > 0 and good["unseen"]["annual_pt"] >= 1.0 and all(good["conditions"].values())
    none, _ = _planted_pipeline(0.0, 6)
    assert none["verdict"] == "NO-EDGE OOS" and not (none["unseen"]["ci_lo"] > 0 and none["unseen"]["annual_pt"] >= 1.0)
    assert good["develop"]["n"] + good["unseen"]["n"] == good["n_eligible"] == len(ev)


def test_runner_negative_flag_I_C_scores_a_planted_decline():
    n_names, T = 40, 1500
    rng = np.random.default_rng(8)
    pairs = sorted({(int(rng.integers(0, n_names)), int(rng.integers(60, T - 40))) for _ in range(900)}, key=lambda p: p[1])
    w = _world(n_names=n_names, n_days=T, seed=8, edge_events=pairs, edge=-0.08)
    tr = {}
    for j, i in pairs:
        tr.setdefault(w["tickers"][j], {"I-A": [], "I-B": [], "I-C": []})["I-C"].append(str(w["dates"][i]))
    ev, _ = R.make_events(tr, w)
    s = R.summarize("I-C", ev["I-C"])
    assert s["verdict"] == "KEEP" and s["unseen"]["mean"] > 0 and s["unseen"]["gross_mean"] > s["unseen"]["mean"]


def test_runner_adv_matrix_rolling_mean():
    DV = np.tile(np.arange(100, dtype=float)[:, None] + 1, (1, 2))
    a = R.adv_matrix(DV, n=60, min_valid=40)
    assert np.isnan(a[38]).all() and a[39, 0] == pytest.approx(np.mean(np.arange(1, 41))) and a[99, 0] == pytest.approx(np.mean(np.arange(41, 101)))
