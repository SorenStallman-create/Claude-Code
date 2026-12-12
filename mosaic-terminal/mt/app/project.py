"""Read-only window onto the Mosaic project folder ($MOSAIC_HOME) for Claude Code. Fixed file names / a *FINDINGS.md name filter only:
no caller-supplied paths, every file is resolved (symlinks too) and must sit inside MOSAIC_HOME, text only, size-capped."""
import os
import re
from pathlib import Path

from mt import paths
from mt.core import MTError

MAX_BYTES = 40_000
MAX_FILES = 100
MAX_DEPTH = 4
TOPIC_OK = re.compile(r"^[A-Za-z0-9._ -]{0,60}$")
MAP_REL, PLAN_REL = "graph/MAP.md", "make-money-2026-12-10/GUIDE.md"


def home():
    return Path(paths.mosaic_home())


def safe_file(rel, root=None):
    """-> resolved Path of root/rel iff it is a regular file whose real path is inside root's real path; else None."""
    root = Path(root or home())
    try:
        rr = root.resolve(strict=True)
        p = (rr / rel).resolve(strict=True)
        p.relative_to(rr)
    except (OSError, ValueError, RuntimeError):
        return None
    return p if p.is_file() else None


def read_capped(p):
    with open(p, "rb") as fh:
        raw = fh.read(MAX_BYTES + 1)
    text = raw[:MAX_BYTES].decode("utf-8-sig", "replace")
    return text, len(raw) > MAX_BYTES


def _doc(rel, what, root=None):
    p = safe_file(rel, root)
    if p is None:
        return {"found": False, "path": rel, "text": None, "note": f"{what} not found under MOSAIC_HOME ({rel})", "source": "MOSAIC_HOME", "as_of": None}
    text, cut = read_capped(p)
    return {"found": True, "path": rel, "text": text, "truncated": cut, "bytes": p.stat().st_size, "source": "MOSAIC_HOME/" + rel,
            "as_of": None}


def project_map(root=None):
    return _doc(MAP_REL, "project map", root)


def plan(root=None):
    return _doc(PLAN_REL, "plan guide", root)


def list_findings(root=None):
    root = Path(root or home())
    try:
        rr = root.resolve(strict=True)
    except OSError:
        return []
    out = []
    for dp, dn, fn in os.walk(rr, followlinks=False):
        depth = len(Path(dp).relative_to(rr).parts)
        dn[:] = [d for d in dn if depth < MAX_DEPTH and not d.startswith(".")]
        for f in fn:
            if f.upper().endswith("FINDINGS.MD"):
                rel = (Path(dp) / f).relative_to(rr).as_posix()
                if safe_file(rel, rr):
                    out.append(rel)
    return sorted(out)[:MAX_FILES]


def findings(topic="", root=None):
    topic = str(topic or "").strip()
    if not TOPIC_OK.match(topic) or ".." in topic:
        raise MTError("topic must be a short name filter (letters, digits, space . _ -), not a path")
    files = list_findings(root)
    hits = [f for f in files if topic.lower() in f.lower()] if topic else []
    if topic and len(hits) == 1:
        return {**_doc(hits[0], "findings file", root), "files": files}
    return {"files": hits if topic else files, "n": len(hits if topic else files), "text": None,
            "note": "pass a topic that matches exactly one file to read it" if files else "no *FINDINGS.md files under MOSAIC_HOME",
            "source": "MOSAIC_HOME", "as_of": None}
