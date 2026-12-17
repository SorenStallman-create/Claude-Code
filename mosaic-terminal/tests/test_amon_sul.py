from http.client import HTTPConnection
import json
import socket
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from mt.app import amon_sul as amon


def request(url, method, path, headers=None):
    u = urlsplit(url)
    conn = HTTPConnection(u.hostname, u.port, timeout=5)
    try:
        conn.request(method, path, headers=headers or {})
        res = conn.getresponse()
        return res.status, dict(res.getheaders()), res.read()
    finally:
        conn.close()


def test_standalone_starts_read_only_loopback_and_loads_the_real_entry(monkeypatch):
    def no_dns(*_args):
        pytest.fail("Loopback startup unexpectedly tries reverse DNS.")

    monkeypatch.setattr(socket, "getfqdn", no_dns)
    with amon.local_server(0) as origin:
        assert urlsplit(origin).hostname == "127.0.0.1"
        code, headers, _ = request(origin, "GET", "/")
        assert (code, headers["Location"]) == (308, "/vnext/")
        code, headers, body = request(origin, "GET", "/vnext/")
        assert code == 200
        assert "Amon Sûl".encode() in body and b'id="vnext-content"' in body
        assert "script-src 'self'" in headers["Content-Security-Policy"]
        assert b'<script src="boot.js"></script>' in body
        assert request(origin, "GET", "/vnext/boot.js")[0] == 200
        assert request(origin, "GET", "/globe-data.js")[0] == 200
        assert request(origin, "GET", "/globe-world.js")[0] == 200
        assert request(origin, "GET", "/vnext/atlas.js")[0] == 200
        status, _, raw = request(origin, "GET", "/api/globe/companies")
        atlas = json.loads(raw)
        assert status == 200 and atlas["ok"] is True
        assert len(atlas["data"]["companies"]) >= 1000 and atlas["source"]
        for forbidden in ("/index.html", "/api/positions", "/api/tradecheck", "/api/update",
                          "/api/claude_sees", "/api/forward", "/vnext/ideas.js", "/vnext/track.js", "/vnext/%2e%2e/index.html", "/../../etc/passwd"):
            assert request(origin, "GET", forbidden)[0] == 404, forbidden
        assert request(origin, "POST", "/api/update")[0] == 405
        assert request(origin, "GET", "/vnext/", {"Host": "other.invalid"})[0] == 403
        assert request(origin, "GET", "/vnext/", {"Origin": "https://other.invalid"})[0] == 403


def test_separate_state_never_adopts_classic_paths(monkeypatch, tmp_path):
    for var in ("MT_DATA", "MT_CONFIG", "MT_CACHE", "MOSAIC_HOME", "MT_NO_PREWARM", "MT_NO_AUTOLOG"):
        monkeypatch.setenv(var, "/unchanged-classic")
    log = amon.configure_storage(tmp_path)
    import os
    state = tmp_path / "Library" / "Application Support" / amon.NAME
    assert Path(os.environ["MT_DATA"]) == state / "Data"
    assert Path(os.environ["MT_CONFIG"]) == state / "Settings"
    assert Path(os.environ["MOSAIC_HOME"]) == state / "Workspace"
    assert Path(os.environ["MT_CACHE"]) == tmp_path / "Library" / "Caches" / amon.ID
    assert os.environ["MT_NO_PREWARM"] == os.environ["MT_NO_AUTOLOG"] == "1"
    assert log.parent.name == amon.NAME


def test_port_conflict_is_an_error_not_a_reused_window():
    with amon.local_server(0) as origin:
        with pytest.raises(amon.NativeWindowError, match="dedicated local port"):
            with amon.local_server(urlsplit(origin).port):
                pytest.fail("A foreign listener was reused.")


def test_non_mac_exits_without_browser_or_state(monkeypatch):
    monkeypatch.setattr(amon.sys, "platform", "linux")
    monkeypatch.setattr(amon, "configure_storage", lambda: pytest.fail("unexpected state setup"))
    monkeypatch.setattr(amon, "native_window", lambda *a, **k: pytest.fail("unexpected window"))
    with pytest.raises(amon.NativeWindowError, match="No browser|no browser"):
        amon.main([])
