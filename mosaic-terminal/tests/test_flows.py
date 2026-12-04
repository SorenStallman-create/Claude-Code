"""Tests for mt/flows.py.

Offline tests use small saved real fixtures in tests/fixtures/flows/ (trimmed CFTC Socrata rows, pdftotext output of
House PTR PDFs, a FINRA CNMS snippet). Expected numbers were recomputed by hand / with pandas from the raw rows.
Live tests (network) check immutable history and only run with `pytest -m live`.
"""
import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from mt import cli, flows

FX = Path(__file__).parent / "fixtures" / "flows"
UTC = dt.timezone.utc


@pytest.fixture(autouse=True)
def _live_gate(request):
    if request.node.get_closest_marker("live") and "live" not in (request.config.getoption("-m") or ""):
        pytest.skip("live test: run with `pytest -m live`")


def fx(name):
    return (FX / name).read_text()


def fxj(name):
    return json.loads(fx(name))


def run_cli(capsys, *argv):
    cli.main(list(argv))
    return capsys.readouterr().out


def run_json(capsys, *argv):
    return json.loads(run_cli(capsys, *argv, "--json"))


def assert_meta(d):
    assert d["source"] and d["as_of"] and d["retrieved_utc"].endswith("Z")
    assert "warnings" in d


# ---------------------------------------------------------------- CFTC: numbers
def test_cftc_net_numbers_from_raw_rows():
    h = flows._rows_to_hist(fxj("cftc_tff_es.json"), flows.TFF)
    assert h[0]["date"] == "2026-11-24" and h[1]["date"] == "2026-11-17"
    # hand-recomputed from the raw row: asset_mgr long 1150142 - short 233592, lev 209829 - 442266
    assert h[0]["groups"]["AssetMgr"] == {"long": 1150142, "short": 233592, "net": 916550}
    assert h[0]["groups"]["LevFunds"]["net"] == -232437
    assert h[1]["groups"]["AssetMgr"]["net"] == 895049 and h[1]["groups"]["LevFunds"]["net"] == -234978
    assert h[0]["oi"] == 2177354


def test_cftc_gold_managed_money_net():
    h = flows._rows_to_hist(fxj("cftc_dis_gold.json"), flows.DIS)
    assert h[0]["date"] == "2026-11-24"
    assert h[0]["groups"]["MgdMoney"]["net"] == 122882 - 21471 == 101411


def test_cftc_summary_wow_and_percentile_match_independent_calc(monkeypatch):
    rows = fxj("cftc_tff_es.json")
    monkeypatch.setattr(flows, "_soda", lambda ds, **p: rows)
    s = flows._summ("ES", flows.TFF, "13874A")
    am = next(g for g in s["groups"] if g["group"] == "AssetMgr")
    assert am["net"] == 916550 and am["chg"] == 916550 - 895049
    nets = [int(r["asset_mgr_positions_long"]) - int(r["asset_mgr_positions_short"]) for r in rows][:156]
    expect = 100.0 * sum(n <= nets[0] for n in nets) / len(nets)
    assert am["pctile_3y"] == pytest.approx(expect, abs=0.05)
    assert s["pctile_n"] == 156 and s["pctile_window"] == ["2023-12-05", "2026-11-24"]
    pd = pytest.importorskip("pandas")
    ser = pd.Series(nets[::-1])
    assert am["pctile_3y"] == pytest.approx(ser.rank(method="max", pct=True).iloc[-1] * 100, abs=0.05)


def test_pctile_edge_cases():
    assert flows._pctile([1, 2, 3], 3) == 100.0
    assert flows._pctile([1, 2, 3], 1) == pytest.approx(33.3, abs=0.05)
    assert flows._pctile([], 1) is None


def test_cftc_json_and_text_have_meta(monkeypatch, capsys):
    rows = fxj("cftc_tff_es.json")
    monkeypatch.setattr(flows, "_hist", lambda ds, code, weeks_back=170: flows._rows_to_hist(rows, flows.TFF)
                        if ds == flows.TFF else flows._rows_to_hist(fxj("cftc_dis_gold.json"), flows.DIS))
    d = run_json(capsys, "cftc")
    assert_meta(d)
    assert d["as_of"] == "2026-11-24" and d["report_date"] == "2026-11-24"
    assert d["release_est"].startswith("2026-11-30T15:30")  # Thanksgiving week shifts Fri -> Mon
    assert "pctile_definition" in d and len(d["contracts"]) == 13
    out = run_cli(capsys, "cftc")
    assert "Source: " in out and "as of 2026-11-24" in out and "report date 2026-11-24" in out


# ---------------------------------------------------------------- CFTC: schedule / staleness
@pytest.mark.parametrize("report,release", [
    ("2026-11-17", "2026-11-20"),   # normal week: Friday
    ("2026-11-24", "2026-11-30"),   # Thanksgiving Thu -> Monday
    ("2026-12-01", "2026-12-04"),
    ("2026-06-16", "2026-06-22"),   # Juneteenth Fri -> Monday
    ("2025-01-21", "2025-01-27"),   # Monday holiday week (MLK/inauguration) -> following Monday
    ("2025-12-23", "2025-12-29"),   # Christmas Thu -> Monday
])
def test_cot_release_dates(report, release):
    r = flows.cot_release(dt.date.fromisoformat(report))
    assert r.date().isoformat() == release and (r.hour, r.minute) == (15, 30)


def test_cot_stale_detection():
    latest = dt.date(2026, 11, 24)
    fresh = flows.cot_status(latest, now=dt.datetime(2026, 12, 4, 1, 0, tzinfo=UTC))   # Thu evening ET
    assert fresh["stale"] is False and fresh["next_report_date"] == "2026-12-01"
    late = flows.cot_status(latest, now=dt.datetime(2026, 12, 5, 12, 0, tzinfo=UTC))    # Sat, release was Fri 15:30 ET
    assert late["stale"] is True and "2026-12-01" in late["warning"]
    gone = flows.cot_status(dt.date(2026, 10, 20), now=dt.datetime(2026, 12, 4, 1, 0, tzinfo=UTC))
    assert "discontinued" in gone["warning"]


# ---------------------------------------------------------------- CFTC: contract matching
def test_alias_es_resolves_by_code_not_fuzzy(monkeypatch):
    rows = fxj("cftc_tff_es.json")
    monkeypatch.setattr(flows, "_hist", lambda ds, code, weeks_back=170: flows._rows_to_hist(rows, ds))
    monkeypatch.setattr(flows, "_candidates", lambda q: pytest.fail("alias must not hit fuzzy search"))
    for a in ("es", "ES", "s&p 500", "spx"):
        r = flows._resolve(a)
        (ds, code), (name, _, _) = r["ranked"][0]
        assert (ds, code) == (flows.TFF, "13874A") and r["how"] == "alias" and "MICRO" not in name


def _cands(**over):
    c = {(flows.TFF, "13874A"): ("E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE", 2.0e6, "2026-11-24"),
         (flows.TFF, "13874U"): ("MICRO E-MINI S&P 500 INDEX - CHICAGO MERCANTILE EXCHANGE", 3.0e6, "2026-11-24"),
         (flows.TFF, "209742"): ("NASDAQ MINI - CHICAGO MERCANTILE EXCHANGE", 3.0e5, "2026-11-24"),
         (flows.DIS, "XOLD"): ("MINI SOYBEANS - CHICAGO BOARD OF TRADE", 9.0e6, "2026-10-20")}
    c.update(over)
    return c


def test_fuzzy_unique_prefix_is_unambiguous(monkeypatch):
    monkeypatch.setattr(flows, "_candidates", lambda q: {k: v for k, v in _cands().items() if "MICRO" in v[0]})
    r = flows._resolve("micro e-mini")
    assert r["ranked"][0][0][1] == "13874U" and not r["ambiguous"]


def test_fuzzy_ambiguous_is_flagged_and_discontinued_ranked_last(monkeypatch):
    monkeypatch.setattr(flows, "_candidates", lambda q: _cands())
    r = flows._resolve("mini")
    assert r["ambiguous"] and r["warnings"] and "ambiguous" in r["warnings"][0]
    codes = [k[1] for k, _ in r["ranked"]]
    assert codes[-1] == "XOLD"          # discontinued contract never wins on open interest
    assert len(codes) == 4              # everything is listed as an alternative


def test_fuzzy_no_match_raises(monkeypatch):
    monkeypatch.setattr(flows, "_candidates", lambda q: {})
    with pytest.raises(flows.MTError):
        flows._resolve("zzzz")


# ---------------------------------------------------------------- Congress: parser
def _parse(name):
    return flows._parse_ptr(fx(name))


@pytest.mark.parametrize("name", sorted(p.name for p in FX.glob("ptr_*.txt") if "scanned" not in p.name))
def test_ptr_row_counts_agree(name):
    r = _parse(name)
    assert r["rows_fs"] == r["rows_anchor"] == r["rows_datepairs"] == r["rows_parsed"] == len(r["trades"]) > 0
    assert r["warnings"] == []
    assert all(t["parse_confidence"] in ("high", "medium") for t in r["trades"])


def test_ptr_owner_type_partial_and_wrapped_amount():
    r = _parse("ptr_20035821_allen_sp_partial_wrap.txt")
    t = r["trades"]
    assert len(t) == 3 and r["filing_id"] == "20035821" and r["pdf_name"].endswith("Richard W. Allen")
    assert (t[0]["owner"], t[0]["type"], t[0]["ticker"], t[0]["tx_date"], t[0]["notified"], t[0]["amount"]) == \
        ("SP", "sell (partial)", "SHW", "2026-10-09", "2026-11-10", "$1,001 - $15,000")
    # '$15,001 -' / '$50,000' wrapped over two lines; no owner column = filer himself
    assert [(x["owner"], x["type"], x["ticker"], x["amount"]) for x in t[1:]] == [("Self", "buy", None, "$15,001 - $50,000")] * 2
    assert all(x["filing_status"] == "new" for x in t)


def test_ptr_multipage_all_rows_and_wrap_variants():
    r = _parse("ptr_20035434_peters_3page_sp.txt")
    assert r["pages"] == 4 and r["rows_parsed"] == 17          # pdftotext emits a trailing form feed
    assert all(x["owner"] == "SP" for x in r["trades"])
    first = r["trades"][0]
    assert (first["type"], first["tx_date"], first["amount"]) == ("sell", "2026-08-13", "$500,001 - $1,000,000")
    assert all(flows._AMT_OK.match(x["amount"]) for x in r["trades"])
    assert {x["type"] for x in r["trades"]} <= {"buy", "sell", "sell (partial)", "exchange"}


def test_ptr_exchange_and_dependent_child_owner():
    t = _parse("ptr_20035432_pfluger_exchange_dc.txt")["trades"]
    assert [(x["owner"], x["type"], x["ticker"]) for x in t] == [
        ("DC", "exchange", "CHTR"), ("Self", "exchange", "CHTR"), ("Self", "exchange", "LBRDK"), ("DC", "exchange", "LBRDK")]


def test_ptr_amended_filing_marked_and_id_column_stripped():
    t = _parse("ptr_20035444_rose_amended.txt")["trades"]
    assert len(t) == 1
    x = t[0]
    assert x["filing_status"] == "amended" and x["ticker"] == "GOOGL" and x["type"] == "sell"
    assert x["asset"].startswith("Alphabet") and "2000140445" not in x["asset"]
    assert x["amount"] == "$250,001 - $500,000" and x["tx_date"] == "2025-06-03"


def test_ptr_exact_cash_amount_parses():
    t = _parse("ptr_20035563_sessions_exact_amount.txt")["trades"]
    rezi = [x for x in t if x["ticker"] == "REZI"]
    assert len(rezi) == 1 and rezi[0]["amount"] == "$344.99" and rezi[0]["parse_confidence"] == "high"


def test_ptr_scanned_has_no_text_and_no_rows():
    r = flows._parse_ptr(fx("ptr_9116403_scanned.txt"))
    assert r["text_chars"] < 200 and r["rows_parsed"] == 0


def test_row_count_mismatch_produces_warning():
    txt = fx("ptr_20035821_allen_sp_partial_wrap.txt")
    broken = txt.replace("10/02/2026 11/10/2026", "10/02/2026 11/10/20", 1)  # break one transaction line
    r = flows._parse_ptr(broken)
    assert r["rows_parsed"] == 2 and r["warnings"] and "mismatch" in r["warnings"][0]


def test_confidence_levels():
    base = {"tx_date": "2026-01-02", "notified": "2026-01-03", "amount": "$1,001 - $15,000", "ticker": "AAPL",
            "asset_type": "ST"}
    assert flows._confidence(base)[0] == "high"
    assert flows._confidence({**base, "ticker": None})[0] == "medium"
    assert flows._confidence({**base, "amount": "$15,001 -"})[0] == "low"
    assert flows._confidence({**base, "tx_date": None})[0] == "low"


def test_lateness_rules():
    assert flows._lateness("2026-11-24", "2026-11-17", "2026-11-17", "new") == (7, False, None)
    d, late, why = flows._lateness("2026-11-23", "2026-10-20", "2026-10-20", "new")   # 34d: >30d after notification
    assert (d, late) == (34, True) and "notification" in why
    d, late, why = flows._lateness("2026-11-23", "2026-09-01", "2026-09-30", "new")   # 83d after trade
    assert (d, late) == (83, True) and "after trade" in why
    d, late, why = flows._lateness("2026-06-01", "2025-06-03", "2025-06-04", "amended")
    assert late is None and "amended" in why


def test_congress_run_flags_unparsed_with_url_and_meta(monkeypatch, capsys):
    today = dt.date.today().isoformat()
    names = {"20035821": "ptr_20035821_allen_sp_partial_wrap.txt", "20035444": "ptr_20035444_rose_amended.txt",
             "9116403": "ptr_9116403_scanned.txt"}
    idx = [{"member": f"M{i}", "last": "", "prefix": "", "state_dst": "XX01", "filing_type": "P", "filing_date": today,
            "doc_id": d, "year": "2026"} for i, d in enumerate(names)]
    monkeypatch.setattr(flows, "_house_index", lambda y: (idx, today))

    def fake(f):
        r = flows._parse_ptr(fx(names[f["doc_id"]]))
        if r["text_chars"] < 200:
            r["error"] = "scanned image PDF (no text layer): open the PDF manually"
        r["_ts"] = 1.0
        return r
    monkeypatch.setattr(flows, "_ptr_trades", fake)
    d = run_json(capsys, "congress", "--all", "--days", "5")
    assert_meta(d)
    assert d["as_of"] == today and d["parse_failures"] == 1
    assert d["unparsed_filings"][0]["url"].endswith("/2026/9116403.pdf")
    assert d["trades_parsed_total"] == 4
    am = [t for t in d["trades"] if t["amended"]]
    assert am and am[0]["late"] is None and any("amended" in w for w in d["warnings"])
    assert all("parse_confidence" in t and "delay_days" in t and "late" in t for t in d["trades"])
    out = run_cli(capsys, "congress", "--days", "5")
    assert "9116403.pdf" in out and "Source: " in out


# ---------------------------------------------------------------- FINRA
def _snippet_line(sym):
    return next(ln.split("|") for ln in fx("finra_cnms_20261202_snippet.txt").splitlines() if ln.split("|")[1] == sym)


def test_finra_ratio_equals_short_over_total_raw(monkeypatch, capsys):
    monkeypatch.setattr(flows, "_cget", lambda *a, **k: fx("finra_cnms_20261202_snippet.txt"))
    d = run_json(capsys, "short", "AAPL", "NVDA", "TSLA", "--date", "2026-12-02", "--hist", "1")
    assert_meta(d)
    assert d["as_of"] == "2026-12-02" and d["file"].endswith("CNMSshvol20261202.txt") and "off-exchange" in d["feed"]
    for t in d["tickers"]:
        raw = _snippet_line(t["ticker"])
        sv, tv = float(raw[2]), float(raw[4])
        assert t["latest"]["short_ratio_pct"] == pytest.approx(100 * sv / tv, abs=0.006)
        assert t["latest"]["short_volume"] == round(sv) and t["latest"]["total_volume"] == round(tv)
    aapl = d["tickers"][0]["latest"]
    assert aapl["short_ratio_pct"] == pytest.approx(46.53, abs=0.005)       # 4838688.68 / 10398019.67
    out = run_cli(capsys, "short", "AAPL", "--date", "2026-12-02", "--hist", "1")
    assert "Source: " in out and "as of 2026-12-02" in out and "off-exchange" in out


def test_finra_unknown_ticker_warns(monkeypatch, capsys):
    monkeypatch.setattr(flows, "_cget", lambda *a, **k: fx("finra_cnms_20261202_snippet.txt"))
    d = run_json(capsys, "short", "ZZZZ", "--date", "2026-12-02", "--hist", "1")
    assert d["tickers"][0]["latest"] is None and any("ZZZZ" in w for w in d["warnings"])


@pytest.mark.parametrize("now,expect", [
    (dt.datetime(2026, 12, 4, 1, 0, tzinfo=UTC), "2026-12-03"),    # Thu 20:00 ET (after publish)
    (dt.datetime(2026, 12, 3, 20, 0, tzinfo=UTC), "2026-12-02"),   # Thu 15:00 ET (before publish)
    (dt.datetime(2026, 12, 5, 15, 0, tzinfo=UTC), "2026-12-04"),   # Saturday
    (dt.datetime(2026, 12, 7, 13, 0, tzinfo=UTC), "2026-12-04"),   # Monday morning -> Friday
])
def test_expected_finra_date(now, expect):
    assert flows.expected_finra_date(now).isoformat() == expect


def test_finra_stale_file_warns(monkeypatch, capsys):
    monkeypatch.setattr(flows, "expected_finra_date", lambda now=None: dt.date(2026, 12, 4))
    monkeypatch.setattr(flows, "_cget", lambda *a, **k: fx("finra_cnms_20261202_snippet.txt"))

    class D(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 2)
    monkeypatch.setattr(flows.dt, "date", D)
    d = run_json(capsys, "short", "AAPL", "--hist", "1")
    assert d["as_of"] == "2026-12-02" and any("stale" in w for w in d["warnings"])


# ---------------------------------------------------------------- crypto
BTC_ROW = {"id": "bitcoin", "symbol": "btc", "name": "Bitcoin", "current_price": 52524, "market_cap": 1056780739570,
           "market_cap_rank": 1, "total_volume": 71211319415, "price_change_percentage_24h": -12.15018,
           "price_change_percentage_7d_in_currency": -15.4, "ath": 126080, "ath_change_percentage": -58.34,
           "last_updated": "2026-12-04T02:06:47.000Z"}


def _patch_crypto(monkeypatch, yahoo_price, stale=False):
    monkeypatch.setattr(flows, "_gecko_rows", lambda prm: ([BTC_ROW], 1796350000.0, stale))
    monkeypatch.setattr(flows, "_yahoo_price", lambda s: None if yahoo_price is None else
                        {"price": yahoo_price, "time": "2026-12-04T02:06:00Z"})


def test_crypto_price_check_ok(monkeypatch, capsys):
    _patch_crypto(monkeypatch, 52521.6)
    d = run_json(capsys, "crypto", "btc")
    assert_meta(d)
    c = d["coins"][0]
    assert c["price_check"]["ok"] is True and abs(c["price_check"]["diff_pct"]) < 0.01
    assert d["as_of"] == "2026-12-04T02:06:47Z"
    assert not any("differ" in w for w in d["warnings"])


def test_crypto_warns_when_sources_disagree_over_1pct(monkeypatch, capsys):
    _patch_crypto(monkeypatch, 50000.0)           # CoinGecko is +5.05% above
    d = run_json(capsys, "crypto", "btc")
    assert d["coins"][0]["price_check"]["ok"] is False
    assert any("BTC" in w and "differ" in w for w in d["warnings"])
    out = run_cli(capsys, "crypto", "btc")
    assert "WARNING" in out and "Source: " in out


def test_crypto_yahoo_unavailable_and_stale_cache(monkeypatch, capsys):
    _patch_crypto(monkeypatch, None, stale=True)
    d = run_json(capsys, "crypto", "btc")
    assert d["coins"][0]["price_check"] is None and d["stale_cache"] is True
    assert any("cross-check unavailable" in w for w in d["warnings"]) and any("rate-limited" in w for w in d["warnings"])


def test_footer_marks_cached_age(capsys):
    flows._footer({"source": "x", "as_of": "d", "retrieved_utc": "t", "cache_age_s": 300, "warnings": []})
    assert "cached, 300s old" in capsys.readouterr().out


# ================================================================ live (network), immutable history
@pytest.mark.live
def test_live_cftc_es_past_report_net_matches_hand_calc():
    import requests
    r = requests.get(flows.CFTC.format(flows.TFF), params={
        "$where": "cftc_contract_market_code='13874A' AND report_date_as_yyyy_mm_dd='2026-11-17T00:00:00.000'"},
        timeout=60).json()
    assert len(r) == 1
    h = flows._rows_to_hist(r, flows.TFF)[0]
    assert h["groups"]["AssetMgr"]["net"] == 1122337 - 227288 == 895049
    assert h["groups"]["LevFunds"]["net"] == 197833 - 432811 == -234978
    assert h["oi"] == 2096958


@pytest.mark.live
@pytest.mark.parametrize("ds,code,group,lo,sh", [
    (flows.TFF, "13874A", "AssetMgr", "asset_mgr_positions_long", "asset_mgr_positions_short"),
    (flows.TFF, "043602", "LevFunds", "lev_money_positions_long", "lev_money_positions_short"),
    (flows.DIS, "088691", "MgdMoney", "m_money_positions_long_all", "m_money_positions_short_all"),
])
def test_live_percentile_matches_pandas(ds, code, group, lo, sh):
    pd = pytest.importorskip("pandas")
    import requests
    raw = requests.get(flows.CFTC.format(ds), params={
        "$where": f"cftc_contract_market_code='{code}' AND report_date_as_yyyy_mm_dd>='2023-01-01'",
        "$order": "report_date_as_yyyy_mm_dd ASC", "$limit": 5000}, timeout=60).json()
    df = pd.DataFrame(raw).drop_duplicates("report_date_as_yyyy_mm_dd").sort_values("report_date_as_yyyy_mm_dd")
    net = (df[lo].astype(float) - df[sh].astype(float)).tail(156)
    expect = net.rank(method="max", pct=True).iloc[-1] * 100
    s = flows._summ("x", ds, code)
    g = next(x for x in s["groups"] if x["group"] == group)
    assert g["net"] == int(net.iloc[-1]) and g["pctile_3y"] == pytest.approx(expect, abs=0.05)


@pytest.mark.live
def test_live_alias_es_is_emini_not_micro():
    r = flows._resolve("es")
    (ds, code), (name, _, _) = r["ranked"][0]
    assert code == "13874A" and name.startswith("E-MINI S&P 500") and "MICRO" not in name


@pytest.mark.live
def test_live_finra_past_file_line():
    import requests
    txt = requests.get(flows.FINRA.format("20261202"), timeout=60).text
    rows = {ln.split("|")[1]: ln.split("|") for ln in txt.splitlines()[1:] if ln.count("|") >= 5}
    a = rows["AAPL"]
    assert (a[0], float(a[2]), float(a[3]), float(a[4])) == (
        "20261202", 4838688.680445, 22882.0, 10398019.666909)
    parsed = flows._parse_finra(txt)["AAPL"]
    assert round(100 * parsed[0] / parsed[2], 2) == 46.53


@pytest.mark.live
@pytest.mark.skipif(not shutil.which("pdftotext"), reason="pdftotext not installed")
def test_live_ptr_pdf_matches_saved_parse():
    pdf = flows._fetch_pdf(flows.HOUSE_PTR.format(2026, 20035821))   # retries the Clerk site's transient 403s
    r = flows._parse_ptr(flows._pdf_text(pdf))
    saved = flows._parse_ptr(fx("ptr_20035821_allen_sp_partial_wrap.txt"))
    assert r["trades"] == saved["trades"] and r["rows_parsed"] == 3


@pytest.mark.live
def test_live_crypto_btc_agrees_with_yahoo(capsys):
    d = run_json(capsys, "crypto", "btc")
    pc = d["coins"][0]["price_check"]
    if pc is None:
        pytest.skip("Yahoo unavailable")
    assert abs(pc["diff_pct"]) <= flows.PRICE_TOL_PCT, d["warnings"]
