"""Amon Sûl: a watchtower for what you own.

Read-only market research on this computer. It keeps one private file (your holdings and notes),
reads public sources, and never places orders.

    store.py      the private holdings file: validate, load, save
    history.py    settled daily prices, one loader for every view
    watch.py      what changed: unusual moves, SEC filings, insider trades, expected dates
    funds.py      what an ETF really holds, from its SEC N-PORT filing
    fineprint.py  what a company changed in its risk factors, and which suppliers it names
    storms.py     past market falls, replayed on today's holdings
    api.py        the loopback HTTP host
"""


def _cmd(a):
    from . import api
    return api.serve(port=a.port, open_window=not a.no_open)


def register(sub):
    p = sub.add_parser("amon", help="open Amon Sul: what changed in what you own, and what it could cost you")
    p.add_argument("--port", type=int, default=48871)
    p.add_argument("--no-open", action="store_true", help="start the local host without opening a window")
    p.set_defaults(func=_cmd)
