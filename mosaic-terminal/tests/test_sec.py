"""Tests for mt/sec.py. Offline tests use trimmed real SEC payloads in tests/fixtures/sec/.
Live tests (pytest -m live) assert immutable historical values straight from SEC."""
import json
import re
from argparse import Namespace
from datetime import date
from pathlib import Path

import pytest

from mt import sec
from mt.core import MTError

FX = Path(__file__).parent / "fixtures" / "sec"
TODAY = date(2026, 12, 4)


def load(name):
    return (FX / name).read_text()


def facts(name):
    return json.loads(load(name))


def fund(name, ticker, today=TODAY):
    cf = facts(name)
    return sec._fund_from_facts(cf, ticker, cf["cik"], today=today)


# ------------------------------------------------------------------ helpers / provenance
def test_rnd_removes_float_noise():
    assert sec._rnd(2.1000000000000005) == 2.1
    assert sec._rnd(12) == 12
    assert sec._rnd(None) is None


def test_cik_for_uses_ticker_table(monkeypatch):
    monkeypatch.setattr(sec, "_tickers", lambda: [{"ticker": "BRK-B", "cik_str": 1067983, "title": "BERKSHIRE"}])
    assert sec.cik_for("brk.b") == 1067983
    with pytest.raises(MTError):
        sec.cik_for("NOPE")


def test_emit_prints_source_footer(capsys):
    data = sec._prov({"x": 1}, "SEC TEST", "2026-01-01")
    assert set(["source", "as_of", "retrieved_utc"]) <= set(data)
    sec._emit(Namespace(json=False), data, lambda d: print("body"))
    out = capsys.readouterr().out
    assert out.strip().splitlines()[-1].startswith("Source: SEC TEST | as of 2026-01-01")


def test_emit_json_keeps_provenance(capsys):
    data = sec._prov({"x": 1}, "SEC TEST", "2026-01-01")
    sec._emit(Namespace(json=True), data, lambda d: None)
    d = json.loads(capsys.readouterr().out)
    assert d["source"] == "SEC TEST" and d["as_of"] == "2026-01-01" and d["retrieved_utc"].endswith("Z")


# ------------------------------------------------------------------ fundamentals
def test_fund_aapl_fiscal_year_values_and_checks():
    d = fund("companyfacts_aapl_trim.json", "AAPL")
    assert d["revenue"] == {"value": 478_834_000_000, "period_end": "2026-09-26", "basis": "FY"}
    assert d["net_income"]["value"] == 132_175_000_000
    assert d["eps_diluted"]["value"] == 8.98
    assert d["as_of"] == "2026-09-26"
    assert d["source"].startswith("SEC EDGAR XBRL")
    assert len(d["quarters"]) == 8
    assert d["quarters"][0]["derived"] is True          # Q4 = FY - 9M
    assert d["checks"] and all(c["diff_pct"] <= 0.5 for c in d["checks"])
    assert not any("differs" in w or "!=" in w for w in d["warnings"])
    assert d["gross_margin_pct"] == round(d["gross_profit"]["value"] / d["revenue"]["value"] * 100, 2)


def test_fund_no_float_noise_in_output():
    d = fund("companyfacts_aapl_trim.json", "AAPL")
    vals = [d["eps_diluted"]["value"]] + [q["eps_diluted"] for q in d["quarters"] if q["eps_diluted"] is not None]
    for v in vals:
        assert re.fullmatch(r"-?\d+(\.\d{1,4})?", repr(v)), v


def test_fund_stale_warning():
    d = fund("companyfacts_aapl_trim.json", "AAPL", today=date(2027, 12, 1))
    assert any(w.startswith("stale") for w in d["warnings"])


def test_fund_ignores_proxy_statement_facts():
    # TSLA's DEF 14A re-reports FY2025 NetIncomeLoss as 3,855M (ProfitLoss); the 10-K says 3,794M.
    d = fund("companyfacts_tsla_trim.json", "TSLA")
    assert d["net_income"]["basis"] == "TTM"
    assert d["net_income"]["value"] == 3_794_000_000 - 2_954_000_000 + 2_378_000_000 == 3_218_000_000


def test_fund_52_53_week_year_derives_16_week_q4():
    d = fund("companyfacts_cost_trim.json", "COST")
    assert d["revenue"]["basis"] == "FY" and d["revenue"]["period_end"] == "2026-08-30"
    assert d["quarters"][0]["period_end"] == "2026-08-30" and d["quarters"][0]["derived"]
    assert any(c["diff_pct"] <= 0.5 for c in d["checks"])


def test_fund_prefers_total_revenue_tag_and_warns():
    d = fund("companyfacts_crmt_trim.json", "CRMT")
    assert d["revenue"]["value"] == 1_085_561_000                 # total revenues incl. interest income
    assert any("other tags" in w for w in d["warnings"])


def _mkfacts(entries, tag="Revenues"):
    return {tag: {"units": {"USD": entries}}}


def _e(s, e, v, form="10-Q", fp="Q1", filed="2026-01-01"):
    return {"start": s, "end": e, "val": v, "form": form, "fp": fp, "filed": filed}


def test_flow_quarters_h1_minus_q2_gives_q1_and_restated_flag():
    f = _mkfacts([
        _e("2025-04-01", "2025-06-30", 40),            # Q2 direct
        _e("2025-01-01", "2025-06-30", 100),           # H1
        _e("2025-01-01", "2025-06-30", 101, filed="2026-02-01"),   # restated later
        _e("2025-07-01", "2025-09-30", 55, fp="Q3"),
        _e("2025-01-01", "2025-09-30", 160, fp="Q3"),
    ])
    q, a, y, meta = sec._flow_quarters(f, ["Revenues"], "USD")
    assert q["2025-03-31"]["val"] == 61 and q["2025-03-31"]["derived"]      # latest-filed H1 (101) - Q2 (40)
    assert q["2025-06-30"]["val"] == 40 and not q["2025-06-30"]["derived"]
    assert q["2025-09-30"]["val"] == 55
    assert q["2025-03-31"]["restated"] is True
    assert set(y) == {"2025-06-30", "2025-09-30"}


def test_flow_quarters_skips_facts_without_fiscal_period():
    f = _mkfacts([_e("2025-01-01", "2025-12-31", 3794, form="10-K", fp="FY"),
                  {"start": "2025-01-01", "end": "2025-12-31", "val": 3855, "form": "DEF 14A", "filed": "2026-10-19"}])
    q, a, y, meta = sec._flow_quarters(f, ["Revenues"], "USD")
    assert a["2025-12-31"]["val"] == 3794


def test_ttm_prefers_four_quarters_and_falls_back_to_ytd():
    q = {f"2025-{m}": {"val": v, "start": "x", "derived": False} for m, v in
         [("03-31", 10), ("06-30", 20), ("09-30", 30), ("12-31", 40)]}
    assert sec._ttm(q, {}, {})[0] == 100 and sec._ttm(q, {}, {})[2] == "TTM"
    assert sec._ttm({}, {}, {"2026-09-30": {"val": 7, "days": 273, "start": "2026-01-01"}}) == (7, "2026-09-30", "YTD")


# ------------------------------------------------------------------ form 4 / insider
def test_parse_form4_flags_10b5_1():
    nm, role, txs = sec.parse_form4(load("form4_2026-12-03.xml"))
    assert nm == "Newstead Jennifer" and "GC" in role
    assert len(txs) == 1 and txs[0]["code"] == "S" and txs[0]["plan_10b5_1"] is True
    assert txs[0]["shares"] == 2398 and txs[0]["price"] > 0 and txs[0]["owned_after"] is not None


def test_parse_form4_no_plan_flag():
    nm, role, txs = sec.parse_form4(load("form4_2026-11-30.xml"))
    assert nm == "Khan Sabih" and len(txs) == 2
    assert all(t["code"] == "S" and not t["plan_10b5_1"] for t in txs)


def _filing(acc, filed, form="4"):
    return {"accessionNumber": acc, "filingDate": filed, "form": form, "primaryDocument": "x.xml"}


def test_insider_summary_cap_warning_and_10b5_1(monkeypatch):
    xmls = {"a1": load("form4_2026-12-03.xml"), "a2": load("form4_2026-11-30.xml")}
    fl = [_filing("a1", "2026-12-03"), _filing("a2", "2026-11-30")]
    out = sec._insider_from_filings(1, "AAPL", fl, 7, 90, 10, False, "2026-09-01", fetch_xml=lambda r: xmls[r["accessionNumber"]])
    s = out["summary"]
    assert s["sell_count"] == 3 and s["buy_count"] == 0 and s["sell_count_10b5_1"] == 1
    exp = sum(t["shares"] * t["price"] for x in xmls.values() for t in sec.parse_form4(x)[2])
    assert s["open_mkt_sell_value"] == pytest.approx(exp, rel=1e-9)
    assert s["net_value"] == -s["open_mkt_sell_value"]
    assert any("--max-filings" in w and "7" in w for w in out["warnings"])
    assert out["source"] and out["as_of"] == max(r["tx_date"] for r in out["transactions"])


def test_insider_no_cap_warning_when_complete():
    xmls = {"a1": load("form4_2026-12-03.xml")}
    out = sec._insider_from_filings(1, "AAPL", [_filing("a1", "2026-12-03")], 0, 90, 10, False, "2026-09-01",
                                    fetch_xml=lambda r: xmls[r["accessionNumber"]])
    assert not any("--max-filings" in w for w in out["warnings"])


def test_amendment_rows_are_deduped_to_latest_accession():
    base = {"insider": "A", "tx_date": "2026-01-02", "code": "S", "shares": 10, "price": 5.0, "security": "Common", "owned_after": 1}
    rows = [dict(base, accession="orig", filed="2026-01-03"), dict(base, accession="amend", filed="2026-01-10"),
            dict(base, accession="other", filed="2026-01-03", shares=11)]
    kept, dropped = sec._dedupe_amendments(rows)
    assert dropped == 1 and {r["accession"] for r in kept} == {"amend", "other"}


# ------------------------------------------------------------------ 13F
def test_infotable_aggregates_lines_per_cusip():
    pos, nlines = sec._parse_infotable(load("brk_trim_infotable.xml"))
    assert nlines == 13
    assert len(pos) == 2                                       # Apple + Coca-Cola
    apple = pos[("037833100", "")]
    assert apple["lines"] == 12 and apple["value"] > 7e10 and apple["shares"] > 2e8


def test_scion_summary_matches_infotable_exactly():
    for tag in ("cur", "prior"):
        pos, n = sec._parse_infotable(load(f"scion_{tag}_infotable.xml"))
        s = sec._parse_primary(load(f"scion_{tag}_primary_doc.xml"))
        assert s["table_entry_total"] == n
        assert sum(p["value"] for p in pos.values()) == s["table_value_total"]
        chk = sec._check_summary({"positions": pos, "lines": n, "summary": s})
        assert chk["checked"] and chk["value_match"] and chk["entries_match"]


def test_summary_mismatch_is_detected():
    pos, n = sec._parse_infotable(load("scion_cur_infotable.xml"))
    s = sec._parse_primary(load("scion_cur_primary_doc.xml"))
    s["table_value_total"] += 5000
    s["table_entry_total"] += 1
    chk = sec._check_summary({"positions": pos, "lines": n, "summary": s})
    assert chk["value_match"] is False and chk["entries_match"] is False
    assert sec._check_summary({"positions": pos, "lines": n, "summary": None})["checked"] is False


def test_compare_classifies_changes():
    cur = {("A", ""): {"value": 100.0, "shares": 10.0}, ("B", ""): {"value": 50.0, "shares": 5.0},
           ("C", ""): {"value": 30.0, "shares": 3.0}, ("D", ""): {"value": 20.0, "shares": 2.0}}
    prior = {("A", ""): {"value": 90.0, "shares": 10.0, "issuer": "A"}, ("B", ""): {"value": 40.0, "shares": 4.0},
             ("C", ""): {"value": 40.0, "shares": 6.0}, ("Z", ""): {"value": 9.0, "shares": 1.0, "issuer": "Z", "cusip": "Z"}}
    for k, v in cur.items():
        v.update(cusip=k[0], put_call="", issuer=k[0])
    plist, sold, total = sec._compare(cur, prior)
    ch = {p["cusip"]: p["change"] for p in plist}
    assert ch == {"A": "unchanged", "B": "added", "C": "trimmed", "D": "new"}
    assert [s["cusip"] for s in sold] == ["Z"] and total == 200.0
    assert plist[0]["pct_portfolio"] == 50.0


def test_scion_quarter_over_quarter_has_new_and_sold_out():
    cur, _ = sec._parse_infotable(load("scion_cur_infotable.xml"))
    prior, _ = sec._parse_infotable(load("scion_prior_infotable.xml"))
    plist, sold, total = sec._compare(cur, prior)
    assert "new" in {p["change"] for p in plist} and sold


def test_pick_filings_groups_amendments_by_period():
    rows = [
        {"form": "13F-HR/A", "filingDate": "2026-09-02", "reportDate": "2026-06-30", "accessionNumber": "3"},
        {"form": "13F-HR", "filingDate": "2026-08-14", "reportDate": "2026-06-30", "accessionNumber": "2"},
        {"form": "13F-HR", "filingDate": "2026-05-15", "reportDate": "2026-03-31", "accessionNumber": "1"},
    ]
    picked = sec._pick_filings(rows)
    assert [p[0] for p in picked] == ["2026-06-30", "2026-03-31"]
    assert picked[0][1]["accessionNumber"] == "2" and [a["accessionNumber"] for a in picked[0][2]] == ["3"]


def test_value_factor_thousands_before_2023():
    assert sec._value_factor({"filingDate": "2022-11-14"}) == 1000
    assert sec._value_factor({"filingDate": "2023-02-14"}) == 1


# ------------------------------------------------------------------ filing text
def test_html_to_text_strips_scripts_hidden_xbrl_and_joins_cells():
    h = ("<html><head><title>t</title><style>p{}</style></head><body><ix:header><div>HIDDEN</div></ix:header>"
         "<p>Hello&nbsp;<b>world</b></p><table><tr><td>Rev</td><td>10</td></tr></table><script>x=1</script></body></html>")
    t = sec.html_to_text(h)
    assert "HIDDEN" not in t and "x=1" not in t and "p{}" not in t
    assert "Hello world" in t and "Rev | 10" in t


def test_resolve_filing_url_passthrough_and_bad_input():
    u = "https://www.sec.gov/Archives/edgar/data/1/000000000026000001/a.htm"
    assert sec._resolve_filing_url(u) == u
    with pytest.raises(MTError):
        sec._resolve_filing_url("not-an-accession")


# ------------------------------------------------------------------ live (network) tests
@pytest.mark.live
def test_live_aapl_fy2023_matches_10k():
    # Apple 10-K for FY ended 2023-09-30: net sales $383,285M, net income $96,995M, diluted EPS $6.13
    cik = sec.cik_for("AAPL")
    cf = sec.get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", sec=True, ttl=3600)
    us = cf["facts"]["us-gaap"]
    _, rev, _, _ = sec._flow_quarters(us, sec.REV_TAGS, "USD", total=True)
    _, ni, _, _ = sec._flow_quarters(us, sec.NI_TAGS, "USD")
    _, eps, _, _ = sec._flow_quarters(us, sec.EPS_TAGS, "USD/shares")
    assert rev["2023-09-30"]["val"] == 383_285_000_000 and rev["2023-09-30"]["fp"] == "FY"
    assert ni["2023-09-30"]["val"] == 96_995_000_000
    assert eps["2023-09-30"]["val"] == 6.13


@pytest.mark.live
def test_live_fund_json_has_provenance_and_consistent_checks():
    d = sec._fund_data("AAPL")
    assert d["source"] and d["as_of"] and d["retrieved_utc"]
    assert all(c["diff_pct"] <= 0.5 for c in d["checks"])


@pytest.mark.live
def test_live_berkshire_13f_2025q3_matches_own_summary_page():
    cik = 1067983
    row = next(r for r in sec._recent_rows(cik) if r["form"] == "13F-HR" and r["reportDate"] == "2025-09-30")
    assert row["accessionNumber"] == "0001193125-25-282901"
    loaded = sec._load_13f(cik, row)
    chk = sec._check_summary(loaded)
    assert chk["checked"] and chk["value_match"] and chk["entries_match"]
    assert chk["table_value_total"] == 267_334_501_955 and chk["table_entry_total"] == 115
    assert len(loaded["positions"]) < loaded["lines"]            # issuers aggregated from more infotable lines


@pytest.mark.live
def test_live_form4_amend_free_parse_roundtrip():
    cik = sec.cik_for("AAPL")
    r = next(r for r in sec._recent_rows(cik, extra_pages=False) if r["form"] == "4")
    nm, role, txs = sec.parse_form4(sec._sec_get(sec._doc_url(cik, r["accessionNumber"], r["primaryDocument"].split("/")[-1]), ttl=10 ** 8))
    assert nm and txs and all(t["code"] for t in txs)
