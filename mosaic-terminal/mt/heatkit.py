"""Heat tiles: pure builders for the HEAT panel (market-wide colour map of 1D %). Returns lines as list of cell rows.

A tile is `tw` cells wide, two lines: symbol (bold) over signed 1D %. Background intensity grows with |x|/scale in
steps; no colour -> sign glyph only (`+`/`-`/`=`)."""

STEPS = 5


def tile_geometry(width, n, tmin=8, tmax=14, gap=1):
    """(tile_width, per_row) so tiles fill `width`; tw in [tmin, tmax]."""
    per = max(1, min(n, (width + gap) // (tmin + gap)))
    tw = min(tmax, (width + gap) // per - gap)
    return max(tmin if width >= tmin else width, tw), per


def intensity(x, scale):
    """0..STEPS: 0 = flat/unknown."""
    if x is None or x == 0:
        return 0
    return max(1, min(STEPS, int(abs(x) / scale * STEPS + 0.999)))


def tile_text(sym, x, tw, ascii_=False):
    """Two exact-width plain strings (symbol line, pct line), centred."""
    s = str(sym).lstrip("^")[:tw]
    if x is None:
        p = "-"
    else:
        p = f"{x:+.2f}%" if abs(x) < 100 else f"{x:+.0f}%"
    return s.center(tw), p[:tw].center(tw)
