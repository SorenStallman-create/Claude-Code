"""macro.py tests. Offline: real trimmed fixtures in tests/fixtures/macro (captured 2026-12-04) with a frozen clock.
Live (@pytest.mark.live): immutable history only (FRED/Treasury values that never get revised)."""
import csv
import io
import json
import re
from argparse import Namespace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from mt import macro
from mt.core import MTError

FX = Path(__file__).parent / "fixtures" / "macro"
NOW = datetime(2026, 12, 4, 13, 0, tzinfo=timezone.utc)  # Fri 08:00 ET: Treasury 12-03 is current, FRED lags 1bd


def fx(name):
    return (FX / name).read_text(encoding="utf-8")


# ---------------- harness ----------------
class Net:
    """Fake network: serves fixtures for macro.get / macro.get_json. `override` maps substring -> text or Exception."""

    def __init__(self, override=None):
        self.override = override or {}
        self.calls = []

    def get(self, url, params=None, **kw):
        self.calls.append((url, params))
        for k, v in self.override.items():
            if k in url or (params and k == params.get("id")):
                if isinstance(v, Exception):
                    raise v
                if "fredgraph" in url and (params or {}).get("cosd"):
                    lines = v.splitlines()
                    return "\n".join(lines[:1] + [l for l in lines[1:] if l.split(",")[0] >= params["cosd"]]) + "\n"
                return v
        if "treasury.gov" in url:
            year = re.search(r"/(\d{4})/all", url).group(1)
            return fx(f"treasury_{year}.csv")
        if "fredgraph" in url:
            lines = fx(f"fred_{params['id']}.csv").splitlines()
            cosd = (params or {}).get("cosd")
            return "\n".join(lines[:1] + [l for l in lines[1:] if not cosd or l.split(",")[0] >= cosd]) + "\n"
        if url == macro.BLS_ICS:
            return fx("bls.ics")
        if url == macro.FED_CAL:
            return fx("fed_calendar.json").lstrip("﻿")
        if "headline" in url:
            return fx("yahoo_rss.xml")
        if "press_" in url:
            return fx("fed_press.xml")
        raise AssertionError(f"unexpected url {url}")

    def get_json(self, url, params=None, **kw):
        if "fng" in url:
            return json.loads(fx("fng.json"))
        key = {"^VIX": "VIX", "DX-Y.NYB": "DXY", "CL=F": "CL", "GC=F": "GC", "BTC-USD": "BTC"}[url.rsplit("/", 1)[1]]
        return json.loads(fx(f"yahoo_chart_{key}.json"))


@pytest.fixture
def net(monkeypatch):
    def _make(override=None, now=NOW):
        n = Net(override)
        monkeypatch.setattr(macro, "get", n.get)
        monkeypatch.setattr(macro, "get_json", n.get_json)
        monkeypatch.setattr(macro, "now_utc", lambda: now)
        return n
    return _make


def pts(name):
    """Independent CSV read of a FRED fixture -> [(date, float)] without the module's parser."""
    return [(r[0], float(r[1])) for r in list(csv.reader(io.StringIO(fx(name))))[1:] if len(r) > 1 and r[1] not in ("", ".")]


# ---------------- calendars / staleness ----------------
def test_federal_holidays_match_treasury_gaps():
    h = macro.holidays(2026, "federal")
    assert {date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 5, 25), date(2026, 6, 19),
            date(2026, 7, 3), date(2026, 9, 7), date(2026, 10, 12), date(2026, 11, 11), date(2026, 11, 26),
            date(2026, 12, 25)} == h  # Jul 4 2026 is a Saturday -> observed Fri Jul 3
    # every date present in the saved Treasury file is a business day; the gaps are exactly the holidays
    have = set(macro.parse_treasury_csv(fx("treasury_2026.csv")))
    assert all(macro.is_bday(date.fromisoformat(d)) for d in have)
    assert not macro.is_bday(date(2026, 11, 11)) and "2026-11-11" not in have and "2026-11-26" not in have


def test_market_vs_federal_calendar():
    assert date(2026, 4, 3) in macro.holidays(2026, "market") and date(2025, 4, 18) in macro.holidays(2025, "market")  # Good Friday
    assert date(2026, 10, 12) not in macro.holidays(2026, "market") and date(2026, 10, 12) in macro.holidays(2026, "federal")
    # New Year on a Saturday: NYSE open on the Friday before; federal observes it
    assert not macro.is_bday(date(2021, 12, 31), "federal") and macro.is_bday(date(2021, 12, 31), "market")
    assert macro.is_bday(date(2026, 12, 6), "24x7")


def test_freshness_rules(net):
    net(now=NOW)  # Fri 08:00 ET
    assert macro.freshness("2026-12-03", "treasury") == {"stale": False, "bd_behind": 0, "expected": "2026-12-03"}
    assert not macro.freshness("2026-12-02", "fred")["stale"]            # FRED may lag one business day
    f = macro.freshness("2026-12-01", "fred")
    assert f["stale"] and f["bd_behind"] == 2
    assert macro.freshness("2026-12-02", "treasury")["stale"]
    net(now=datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc))            # Saturday: expect Friday's prints
    assert macro.freshness("2026-12-04", "treasury")["bd_behind"] == 0
    net(now=datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc))           # Fri 10:00 ET after Thanksgiving: Wed's print is current
    assert macro.freshness("2026-11-25", "treasury") == {"stale": False, "bd_behind": 0, "expected": "2026-11-25"}
    net(now=datetime(2026, 11, 27, 23, 30, tzinfo=timezone.utc))          # 18:30 ET: Friday's curve is due; 11-26 holiday not counted
    assert macro.freshness("2026-11-25", "treasury")["bd_behind"] == 1
    assert macro.freshness(None, "fred")["stale"]


# ---------------- Treasury + FRED ----------------
def test_parse_treasury_csv_matches_raw():
    cur = macro.parse_treasury_csv(fx("treasury_2026.csv"))
    assert cur["2026-12-03"]["10y"] == 5.08 and cur["2026-12-03"]["2y"] == 4.86 and cur["2026-12-02"]["10y"] == 5.07
    assert set(cur["2026-12-03"]) == set(macro.TENORS)
    rows = list(csv.DictReader(io.StringIO(fx("treasury_2026.csv"))))
    assert len(rows) == len(cur)


def test_macro_data_offline(net):
    n = net()
    d = macro.macro_data()
    y = {r["tenor"]: r for r in d["yields"]}
    assert d["yield_source"] == "Treasury.gov" and all(r["source"] == "Treasury.gov" for r in d["yields"])
    assert y["10y"]["yield"] == 5.08 and y["10y"]["as_of"] == "2026-12-03" and y["10y"]["chg_bp"] == 1.0
    assert y["2y"]["yield"] == 4.86 and y["2y"]["chg_bp"] == 0.0
    assert d["spreads"]["2s10s"] == {"bp": 22.0, "chg_bp": 1.0, "as_of": "2026-12-03"}
    assert d["spreads"]["3m10y"]["bp"] == 74.0                                  # 5.08 - 4.34
    # FRED-only series keep their own (earlier) dates and are labelled FRED
    o = {r["key"]: r for r in d["rates_other"]}
    assert o["hy_oas"]["value"] == 3.48 and o["hy_oas"]["as_of"] == "2026-12-02" and o["hy_oas"]["source"] == "FRED"
    assert o["breakeven_10y"]["as_of"] == "2026-12-03"
    assert d["crosscheck"]["checked"] > 0 and d["crosscheck"]["mismatches"] == []
    assert d["stale"] == [] and d["warnings"] == [] and d["mixed_dates"] is True
    assert d["latest_data_date"] == "2026-12-03" and d["oldest_value_date"] == "2026-12-02"
    assert d["retrieved_utc"] == "2026-12-04T13:00:00Z"
    for m in d["markets"]:
        assert m["source"] == "Yahoo Finance" and m["as_of"]
    json.dumps(d)  # serialisable


def test_btc_date_is_utc_not_et(net):
    net()
    q = macro.yahoo_last("BTC-USD")
    ts = json.loads(fx("yahoo_chart_BTC.json"))["chart"]["result"][0]["meta"]["regularMarketTime"]
    assert q["date"] == datetime.fromtimestamp(ts, timezone.utc).date().isoformat() and q["tz"] == "UTC"
    vix = macro.yahoo_last("^VIX")
    assert vix["tz"] == "America/Chicago" and vix["prev_date"] < vix["date"]
    gc = macro.yahoo_last("GC=F")
    assert gc["prev_date"] < gc["date"] and gc["prev"] != gc["last"]


def test_render_macro_header_and_footer(net, capsys):
    net()
    macro.render_macro(macro.macro_data())
    out = capsys.readouterr().out
    assert "latest data 2026-12-03" in out and "MIXED DATES" in out and "as of 2026-12-04" not in out
    assert "Source: Treasury.gov" in out and "| stale: none |" in out


def test_stale_flagged_when_clock_moves_on(net, capsys):
    net(now=datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc))  # Tue 10:00 ET, nothing new since Thu
    d = macro.macro_data()
    assert d["stale"] and all(y["stale"] for y in d["yields"])
    macro.render_macro(d)
    out = capsys.readouterr().out
    assert "STALE" in out and "stale: none" not in out


def test_crosscheck_flags_gap_over_1bp(net):
    bad = fx("fred_DGS10.csv").replace("2026-12-02,5.07", "2026-12-02,5.10")  # treasury says 5.07 -> 3bp
    net({"DGS10": bad})
    d = macro.macro_data()
    assert d["crosscheck"]["mismatches"] and d["crosscheck"]["mismatches"][0]["diff_bp"] == -3.0
    assert any("differ by 3bp on 2026-12-02 10y" in w for w in d["warnings"])
    ok = fx("fred_DGS10.csv").replace("2026-12-02,5.07", "2026-12-02,5.06")  # exactly 1bp is tolerated
    net({"DGS10": ok})
    assert macro.macro_data()["crosscheck"]["mismatches"] == []


def test_treasury_outage_falls_back_to_fred(net):
    net({"treasury.gov": MTError("HTTP 503")})
    d = macro.macro_data()
    y = {r["tenor"]: r for r in d["yields"]}
    assert d["yield_source"] == "FRED" and y["10y"]["as_of"] == "2026-12-02" and y["10y"]["yield"] == 5.07
    assert any("Treasury.gov unavailable" in w for w in d["warnings"])
    r = macro.rates_data()
    assert r["source"] == "FRED" and r["date"] == "2026-12-02"


def test_rates_offline(net):
    net()
    r = macro.rates_data()
    assert r["source"] == "Treasury.gov" and r["date"] == "2026-12-03" and r["stale"] == []
    assert r["compare_dates"] == {"1w": "2026-11-26", "1m": "2026-11-03", "1y": "2025-12-03"}
    assert r["actual_dates"]["1w"] == "2026-11-25"           # 11-26 Thanksgiving: falls back to the prior print
    c = {x["tenor"]: x for x in r["curve"]}
    t26 = {row["Date"]: row for row in csv.DictReader(io.StringIO(fx("treasury_2026.csv")))}
    t25 = {row["Date"]: row for row in csv.DictReader(io.StringIO(fx("treasury_2025.csv")))}
    assert c["10y"]["latest"] == float(t26["12/03/2026"]["10 Yr"])
    assert c["10y"]["1w"] == float(t26["11/25/2026"]["10 Yr"])
    assert c["10y"]["1m"] == float(t26["11/03/2026"]["10 Yr"])
    assert c["10y"]["1y"] == float(t25["12/03/2025"]["10 Yr"])
    assert c["10y"]["chg_1y_bp"] == round((c["10y"]["latest"] - c["10y"]["1y"]) * 100, 1)
    assert [x["tenor"] for x in r["curve"]] == macro.TENORS and r["crosscheck"]["mismatches"] == []


def test_shift_month_clamps():
    assert macro.shift(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert macro.shift(date(2024, 2, 29), 12) == date(2023, 2, 28)
    assert macro.shift(date(2026, 1, 15), 1) == date(2025, 12, 15)


# ---------------- fred ----------------
def _fred_args(**k):
    return Namespace(**{"series": "DGS10", "since": None, "last": None, **k})


def test_fred_stats_match_pandas(net):
    pd = pytest.importorskip("pandas")
    net({"DGS10": fx("fred_DGS10_long.csv")})
    s = pd.read_csv(io.StringIO(fx("fred_DGS10_long.csv")), na_values=["."]).dropna()
    s.columns = ["d", "v"]
    assert len(s) < len(fx("fred_DGS10_long.csv").splitlines()) - 1  # the file really has '.' holes
    for last in (0, 20, 5):
        d = macro.fred_data(_fred_args(last=last))
        w = s.tail(last) if last else s
        v = w["v"]
        assert d["n"] == len(w) and d["total_obs"] == len(s)
        assert d["latest"] == {"date": w["d"].iloc[-1], "value": v.iloc[-1]}
        assert d["prev"]["value"] == v.iloc[-2]
        assert d["min"] == {"date": w["d"].iloc[v.values.argmin()], "value": v.min()}
        assert d["max"] == {"date": w["d"].iloc[v.values.argmax()], "value": v.max()}
        assert d["mean"] == pytest.approx(v.mean(), abs=1e-12)
        assert d["change_over_window"] == pytest.approx(v.iloc[-1] - v.iloc[0], abs=1e-12)
        assert d["change_pct_over_window"] == pytest.approx((v.iloc[-1] / v.iloc[0] - 1) * 100, abs=1e-9)
        assert [o["value"] for o in d["observations"]] == list(v)
    assert d["source"] == "FRED" and d["as_of"] == d["latest"]["date"] and d["retrieved_utc"]


def test_fred_since_means_everything_since_and_negative_base(net):
    net({"DGS10": fx("fred_DGS10_long.csv")})
    d = macro.fred_data(_fred_args(since="2026-11-01"))
    assert d["n"] == d["total_obs"] > 20 and d["observations"][0]["date"] >= "2026-11-01"
    assert macro.fred_data(_fred_args())["n"] == 20
    neg = "observation_date,X\n2026-01-01,-2.0\n2026-02-01,-1.0\n"
    net({"X": neg})
    p = macro.fred_data(_fred_args(series="X"))
    assert p["change_over_window"] == 1.0 and p["change_pct_over_window"] == 50.0   # improvement from -2 to -1 is +50%
    with pytest.raises(MTError):
        macro.fred_data(_fred_args(since="01/01/2026"))


def test_fred_series_drops_missing(monkeypatch):
    monkeypatch.setattr(macro, "get", lambda *a, **k: "observation_date,X\n2026-01-01,.\n2026-01-02,\n2026-01-05,1.5\n")
    assert macro.fred_series("X") == [("2026-01-05", 1.5)]      # '.' and blanks never become values
    monkeypatch.setattr(macro, "get", lambda *a, **k: "<html>Not found</html>")
    with pytest.raises(MTError):
        macro.fred_series("NOPE")


# ---------------- calendar ----------------
def test_ics_timezones_across_dst_change():
    # DST ended Sun 2026-11-01 02:00 EDT (06:00Z)
    f = lambda k, v: macro._ics_dt(k, v)[0]
    a = f("DTSTART", "20261031T123000Z")
    b = f("DTSTART", "20261102T133000Z")
    assert (a.strftime("%H:%M %Z"), a.isoformat()[-6:]) == ("08:30 EDT", "-04:00")
    assert (b.strftime("%H:%M %Z"), b.isoformat()[-6:]) == ("08:30 EST", "-05:00")
    assert f("DTSTART", "20261101T053000Z").strftime("%H:%M %Z") == "01:30 EDT"
    assert f("DTSTART", "20261101T063000Z").strftime("%H:%M %Z") == "01:30 EST"
    assert f("DTSTART;TZID=America/Los_Angeles", "20261102T053000").strftime("%H:%M %Z") == "08:30 EST"
    assert f("DTSTART;TZID=US-Eastern", "20261030T083000").strftime("%H:%M %Z") == "08:30 EDT"
    dt, d = macro._ics_dt("DTSTART", "20261101T013000Z")                         # UTC date rolls back a day in ET
    assert d == date(2026, 10, 31) and dt.strftime("%H:%M %Z") == "21:30 EDT"
    assert macro._ics_dt("DTSTART;VALUE=DATE", "20261104") == (None, date(2026, 11, 4))


def test_ics_fixture_wall_times_stay_put_over_dst():
    ev = macro.parse_ics(fx("bls.ics"))
    assert len(ev) > 20
    before = [e for e in ev if "2026-10-25" <= e["date"] < "2026-11-01" and e["time_et"]]
    after = [e for e in ev if e["date"] >= "2026-11-02" and e["time_et"]]
    assert before and all(e["tz"] == "EDT" and e["datetime_et"].endswith("-04:00") for e in before)
    assert after and all(e["tz"] == "EST" and e["datetime_et"].endswith("-05:00") for e in after)
    assert {e["time_et"] for e in ev} <= {"08:30", "10:00"}
    es = {e["date"]: e for e in ev if e["title"] == "Employment Situation"}
    assert es["2026-12-04"]["time_et"] == "08:30" and es["2026-12-04"]["weekday"] == "Fri"
    cpi = [e for e in ev if e["title"] == "Consumer Price Index"]
    assert {e["date"] for e in cpi} >= {"2026-11-10", "2026-12-10"} and all(e["time_et"] == "08:30" for e in cpi)


def test_importance_is_exact_not_substring():
    assert macro.importance("Employment Situation") == "high"
    assert macro.importance("Employment Situation of Veterans") == "low"       # was a false 'high' before
    assert macro.importance("Consumer Price Index") == "high"
    assert macro.importance("State Job Openings and Labor Turnover") == "low"
    assert macro.importance("Job Openings and Labor Turnover Survey") == "medium"
    assert macro.importance("FOMC Meeting") == macro.importance("FOMC Minutes") == "high"
    assert macro.importance("Productivity by State") == "low"


def test_fed_calendar_matches_published_2026_fomc():
    ev = macro.parse_fed_calendar(fx("fed_calendar.json").lstrip("﻿"))
    meet = sorted(e["date"] for e in ev if e["title"] == "FOMC Meeting")
    assert meet == macro.KNOWN_FOMC_2026
    assert all(date.fromisoformat(d).weekday() == 2 for d in meet)                      # decisions are Wednesdays
    assert all(e["time_et"] == "14:00" for e in ev if e["title"] == "FOMC Meeting")
    assert all(e["time_et"] == "14:30" for e in ev if e["title"] == "FOMC Press Conference")
    mins = sorted(e["date"] for e in ev if e["title"] == "FOMC Minutes" and e["date"].startswith("2026"))
    assert mins == sorted((date.fromisoformat(d) + timedelta(21)).isoformat() for d in meet)   # minutes = decision + 3 weeks
    dec = next(e for e in ev if e["title"] == "FOMC Meeting" and e["date"] == "2026-12-09")
    assert dec["tz"] == "EST" and dec["datetime_et"] == "2026-12-09T14:00:00-05:00"
    jan = next(e for e in ev if e["title"] == "FOMC Meeting" and e["date"] == "2026-01-28")
    assert jan["tz"] == "EST"
    jul = next(e for e in ev if e["title"] == "FOMC Meeting" and e["date"] == "2026-07-29")
    assert jul["tz"] == "EDT" and jul["datetime_et"].endswith("-04:00")


def test_cal_data_high_importance(net):
    net(now=datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc))
    d = macro.cal_data(Namespace(days=30, importance="high"))
    got = [(e["date"], e["time_et"], e["title"]) for e in d["events"]]
    assert got == [("2026-12-04", "08:30", "Employment Situation"), ("2026-12-09", "14:00", "FOMC Meeting"),
                   ("2026-12-09", "14:30", "FOMC Press Conference"), ("2026-12-10", "08:30", "Consumer Price Index"),
                   ("2026-12-30", "14:00", "FOMC Minutes")]
    assert d["tz"] == "America/New_York" and "verify at https://www.bls.gov/schedule/" in d["note"]
    assert set(d["sources"]) == {"BLS", "Fed"} and d["retrieved_utc"]
    assert all(e["source"] in ("BLS", "Fed") for e in d["events"])
    assert not any("FOMC" in w for w in d["warnings"])


def test_cal_validation_warnings(net):
    cal = json.loads(fx("fed_calendar.json").lstrip("﻿"))
    for e in cal["events"]:
        if e["type"] == "FOMC" and e["title"] == "FOMC Meeting" and e["month"] == "2026-12":
            e["days"] = "10"
    net({macro.FED_CAL: json.dumps(cal)}, now=datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc))
    d = macro.cal_data(Namespace(days=70, importance="all"))
    assert any("differ from the published schedule" in w and "2026-12-10" in w and "2026-12-09" in w for w in d["warnings"])
    assert any("published only through 2026-12-30" in w for w in d["warnings"])   # fixture ICS ends there


def test_cal_flags_off_day_jobs_report(net):
    net(now=datetime(2026, 2, 5, 20, 0, tzinfo=timezone.utc))
    d = macro.cal_data(Namespace(days=10, importance="high"))
    es = [e for e in d["events"] if e["title"] == "Employment Situation"]
    assert es and es[0]["date"] == "2026-02-11" and es[0]["weekday"] == "Wed"
    assert any("not a Thu/Fri" in w for w in d["warnings"])


def test_render_cal_footer(net, capsys):
    net(now=datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc))
    macro.render_cal(macro.cal_data(Namespace(days=7, importance="all")))
    out = capsys.readouterr().out
    assert "EST" in out and "Source: BLS" in out and "bls.gov/schedule" in out


# ---------------- news ----------------
def _rss(*items):
    body = "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>{p}</pubDate><description>d</description></item>" for t, l, p in items)
    return f"<?xml version='1.0'?><rss><channel>{body}</channel></rss>"


def _nargs(**k):
    return Namespace(**{"ticker": "QQQ", "n": 50, "fed": False, "monetary": False, "grep": None, "all": False, **k})


def test_news_fixture_sorted_newest_first_and_et(net):
    net(now=datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc))
    d = macro.news_data(_nargs())
    assert d["count"] > 5 and d["tz"] == "America/New_York"
    t = [i["time_utc"] for i in d["items"]]
    assert t == sorted(t, reverse=True)
    assert all(i["when_et"].endswith(("EST", "EDT")) for i in d["items"])
    assert len({i["link"].split("?")[0] for i in d["items"]}) == d["count"]


def test_news_sort_is_by_instant_not_iso_string(net):
    # 06:30Z is 01:30 EST; 05:45Z is 01:45 EDT. As strings "01:45-04:00" > "01:30-05:00", but the 06:30Z item is newer.
    xml = _rss(("older", "http://a/1", "Sun, 1 Nov 2026 05:45:00 +0000"), ("newer", "http://a/2", "Sun, 1 Nov 2026 06:30:00 +0000"))
    net({"headline": xml}, now=datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc))
    d = macro.news_data(_nargs())
    assert [i["title"] for i in d["items"]] == ["newer", "older"]
    assert d["items"][0]["when_et"] == "11-01 01:30 EST" and d["items"][1]["when_et"] == "11-01 01:45 EDT"


def test_news_dedupe_and_age_cutoff(net):
    xml = _rss(("Same story", "http://a/x?tsrc=rss", "Wed, 2 Dec 2026 18:00:00 +0000"),
               ("Same story", "http://a/x?other=1", "Wed, 2 Dec 2026 17:00:00 +0000"),      # same link, different query
               ("Same   story!", "http://b/y", "Wed, 2 Dec 2026 16:00:00 +0000"),          # same title, other link
               ("Fresh", "http://a/z", "Wed, 2 Dec 2026 15:00:00 +0000"),
               ("Ancient", "http://a/old", "Mon, 2 Nov 2026 15:00:00 +0000"),
               ("Undated", "http://a/nd", ""))
    net({"headline": xml}, now=datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc))
    d = macro.news_data(_nargs())
    assert [i["title"] for i in d["items"]] == ["Same story", "Fresh"]
    assert d["dropped"] == {"older_than_7d": 1, "duplicates": 2, "no_date": 1}
    a = macro.news_data(_nargs(all=True))
    assert [i["title"] for i in a["items"]][-2:] == ["Ancient", "Undated"] and a["dropped"]["older_than_7d"] == 0


def test_news_fed_and_grep(net, capsys):
    net(now=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc))
    d = macro.news_data(_nargs(fed=True, ticker=None))
    assert d["source"] == "federalreserve.gov RSS" and d["items"] and d["items"][0]["time"].endswith("-05:00")
    g = macro.news_data(_nargs(fed=True, ticker=None, grep="fednow", all=True))
    assert g["count"] >= 1 and all("fednow" in (i["title"]).lower() for i in g["items"])
    macro.render_news(d)
    assert "Source: federalreserve.gov RSS" in capsys.readouterr().out


# ---------------- misc ----------------
def test_spark_shape():
    assert macro.spark([1, 2, 3, 4, 5, 6, 7, 8]) == "▁▂▃▄▅▆▇█" and macro.spark([]) == "" and macro.spark([2, 2]) == "▄▄"
    assert len(macro.spark(list(range(500)), 80)) == 80


# ---------------- live: immutable history only ----------------
@pytest.mark.live
def test_live_fred_dgs10_covid_low_close():
    p = dict(macro.fred_series("DGS10", "2020-03-05", ttl=0, until="2020-03-12"))
    assert p["2020-03-09"] == 0.54 and p["2020-03-06"] == 0.74 and p["2020-03-10"] == 0.76


@pytest.mark.live
def test_live_fred_cpi_nsa_never_revised():
    p = dict(macro.fred_series("CPIAUCNS", "2019-12-01", ttl=0, until="2020-03-01"))  # BLS CPI-U, not seasonally adjusted
    assert p == {"2019-12-01": 256.974, "2020-01-01": 257.971, "2020-02-01": 258.678, "2020-03-01": 258.115}


@pytest.mark.live
def test_live_fred_effective_ffr_after_emergency_cut():
    p = dict(macro.fred_series("DFF", "2020-03-12", ttl=0, until="2020-03-18"))
    assert p["2020-03-13"] == 1.10 and p["2020-03-15"] == 1.10 and p["2020-03-16"] == 0.25  # cut was Sun 03-15; DFF has weekend rows


@pytest.mark.live
def test_live_treasury_vs_fred_agree_on_past_date():
    cur = macro.treasury_curve([2020])
    assert cur["2020-03-09"]["10y"] == 0.54 and cur["2020-03-09"]["2y"] == 0.38
    fred = {t: macro.fred_series(macro.FRED_ID[t], "2020-03-09", ttl=0, until="2020-03-09") for t in macro.TENORS}
    cc = macro.crosscheck({t: macro.tsy_pts(cur, t) for t in macro.TENORS}, fred)
    assert cc["checked"] == len(macro.TENORS) and cc["mismatches"] == [] and cc["max_abs_diff_bp"] <= 1.0


@pytest.mark.live
@pytest.mark.parametrize("year", [2024, 2025])
def test_live_holiday_calendar_matches_treasury_gaps(year):
    have = set(macro.treasury_curve([year]))
    day, missing = date(year, 1, 1), set()
    while day.isoformat() <= max(have):
        if day.weekday() < 5 and day.isoformat() not in have:
            missing.add(day)
        day += timedelta(1)
    fed = {h for h in macro.holidays(year, "federal") if h.weekday() < 5}
    assert fed <= missing                                           # every federal holiday has no print
    assert missing - fed <= {macro._easter(year) - timedelta(2)}    # only Good Friday may be extra (bond market closes some years)


@pytest.mark.live
def test_live_calendar_sources_sane():
    ev = macro.parse_fed_calendar(get_live(macro.FED_CAL))
    assert sorted(e["date"] for e in ev if e["title"] == "FOMC Meeting" and e["date"].startswith("2026")) == macro.KNOWN_FOMC_2026
    bls = macro.parse_ics(macro.get(macro.BLS_ICS, ttl=0, headers=macro.BLS_UA))
    es = [e for e in bls if e["title"] == "Employment Situation" and e["date"].startswith("2026")]
    assert len(es) >= 10 and sum(date.fromisoformat(e["date"]).weekday() in (3, 4) for e in es) >= len(es) - 1
    assert all(e["time_et"] == "08:30" for e in es)


def get_live(url):
    return macro.get(url, ttl=0)


@pytest.mark.live
def test_live_macro_dashboard_shape():
    d = macro.macro_data()
    assert d["retrieved_utc"] and d["crosscheck"] is not None and d["crosscheck"]["checked"] > 0
    assert all(y["as_of"] and y["source"] for y in d["yields"])
    assert all("stale" in x for x in d["yields"] + d["rates_other"] + d["markets"])
