"""Time zones that never crash. `zoneinfo` needs the IANA database: Windows ships none (pip package `tzdata`),
so ZoneInfo("America/New_York") can raise ZoneInfoNotFoundError. `eastern()` returns the real zone when it can
and otherwise `USEastern`, a small tzinfo implementing the US daylight-saving rules (1987-today), so release
schedules, market clocks and `%Z` stay correct (EST/EDT) without tzdata. `get_tz` does the same for any zone name
(unknown names fall back to `fallback`, default US Eastern, which is what every caller here wants)."""
import datetime as dt

_ZERO = dt.timedelta(0)
_HOUR = dt.timedelta(hours=1)


def _nth_sunday(y, m, n):
    d = dt.date(y, m, 1)
    d += dt.timedelta((6 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last_sunday(y, m):
    d = dt.date(y, m + 1, 1) - dt.timedelta(days=1) if m < 12 else dt.date(y, 12, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def us_dst_bounds(y):
    """(first local date DST is in force, first local date it is not): switches happen at 02:00 local standard/daylight time."""
    if y >= 2007:
        return _nth_sunday(y, 3, 2), _nth_sunday(y, 11, 1)
    if y >= 1987:
        return _nth_sunday(y, 4, 1), _last_sunday(y, 10)
    return _last_sunday(y, 4), _last_sunday(y, 10)


class USEastern(dt.tzinfo):
    """America/New_York without tzdata: UTC-5, UTC-4 during US DST. Wall-time ambiguity at the fall-back hour resolves to
    daylight time unless fold=1 (matching zoneinfo)."""
    key = "America/New_York"

    def _is_dst_local(self, d):
        if d is None:
            return False
        start, end = us_dst_bounds(d.year)
        day = d.date()
        if day < start or day > end:
            return False
        if day == start:
            return d.hour >= 3                       # 02:00-03:00 does not exist; treat as daylight from 03:00
        if day == end:                               # 01:00-02:00 occurs twice; fold=0 is the first (daylight) pass
            return d.hour < 1 or (d.hour == 1 and not getattr(d, "fold", 0))
        return True

    def utcoffset(self, d):
        return dt.timedelta(hours=-4) if self._is_dst_local(d) else dt.timedelta(hours=-5)

    def dst(self, d):
        return _HOUR if self._is_dst_local(d) else _ZERO

    def tzname(self, d):
        return "EDT" if self._is_dst_local(d) else "EST"

    def fromutc(self, d):
        """UTC -> local wall time (overridden because the stdlib default needs a self-consistent dst() at the edges)."""
        d = d.replace(tzinfo=None)
        std = d + dt.timedelta(hours=-5)
        start, end = us_dst_bounds(std.year)
        on = dt.datetime.combine(start, dt.time(7))                  # 02:00 EST == 07:00 UTC
        off = dt.datetime.combine(end, dt.time(6))                   # 02:00 EDT == 06:00 UTC
        if on <= d < off:
            return (d + dt.timedelta(hours=-4)).replace(tzinfo=self)
        loc = std.replace(tzinfo=self)
        if d >= off and d < off + _HOUR:                             # second 01:00-02:00 pass
            loc = loc.replace(fold=1)
        return loc

    def __repr__(self):
        return "USEastern()"


_ET_ALIASES = {"US/EASTERN", "AMERICA/NEW_YORK", "US-EASTERN", "EASTERN", "EST5EDT", "AMERICA/TORONTO", "AMERICA/DETROIT"}
_FIXED = {"UTC": dt.timezone.utc, "ETC/UTC": dt.timezone.utc, "GMT": dt.timezone.utc, "Z": dt.timezone.utc}
_CACHE = {}


def get_tz(name, fallback=None):
    """ZoneInfo(name) if the database has it, else USEastern for eastern aliases / a fixed UTC for UTC, else `fallback`
    (default USEastern). Never raises."""
    key = (name or "America/New_York")
    if key in _CACHE:
        return _CACHE[key]
    tz = None
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(key)
    except Exception:  # ZoneInfoNotFoundError (a KeyError), ValueError, OSError, ImportError (no zoneinfo)
        up = key.upper()
        if up in _ET_ALIASES:
            tz = USEastern()
        elif up in _FIXED:
            tz = _FIXED[up]
        else:
            tz = fallback if fallback is not None else USEastern()
    _CACHE[key] = tz
    return tz


def eastern():
    return get_tz("America/New_York")


def tzdata_available():
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo("America/New_York")
        return True
    except Exception:
        return False
