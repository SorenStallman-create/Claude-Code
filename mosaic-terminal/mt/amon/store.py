"""The one private file. Holdings stay on this computer: nothing here is ever uploaded, logged or committed."""
import datetime as dt
import json
import math
import re
import uuid

from mt import paths
from mt.errors import MTError

SYMBOL = re.compile(r"^(?=.*[A-Z0-9])[A-Z0-9^.=\-]{1,12}$")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
MAX_POSITIONS = 200


def path():
    return paths.data_dir() / "amon" / "holdings.json"


def empty():
    return {"v": 1, "positions": [], "seen": None, "rates": {"short": None, "long": None}}


def _amount(value, what, *, zero=False):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise MTError(f"{what} must be a number.")
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise MTError(f"{what} must be a number.") from None
    if not math.isfinite(n) or n < 0 or n > 1e12 or (n == 0 and not zero):
        raise MTError(f"{what} is out of range.")
    return n


def _day(value, what):
    if value in (None, ""):
        return None
    try:
        d = dt.date.fromisoformat(str(value))
    except ValueError:
        raise MTError(f"{what} must be a date like 2026-03-14.") from None
    if d.year < 1950 or d > dt.date.today() + dt.timedelta(days=1):
        raise MTError(f"{what} can't be in the future.")
    return d.isoformat()


def clean(raw):
    """Validate a whole book. Unknown keys are dropped, so nothing unexpected is ever written to disk."""
    if not isinstance(raw, dict) or not isinstance(raw.get("positions"), list):
        raise MTError("That isn't a holdings file.")
    if len(raw["positions"]) > MAX_POSITIONS:
        raise MTError(f"At most {MAX_POSITIONS} positions.")
    out = empty()
    ids = set()
    for p in raw["positions"]:
        if not isinstance(p, dict):
            raise MTError("Each position needs a ticker and a share count.")
        sym = str(p.get("sym") or "").strip().upper().replace(".", "-") if re.fullmatch(r"[A-Za-z]+\.[A-Za-z]", str(p.get("sym") or "").strip()) \
            else str(p.get("sym") or "").strip().upper()
        if not SYMBOL.match(sym):
            raise MTError(f"“{sym[:20]}” isn't a ticker.")
        shares = _amount(p.get("shares"), f"{sym} shares")
        if shares is None:
            raise MTError(f"{sym} needs a share count.")
        pid = str(p.get("id") or "")
        if not re.fullmatch(r"[a-z0-9]{6,32}", pid) or pid in ids:
            pid = uuid.uuid4().hex[:12]
        ids.add(pid)
        out["positions"].append({
            "id": pid, "sym": sym, "shares": shares,
            "cost": _amount(p.get("cost"), f"{sym} cost per share", zero=True),
            "bought": _day(p.get("bought"), f"{sym} purchase date"),
            "why": str(p.get("why") or "").strip()[:600],
            "below": _amount(p.get("below"), f"{sym} lower line"),
            "above": _amount(p.get("above"), f"{sym} upper line"),
        })
    out["seen"] = _day(raw.get("seen"), "Last look")
    for k in ("short", "long"):
        r = _amount((raw.get("rates") or {}).get(k), "Tax rate", zero=True)
        if r is not None and r > 70:
            raise MTError("Tax rate must be a percentage below 70.")
        out["rates"][k] = r
    return out


def load():
    f = path()
    try:
        return clean(json.loads(paths.read_text(f)))
    except FileNotFoundError:
        return empty()
    except (OSError, ValueError, MTError) as e:
        # Never overwrite a file we could not read: say so and let the person decide.
        raise MTError(f"Your holdings file could not be read ({f}): {e}") from e


def save(raw):
    book = clean(raw)
    f = path()
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if f.exists():
        try:
            clean(json.loads(paths.read_text(f)))
        except (ValueError, MTError):
            f.replace(f.with_suffix(f".unreadable-{dt.datetime.now():%Y%m%d%H%M%S}.json"))
    paths.atomic_write_text(f, json.dumps(book, indent=1, ensure_ascii=False) + "\n")
    try:
        f.chmod(0o600)
    except OSError:
        pass
    return book


def set_contact(email):
    from mt import core
    email = str(email or "").strip()
    if not EMAIL.match(email):
        raise MTError("Enter an email address like you@example.com.")
    core.set_config("contact", email)
    return {"contact": True}
