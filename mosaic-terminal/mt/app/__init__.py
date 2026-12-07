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
    server.serve(port=a.port, open_window=not a.no_open, browser=a.browser, dry_run=a.dry_run)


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


def _render_robust(r):
    print(f"{r['label']}\n{r['model']['name']} on {r['sym']} vs {r['benchmark']}, {r['paths']} paths, seed {r['seed']}")
    x = r["real"]
    print(f"real {x['from']} -> {x['to']}: CAGR {x['model_cagr']:.2f}% vs {x['bench_cagr']:.2f}% ({x['gap']:+.2f} pt), max drop {x['model_maxdd']:.1f}% vs {x['bench_maxdd']:.1f}%, Sharpe {x['model_sharpe']:.2f} vs {x['bench_sharpe']:.2f}")
    for b, s in r["synthetic"].items():
        m, bn = s["model_cagr"], s["bench_cagr"]
        print(f"block {b}: CAGR 5/50/95 model {m['p5']:.1f}/{m['p50']:.1f}/{m['p95']:.1f}  bench {bn['p5']:.1f}/{bn['p50']:.1f}/{bn['p95']:.1f}  "
              f"P(beat) {s['p_beat'] * 100:.0f}%  median gap {s['gap_median']:+.2f} pt/yr  max drop median {s['model_maxdd']['median']:.0f}% 5th worst {s['model_maxdd']['p5']:.0f}%  "
              f"Sharpe {s['model_sharpe_median']:.2f}  decisions/path {s['decisions_median']:.0f}")
    k = r["rule"]
    print(f"robust (beats in >= {k['min_beat'] * 100:.0f}% of block-20 paths AND 5th worst drop inside {k['max_drop_ok']:.0f}% in both): {'YES' if k['robust'] else 'NO'}"
          + ("" if k["robust"] else "  <- " + "; ".join(k["failed"])))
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
    elif act == "robust":
        if not a.arg:
            raise MTError("usage: mt model robust ID [--sym QQQ] [--paths 500]")
        from . import robust
        r = robust.run(a.arg, sym=a.sym, start=a.start, cash=a.cash, paths=a.paths, cost_bps=a.cost_bps)
        _emit(a, r, _render_robust)
    else:
        raise MTError("usage: mt model list | add FILE | test ID | robust ID")


def _cmd_mcp(a):
    from . import mcp
    return mcp.main()


def _cmd_journal(a):
    from . import journal
    from mt.core import MTError
    if a.action == "add":
        if not a.text:
            raise MTError("usage: mt journal add TEXT [--kind decision] [--sym QQQ] [--model ID] [--tags a,b] [--link ID]")
        e = journal.add(a.kind, " ".join(a.text), sym=a.sym, model=a.model, tags=a.tags, link=a.link)
        _emit(a, e, lambda e: print(f"journal {e['id']} {e['ts_utc']} {e['kind']}"))
    else:
        rows = journal.list(limit=a.limit, kind=a.kind_filter, sym=a.sym)
        _emit(a, rows, lambda rs: [print(f"{e['ts_utc']}  {e['id']}  {e['kind']:<8} {e.get('sym') or '-':<5} [{e['author']}] {e['text'][:100]}") for e in rs])


def register(sub):
    p = sub.add_parser("app", help="open the Mosaic desktop app (local server on 127.0.0.1)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-open", action="store_true", help="start the server without opening a window")
    p.add_argument("--browser", action="store_true", help="force the Chrome/Edge --app fallback instead of the native window")
    p.add_argument("--dry-run", action="store_true", help="print which window backend would be used, then exit")
    p.set_defaults(func=_cmd_app)
    m = sub.add_parser("model", help="model lab: list, add a plugin file, or run the walk-forward test")
    m.add_argument("action", choices=["list", "add", "test", "robust"])
    m.add_argument("arg", nargs="?", help="FILE for add, model ID for test")
    m.add_argument("--sym", default=None, help="symbol (default: the model's own)")
    m.add_argument("--start", type=int, default=2000)
    m.add_argument("--cost-bps", type=float, default=5.0)
    m.add_argument("--cash", choices=["tbill", "zero"], default="tbill")
    m.add_argument("--paths", type=int, default=500, help="robust: synthetic paths (cap 2000)")
    m.add_argument("--no-tax", action="store_true")
    m.add_argument("--json", action="store_true")
    m.set_defaults(func=_cmd_model)
    k = sub.add_parser("mcp", help="run Mosaic as an MCP server on stdio (for Claude Code: claude mcp add mosaic -- mt mcp)")
    k.set_defaults(func=_cmd_mcp)
    j = sub.add_parser("journal", help="decision journal: add or list entries")
    j.add_argument("action", choices=["add", "list"])
    j.add_argument("text", nargs="*", help="add: the entry text")
    j.add_argument("--kind", choices=["note", "decision", "trade", "review"], default="note", help="add: entry kind")
    j.add_argument("--kind-filter", dest="kind_filter", choices=["note", "decision", "trade", "review"], default=None, help="list: only this kind")
    j.add_argument("--sym", default=None)
    j.add_argument("--model", default=None)
    j.add_argument("--tags", default=None, help="comma-separated")
    j.add_argument("--link", default=None, help="id of an earlier entry (to amend it) or a URL")
    j.add_argument("--limit", type=int, default=20)
    j.add_argument("--json", action="store_true")
    j.set_defaults(func=_cmd_journal)
