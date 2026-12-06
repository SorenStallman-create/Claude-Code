"""Decision journal: append-only JSONL at <data_dir>/journal.jsonl. Edits are new entries whose `link` is the old id."""
import datetime as dt
import json
import re
import uuid

from mt import predict as P
from mt import paths
from mt.core import MTError

KINDS = ("note", "decision", "trade", "review")
AUTHORS = ("soren", "claude")
MAX_TEXT, MAX_TAGS = 8000, 20
_SYM = re.compile(r"^[A-Z0-9.^=\-]{1,15}$")


def path():
    return P.data_dir() / "journal.jsonl"


def _clean(kind, text, sym, model, tags, link, author):
    if kind not in KINDS:
        raise MTError("kind must be note, decision, trade or review")
    if not isinstance(text, str) or not text.strip():
        raise MTError("text required")
    text = text.strip()
    if len(text) > MAX_TEXT:
        raise MTError(f"text too long (max {MAX_TEXT} chars)")
    if author not in AUTHORS:
        raise MTError("author must be soren or claude")
    sym = str(sym).strip().upper() if sym else None
    if sym and not _SYM.match(sym):
        raise MTError(f"bad symbol: {sym}")
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
    if len(tags) > MAX_TAGS or any(len(t) > 40 for t in tags):
        raise MTError("too many or too long tags (max 20 tags, 40 chars each)")
    model = str(model).strip()[:80] if model else None
    link = str(link).strip()[:500] if link else None
    return {"kind": kind, "text": text, "sym": sym, "model": model, "tags": tags or None, "link": link, "author": author}


def add(kind, text, sym=None, model=None, tags=None, link=None, author="soren"):
    e = _clean(kind, text, sym, model, tags, link, author)
    e = {"id": uuid.uuid4().hex[:12], "ts_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **e}
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    paths.append_text(p, json.dumps(e, ensure_ascii=False) + "\n")
    return e


def _all():
    p = path()
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue                       # a torn or hand-edited line never takes the journal down
    return out


def list(limit=100, kind=None, sym=None):  # noqa: A001
    """Newest first."""
    rows = [e for e in _all() if (not kind or e.get("kind") == kind) and (not sym or e.get("sym") == str(sym).upper())]
    return rows[::-1][:max(1, int(limit))]


def get(id):  # noqa: A002
    for e in _all():
        if e.get("id") == id:
            return e
    raise MTError(f"no journal entry {id}")
