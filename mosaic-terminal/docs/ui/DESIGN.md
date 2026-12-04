# mt ui design decisions

1. Textual (not raw Rich Live): tabs, key bindings, workers, headless `run_test()` + `export_screenshot()` for tests and PNGs.
   `--once` uses plain Rich render at terminal width (no event loop), so Claude Code can show one static frame.
2. Decode banner, our own implementation of the terminaltexteffects "decrypt" idea (type-in as block glyphs, cycle random ciphertext
   symbols in a few colors, then reveal the real char left to right, brief white-ish flash on reveal). Ciphertext set is
   `!@#$%^&*()_+=<>?/\|{}[]~`; colors cycle through violet shades. A pure function `decode_frame(target, t, seed)` makes it testable:
   t >= end returns the target exactly, t = 0 contains none of the target's characters.
3. Rule: only decorative cells (banner, borders, dividers, data rain, loading placeholders) animate. Real numbers/tickers/dates/bars are
   rendered from data by pure functions and are never touched by the animation timer.
4. Animation budget: one `set_interval(1/10)` timer (<= 12 fps), it repaints only 3 decorative widgets, measures its own frame time and
   permanently disables itself if a frame exceeds 60 ms twice in a row; also off for `--no-anim`, `MT_ANIM=0`, NO_COLOR, or < 80x24.
5. Data fetching: `@work(thread=True, exclusive=True, group=panel)` per panel, results marshalled with `call_from_thread`; a per-panel
   10 s timeout (future.result(timeout)) so a hung source shows an error instead of freezing; global refresh via `set_interval`.
6. Bars: eighth-block partial fills (▏▎▍▌▋▊▉█), diverging bars centered on 0, range bar with a ◆ marker, sparkline ▁..█.
   All are pure `str` functions with width rounding tests. NO_COLOR falls back to ASCII `#`, `-`, `|`, `*`.
7. Colors: 24-bit when COLORTERM=truecolor|24bit, else nearest xterm-256 cube index (Rich does the downgrade from `Style(color="#rrggbb")`).
8. Honesty UI: every panel footer = source | as-of | age | warnings; stale -> dim + STALE; fetch error -> red error text, never old numbers.
   "WHAT THIS MEANS" text comes only from `mt read`; unknown -> strip is hidden. Direction P(up) is labelled
   "no demonstrated edge over base rate" when track_record.direction_edge is false.

Links
- Textual workers: https://textual.textualize.io/guide/workers/
- Textual testing (run_test, size=, snapshots): https://textual.textualize.io/guide/testing/
- terminaltexteffects decrypt (typing -> cycle 80 symbols -> slow flips -> reveal fade): https://chrisbuilds.github.io/terminaltexteffects/effects/decrypt
- terminaltexteffects repo (matrix rain): https://github.com/ChrisBuilds/terminaltexteffects
- no-more-secrets (the "Sneakers" decrypt effect): https://github.com/bartobri/no-more-secrets
- Rich Live / Layout: https://rich.readthedocs.io/en/stable/live.html
