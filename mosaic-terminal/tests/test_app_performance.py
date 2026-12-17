"""Loopback performance invariants. No network providers or timing thresholds."""
import gzip
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit

import pytest

from mt.app import amon_sul, server


def get(origin, url, **headers):
    with_connection = HTTPConnection("127.0.0.1", urlsplit(origin).port, timeout=5)
    try:
        with_connection.request("GET", url, headers=headers)
        response = with_connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        with_connection.close()


def test_read_only_host_serves_static_shell_without_model_imports():
    # Use a clean interpreter. Other tests import the engine during collection.
    script = """
import sys
from urllib.request import urlopen
before = set(sys.modules)
from mt.app.amon_sul import local_server
with local_server(0) as base:
    with urlopen(base + '/vnext/', timeout=5) as r:
        assert b'vnext-content' in r.read()
    with urlopen(base + '/api/globe/links', timeout=5) as r:
        assert b'"ok": true' in r.read()
loaded = set(sys.modules) - before
assert not loaded.intersection({'mt.predict', 'mt.drops', 'mt.app.tracker', 'mt.app.lab', 'numpy'})
"""
    subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                   timeout=20, check=True)


def test_encoded_graph_is_reused_and_invalidated_by_file_version(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))
    monkeypatch.setattr(server, "_cache", {})
    monkeypatch.setattr(server, "_links_wire", None)
    folder = tmp_path / "data"
    folder.mkdir()
    graph = folder / "globe_links.json"
    graph.write_text(json.dumps({"note": "a" * 2048}))
    calls = []
    encode = server._wire_json

    def counted(obj):
        calls.append(obj["data"])
        return encode(obj)

    monkeypatch.setattr(server, "_wire_json", counted)
    route = "/api/globe/links"
    with amon_sul.local_server(0) as origin:
        code, headers, raw = get(origin, route)
        assert code == 200 and headers["Cache-Control"] == "private, no-cache"
        assert "Content-Encoding" not in headers and json.loads(raw)["data"]["note"].startswith("a")
        code, gzheaders, compressed = get(origin, route, **{"Accept-Encoding": "gzip"})
        assert code == 200 and gzip.decompress(compressed) == raw
        assert gzheaders["ETag"] == headers["ETag"] and gzheaders["Vary"] == "Accept-Encoding"
        same = {"If-None-Match": headers["ETag"]}
        status, h, body = get(origin, route, **same)
        assert status == 304 and not body and h["ETag"] == headers["ETag"]
        assert "Content-Security-Policy" in h and len(calls) == 1
        version = graph.stat().st_mtime + 5
        graph.write_text(json.dumps({"note": "b" * 2048}))
        os.utime(graph, (version, version))
        status, updated, body = get(origin, route, **same)
        assert status == 200 and updated["ETag"] != headers["ETag"]
        assert json.loads(body)["data"]["note"].startswith("b") and len(calls) == 2
        graph.unlink()
        assert not json.loads(get(origin, route)[2])["data"]["supply"]


def test_json_fast_path_preserves_nonfinite_and_array_conversion():
    import numpy as np
    payload = {"matrix": np.array([1.5, np.nan]), "int": np.int64(5),
               "inf": float("inf"), "bool": np.bool_(True)}
    assert json.loads(server._encode_json(payload)) == {
        "matrix": [1.5, None], "int": 5, "inf": None, "bool": True}


def test_snapshot_never_warms_prices_or_contacts_provider(monkeypatch):
    original = {"sym": "QQQ", "source": "test", "as_of": "2025-08-12", "close": [1, 2]}
    monkeypatch.setattr(server, "cached", lambda *_: pytest.fail("unexpected provider lookup"))
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    monkeypatch.setattr(server, "_disk_load", lambda key: (stamp, original))
    with amon_sul.local_server(0) as origin:
        code, h, body = get(origin, "/api/bars?sym=QQQ&range=3mo&saved=1")
        env = json.loads(body)
        assert code == 200 and env["ok"] and env["stale"] and env["data"]["stale"]
        assert "stale" not in original and "warnings" not in original
        assert env["warnings"] and h["Cache-Control"] == "no-store" and "ETag" not in h
        assert not json.loads(get(origin, "/api/bars?sym=XYZ&range=3mo&saved=1")[2])["ok"]
        assert not json.loads(get(origin, "/api/bars?sym=QQQ&range=1y&saved=1")[2])["ok"]


@pytest.mark.parametrize("age,flags", [
    (86461, {}), (-120, {}), (0, {"sym": "XYZ"}), (0, {"stale": True}),
    (0, {"fixture": True}), (0, {"mock": True}), (0, {"archive": True}),
    (0, {"offline": True}), (0, {"warnings": 42}),
])
def test_saved_home_snapshot_is_bounded(age, flags, monkeypatch):
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(time.time() - age))
    monkeypatch.setattr(server, "_disk_load", lambda key: (stamp, {"sym": "QQQ", **flags}))
    with pytest.raises(server.MTError):
        server.ep_bars({"sym": "QQQ", "range": "3mo", "saved": "1"})


@pytest.mark.parametrize("text", ["[]", "null", "{}", "{", '{"saved":"not a time","val":{}}'])
def test_malformed_saved_snapshot_is_unavailable(tmp_path, monkeypatch, text):
    file = tmp_path / "cache.json"
    file.write_text(text)
    monkeypatch.setattr(server, "_disk_file", lambda _: file)
    with pytest.raises(server.MTError, match="No recent"):
        server.ep_bars({"sym": "QQQ", "range": "3mo", "saved": "1"})
