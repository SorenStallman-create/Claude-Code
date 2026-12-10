"""Scout / drops / project reader: pure logic on synthetic data, plus path-traversal security tests."""
import os

import numpy as np
import pytest

from mt.app import mcp, project, scout
from mt.core import MTError


def _d(n=400, last=100.0, hi=120.0):
    c = np.full(n, 100.0)
    c[-60] = hi
    c[-1] = last
    return {"close": c, "adj": c, "dates": np.datetime64("2025-01-01") + np.arange(n), "volume": np.full(n, 1e7)}


def _row(sym, dd, score, fac):
    return {"symbol": sym, "name": sym + " Inc", "price": 100.0, "dd_pct": dd, "score": score, "factors": fac, "vol_ann_pct": 25.0, "flags": []}


def test_sizing_one_percent_rule():
    s = scout._sizing(25.0, 50_000)
    assert s["stop_pct"] == pytest.approx(max(5.0, 25 * (21 / 252) ** 0.5), abs=0.1)
    assert s["usd"] == pytest.approx(500 / (s["stop_pct"] / 100), rel=0.01)
    assert scout._sizing(10.0, None)["usd"] is None and scout._sizing(10.0, None)["stop_pct"] == 5.0


def test_compute_rows_tags_and_drops_rule(monkeypatch):
    monkeypatch.setattr(scout.P, "forecast", lambda d, h: (_ for _ in ()).throw(MTError("no")))
    below = _d(last=80.0)                                   # below its own 200d mean (about 99.9)
    world = {"series": {"AAA": _d(), "BBB": below, "CCC": _d(last=95.0)}}
    rows = [_row("AAA", -2.0, 1.0, {"quality": 1.0, "growth": 0.5, "value": -0.4}),
            _row("BBB", -33.0, 0.5, {"quality": -1.0, "growth": -1.0, "value": -0.5}),      # deep drop, below 200d, weak fundamentals: excluded
            _row("CCC", -20.0, 0.2, {"quality": 0.2, "growth": 0.1, "value": 0.0})]         # above 200d: kept
    scr = {"_all_rows": rows, "as_of": "2026-12-09", "universe": "all", "universe_n": 3, "skill": {"tag": "no-edge"}, "warnings": []}
    out = scout.compute(world, scr, account=10_000)
    assert [r["symbol"] for r in out["scout"]] == ["AAA", "BBB", "CCC"]
    assert all(r["evidence"] == "Ranked screen, unproven; sizing/risk checks only" for r in out["scout"])
    assert out["screen_oos_tag"] == "NO-EDGE" and out["scout"][0]["sizing"]["usd"] > 0 and "after 1y" in out["scout"][0]["after_tax"]
    assert out["scout"][1]["trend"] == "below 200d"
    assert [r["symbol"] for r in out["drops"]] == ["CCC"] and out["drops"][0]["tag"] == "dip list, unproven" and out["drops"][0]["drop_pct"] == -20.0


def test_tools_registered():
    names = {t["name"] for t in mcp.tool_defs()}
    assert {"mosaic_scout", "mosaic_drops", "mosaic_project_map", "mosaic_findings", "mosaic_plan"} <= names


# ---------------------------------------------------------------- project reader security
@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    (h / "graph").mkdir(parents=True)
    (h / "make-money-2026-12-10").mkdir()
    (h / "sub").mkdir()
    (h / "graph" / "MAP.md").write_text("map")
    (h / "make-money-2026-12-10" / "GUIDE.md").write_text("plan")
    (h / "INSIDER_FINDINGS.md").write_text("insider findings")
    (h / "sub" / "SCREEN_FINDINGS.md").write_text("screen findings")
    (tmp_path / "secret.txt").write_text("TOP SECRET")
    (tmp_path / "OUTSIDE_FINDINGS.md").write_text("outside")
    monkeypatch.setenv("MOSAIC_HOME", str(h))
    return h


def test_reads_and_listing(home):
    assert project.project_map()["text"] == "map" and project.plan()["text"] == "plan"
    assert project.findings("")["files"] == ["INSIDER_FINDINGS.md", "sub/SCREEN_FINDINGS.md"]
    assert project.findings("insider")["text"] == "insider findings"
    assert project.findings("zzz")["text"] is None


@pytest.mark.parametrize("topic", ["../secret.txt", "..", "../OUTSIDE", "/etc/passwd", "a/b", "a\\b", "x\x00y", "%2e%2e", "A" * 200])
def test_traversal_topics_rejected(home, topic):
    with pytest.raises(MTError):
        project.findings(topic)


def test_safe_file_blocks_escape_and_symlinks(home, tmp_path):
    assert project.safe_file("../secret.txt") is None
    assert project.safe_file("graph/../../secret.txt") is None
    assert project.safe_file(str(tmp_path / "secret.txt")) is None          # absolute path does not override the root
    try:
        os.symlink(tmp_path / "secret.txt", home / "graph" / "LINK_FINDINGS.md")
        os.symlink(tmp_path / "OUTSIDE_FINDINGS.md", home / "EVIL_FINDINGS.md")
    except OSError:
        pytest.skip("symlinks unavailable")
    assert project.safe_file("graph/LINK_FINDINGS.md") is None
    assert "EVIL_FINDINGS.md" not in project.list_findings() and "graph/LINK_FINDINGS.md" not in project.list_findings()
    assert project.findings("evil")["text"] is None
    os.remove(home / "graph" / "MAP.md")
    os.symlink(tmp_path / "secret.txt", home / "graph" / "MAP.md")
    assert project.project_map()["found"] is False


def test_size_cap_and_missing(home):
    (home / "BIG_FINDINGS.md").write_text("x" * 200_000)
    d = project.findings("big")
    assert d["truncated"] and len(d["text"]) == project.MAX_BYTES
    (home / "graph" / "MAP.md").unlink()
    assert project.project_map()["found"] is False


def test_mcp_path_args_ignored(home):
    r = mcp.run_tool("mosaic_findings", {"topic": "../secret.txt"}, log=False)
    assert r["isError"] and "TOP SECRET" not in r["content"][0]["text"]
    r = mcp.run_tool("mosaic_project_map", {"path": "../secret.txt"}, log=False)
    assert "TOP SECRET" not in r["content"][0]["text"] and "map" in r["content"][0]["text"]
