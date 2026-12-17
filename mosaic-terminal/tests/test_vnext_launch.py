"""The optional Observatory entry must not swap the classic default."""
import os
import re
import subprocess
import sys
from http.client import HTTPConnection
from urllib.parse import urlsplit

import pytest

from mt.app import server


@pytest.fixture
def local_env(tmp_path):
    env = dict(os.environ)
    env.update({name: str(tmp_path / name.lower()) for name in ("MT_DATA", "MT_CACHE", "MT_CONFIG")})
    env.update(MT_NO_AUTOLOG="1", MT_NO_PREWARM="1")
    return env


def launch(env, *args):
    return subprocess.Popen([sys.executable, "-m", "mt", "app", *args], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


@pytest.mark.parametrize("args, path, expected", [((), "/", "MOSAIC"), (("--vnext",), "/vnext/", "Observatory")])
def test_launch_prints_and_serves_the_selected_entry(local_env, args, path, expected):
    proc = launch(local_env, "--no-open", "--port", "0", *args)
    try:
        line = proc.stdout.readline()
        url = urlsplit(re.search(r"http://127\.0\.0\.1:[0-9]+\S*", line).group())
        assert url.path == path and url.hostname == "127.0.0.1"
        with_http = HTTPConnection(url.hostname, url.port, timeout=5)
        try:
            with_http.request("GET", url.path)
            result = with_http.getresponse()
            assert result.status == 200
            assert expected in result.read().decode("utf8")
        finally:
            with_http.close()
        switched = subprocess.run([sys.executable, "-m", "mt", "app", "--no-open", "--vnext",
                                   "--port", str(url.port)], env=local_env,
                                  capture_output=True, text=True, timeout=8)
        assert switched.returncode == 0
        assert f"http://127.0.0.1:{url.port}/vnext/" in switched.stdout
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_dry_run_names_the_preview_without_launch(local_env):
    result = subprocess.run([sys.executable, "-m", "mt", "app", "--vnext", "--dry-run"],
                            capture_output=True, text=True, env=local_env, timeout=10)
    assert result.returncode == 0, result.stderr
    assert "Observatory preview (/vnext/); classic remains the default" in result.stdout


def test_fresh_observatory_starts_no_classic_background_jobs(monkeypatch, capsys):
    class Server:
        server_address = ("127.0.0.1", 8765)
        def serve_forever(self): pass
        def server_close(self): pass

    started = []

    class Thread:
        def __init__(self, target, daemon, name=None):
            started.append(name)
        def start(self): pass
        def is_alive(self): return False

    monkeypatch.setattr(server, "make_server", lambda port: Server())
    monkeypatch.setattr(server.threading, "Thread", Thread)
    monkeypatch.delenv("MT_NO_AUTOLOG", raising=False)
    monkeypatch.delenv("MT_NO_PREWARM", raising=False)
    server.serve(open_window=False, vnext=True)
    assert started == [None]
    assert "http://127.0.0.1:8765/vnext/" in capsys.readouterr().out


def test_vnext_refuses_a_running_classic_only_server(monkeypatch):
    def port_taken(port):
        raise OSError("in use")

    monkeypatch.setattr(server, "make_server", port_taken)
    monkeypatch.setattr(server, "_running_health", lambda port: {"build": "unknown", "version": "1"})
    monkeypatch.setattr(server, "_running_observatory", lambda port: False)
    with pytest.raises(server.MTError, match="has no Observatory preview"):
        server.serve(open_window=False, vnext=True)


def test_vnext_never_falls_back_to_classic_when_assets_are_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATIC", tmp_path)
    with pytest.raises(server.MTError, match="Observatory is not installed"):
        server.serve(open_window=False, vnext=True)
