# mt, the Mosaic market terminal

Bloomberg-style market terminal for the command line, built to be driven by Claude Code (or by hand). Keyless data sources, `--json` everywhere.

    pip install -e .
    mt mosaic          # morning view: S1, arms, docs
    mt q SPY QQQ NVDA  # quotes
    mt chart QQQ --range 6mo --volume
    mt fund NVDA; mt insider NVDA; mt 13f berkshire
    mt macro; mt cal --days 14; mt news QQQ

See CLAUDE.md for the full command table. Run `mt --help`.

## mt rank

    mt rank [--top 10] [--universe all|sp100|ndx|custom] [--symbols A B ..] [--n 100] [--no-eval] [--no-test] [--json]

Ranks the screen universe three ways (calm = lowest forecast vol among names whose own vol forecast has verified walk-forward skill; qual_risk = screen composite / forecast vol; plain composite). Each score carries its walk-forward tag (tested | weak | no-edge | UNPROVEN) and the footer says plainly when nothing beat plain vol / equal-weight. A sort order by measured risk, never a direction call. Definitions and the test bar are pre-registered in the `mt/rank.py` docstring.
