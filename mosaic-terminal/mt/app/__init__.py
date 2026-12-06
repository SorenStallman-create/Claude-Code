"""Mosaic desktop app: local JSON API + static UI on top of mt. `mt app`, `mt model ...`."""
import json
import sys


def _emit(a, data, render):
    if getattr(a, "json", False):
        print(json.dumps(data, indent=2, default=str))
    else:
        render(data)


def _cmd_app(a):
    from . import server
    server.serve(port=a.port, open_window=not a.no_open)


def _render_test(r):
    print(f"{r['model']['name']} on {r['sym']}  {r['window']['first']} -> {r['window']['last']} ({r['window']['bars']} bars)")
    print(f"VERDICT {r['verdict']}: {r['verdict_reason']}")
    lc = r["leak_check"]
    print(f"leak check: {'ok' if lc['ok'] else 'LEAK'} ({lc['checked']} bars checked)  p={r['p_value']:.3f}  trials={r['trials']['n']} (Bonferroni p={r['trials']['p_bonferroni']:.3f})")
    print(f"{'':8}{'CAGR%':>8}{'bench%':>8}{'maxDD%':>8}{'sharpe':>8}{'vs match':>9}")
    for k in ("unseen", "develop", "full"):
        s = r["stats"][k]
        sh = "-" if s["sharpe"] is None else f"{s['sharpe']:.2f}"
        print(f"{k:8}{s['cagr_pct']:8.2f}{s['bench_cagr_pct']:8.2f}{s['max_dd_pct']:8.1f}{sh:>8}{s['excess_vs_matched_pt']:+9.2f}")
    if r.get("after_tax"):
        at = r["after_tax"]
        print(f"after tax: CAGR {at['cagr_pct']:.2f}% vs buy&hold {at['bench_cagr_pct']:.2f}% (tax paid {at['tax_paid_pct_of_final']:.1f}% of final)")
    for w in r["warnings"]:
        print("WARNING:", w)


def _cmd_model(a):
    from . import lab
    from mt.core import MTError
    act = a.action
    if act == "list":
        rows = lab.list_models()
        _emit(a, rows, lambda rs: [print(f"{m['id']:<22} {m['kind']:<8} {m['default_symbol']:<5} {m['name']}  -  {m['description']}") for m in rs])
    elif act == "add":
        if not a.arg:
            raise MTError("usage: mt model add FILE")
        row = lab.add_plugin_file(a.arg)
        _emit(a, row, lambda m: print(f"added model {m['id']} ({m['name']}) -> {m['file']}"))
    elif act == "test":
        if not a.arg:
            raise MTError("usage: mt model test ID [--sym QQQ]")
        r = lab.backtest(a.arg, sym=a.sym, start=a.start, cost_bps=a.cost_bps, cash=a.cash, tax=not a.no_tax)
        _emit(a, r, _render_test)
    else:
        raise MTError("usage: mt model list | add FILE | test ID")


def register(sub):
    p = sub.add_parser("app", help="open the Mosaic desktop app (local server on 127.0.0.1)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-open", action="store_true", help="start the server without opening a window")
    p.set_defaults(func=_cmd_app)
    m = sub.add_parser("model", help="model lab: list, add a plugin file, or run the walk-forward test")
    m.add_argument("action", choices=["list", "add", "test"])
    m.add_argument("arg", nargs="?", help="FILE for add, model ID for test")
    m.add_argument("--sym", default=None, help="symbol (default: the model's own)")
    m.add_argument("--start", type=int, default=2000)
    m.add_argument("--cost-bps", type=float, default=5.0)
    m.add_argument("--cash", choices=["tbill", "zero"], default="tbill")
    m.add_argument("--no-tax", action="store_true")
    m.add_argument("--json", action="store_true")
    m.set_defaults(func=_cmd_model)
