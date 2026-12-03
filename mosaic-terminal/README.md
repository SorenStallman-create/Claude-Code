# mt, the Mosaic market terminal

Bloomberg-style market terminal for the command line, built to be driven by Claude Code (or by hand). Keyless data sources, `--json` everywhere.

    pip install -e .
    mt mosaic          # morning view: S1, arms, docs
    mt q SPY QQQ NVDA  # quotes
    mt chart QQQ --range 6mo --volume
    mt fund NVDA; mt insider NVDA; mt 13f berkshire
    mt macro; mt cal --days 14; mt news QQQ

See CLAUDE.md for the full command table. Run `mt --help`.
