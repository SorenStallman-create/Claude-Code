"""Feed failures must be visible: core errors carry host/status/reason, SEC uses the configured contact,
cold long feeds are 'loading' not errors, and congress parses with pypdf when pdftotext is absent."""
import datetime as dt

import pytest
import requests

from mt import core, flows, ui


class _Resp:
    def __init__(self, status, body=b""):
        self.status_code, self.content, self.encoding = status, body, "utf-8"


def _patch_get(monkeypatch, resp=None, exc=None, seen=None):
    def fake(url, params=None, headers=None, timeout=None):
        if seen is not None:
            seen.append(headers)
        if exc:
            raise exc
        return resp
    monkeypatch.setattr(core.requests, "get", fake)
    monkeypatch.setattr(core.time, "sleep", lambda s: None)


def test_http_error_carries_host_status_reason(monkeypatch):
    _patch_get(monkeypatch, _Resp(429))
    with pytest.raises(core.MTError) as ei:
        core.get("https://query1.finance.yahoo.com/v8/x", retries=1)
    e = ei.value
    assert (e.host, e.status, e.reason) == ("query1.finance.yahoo.com", 429, "rate limited")
    assert "HTTP 429" in str(e) and "query1.finance.yahoo.com" in str(e) and e.hint


def test_sec_403_hint_names_contact_command(monkeypatch):
    _patch_get(monkeypatch, _Resp(403))
    with pytest.raises(core.MTError) as ei:
        core.get("https://data.sec.gov/submissions/x.json", sec=True)
    assert "mosaic config contact" in ei.value.hint


@pytest.mark.parametrize("exc,reason", [
    (requests.ConnectTimeout("timed out"), "timeout"),
    (requests.ConnectionError("Failed to resolve: getaddrinfo failed"), "DNS failure"),
    (requests.exceptions.SSLError("certificate verify failed"), "TLS error"),
    (requests.ConnectionError("refused"), "connection failed"),
])
def test_network_reasons(monkeypatch, exc, reason):
    _patch_get(monkeypatch, exc=exc)
    with pytest.raises(core.MTError) as ei:
        core.get("https://fred.stlouisfed.org/x", retries=0)
    assert ei.value.reason == reason and ei.value.host == "fred.stlouisfed.org"


def test_sec_user_agent_order(monkeypatch, tmp_path):
    monkeypatch.setenv("MT_CONFIG", str(tmp_path))
    monkeypatch.delenv("MT_CONTACT", raising=False)
    assert core.sec_user_agent() == core.SEC_UA_DEFAULT and not core.has_sec_contact()
    core.set_config("contact", "me@example.org")
    assert core.get_config() == {"contact": "me@example.org"}
    assert core.sec_user_agent().endswith("me@example.org") and core.has_sec_contact()
    monkeypatch.setenv("MT_CONTACT", "env@example.org")
    assert core.sec_user_agent().endswith("env@example.org")
    core.set_config("contact", None)
    assert core.get_config() == {}


def test_config_unreadable_is_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("MT_CONFIG", str(tmp_path))
    (tmp_path / "config.json").write_text("{not json", encoding="utf-8")
    assert core.get_config() == {}


def test_config_dir_windows(monkeypatch):
    monkeypatch.delenv("MT_CONFIG", raising=False)
    monkeypatch.setattr(core.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", r"C:\Users\x\AppData\Roaming")
    d = str(core.config_dir())
    assert d.startswith(r"C:\Users\x\AppData\Roaming") and d.endswith("mosaic-terminal")


def test_contact_never_in_error_text(monkeypatch, tmp_path):
    monkeypatch.setenv("MT_CONTACT", "secret@example.org")
    _patch_get(monkeypatch, _Resp(403))
    with pytest.raises(core.MTError) as ei:
        core.get("https://data.sec.gov/x", sec=True)
    assert "secret@example.org" not in str(ei.value) + (ei.value.hint or "")


NOW = dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc)


def test_cold_feed_timeout_is_loading_not_error():
    p = ui.Payload("screen")
    p.set_err(ui.FeedError("timeout after 300s"), NOW)
    assert p.error is None and p.slow
    store = ui.Store({"screen": p})
    assert ui.feed_counts(store) == (0, 0, 1)
    assert any("still loading" in ln.plain for ln in ui.feeds_lines(store, 100))
    p.set_ok({"x": 1}, NOW)
    assert p.slow is None


def test_other_feed_timeout_is_error_and_listed_with_hint():
    p = ui.Payload("markets")
    p.set_err(ui.FeedError("HTTP 429 rate limited from query1.finance.yahoo.com"), NOW)
    store = ui.Store({"markets": p})
    assert ui.feed_counts(store) == (0, 1, 0)
    txt = "\n".join(ln.plain for ln in ui.feeds_lines(store, 100))
    assert "FEEDS" in txt and "markets" in txt and "429" in txt and "wait a minute" in txt
    assert ui.feeds_lines(ui.Store(), 100) == []


_RAW = """Name: Hon. Test Person
ID Owner Asset Transaction
Type
Date Notification
Date
Amount Cap.
Gains >
$200?
SP Acme Corp Common Stock
(ACME) [ST]
S (partial) 10/09/2026 11/10/2026 $1,001 - $15,000
F      S     : New
S          O : Acct One
US Treasury Note 3.5% DUE 1/31/30
(91282CGJ4) [GS]
P 10/02/2026 11/10/2026 $15,001 -
$50,000
F      S     : New
SP Beta Inc [ST] S 08/04/2026 08/31/2026 $500,001 -
$1,000,000
F      S     : New
Filing ID #20000001"""


def test_pypdf_text_is_reshaped_for_the_parser():
    r = flows._parse_ptr(flows._pypdf_layout(_RAW.replace("F      S", "F\x00\x00 S")))
    assert r["warnings"] == [] and r["rows_parsed"] == 3 and r["filing_id"] == "20000001"
    a, b, c = r["trades"]
    assert (a["owner"], a["ticker"], a["type"], a["amount"], a["filing_status"]) == ("SP", "ACME", "sell (partial)", "$1,001 - $15,000", "new")
    assert (b["owner"], b["ticker"], b["asset_type"], b["amount"]) == ("Self", None, "GS", "$15,001 - $50,000")
    assert (c["owner"], c["asset"], c["amount"]) == ("SP", "Beta Inc", "$500,001 - $1,000,000")


def test_pdf_text_prefers_pypdf_when_no_pdftotext(monkeypatch):
    pypdf = pytest.importorskip("pypdf")
    monkeypatch.setattr(flows.shutil, "which", lambda n: None)
    # a PDF with no text layer yields "" (pypdf works) rather than None
    from io import BytesIO
    w = pypdf.PdfWriter()
    w.add_blank_page(200, 200)
    buf = BytesIO()
    w.write(buf)
    assert flows._pdf_text(buf.getvalue()).strip() == ""
