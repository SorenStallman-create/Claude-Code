"""mt: Bloomberg-style terminal. One subcommand per module; add a module by listing it in MODULES."""
import argparse
import importlib
import os
import sys

from .core import MTError

# module name -> must define register(sub). A module that fails to load is reported loudly, never silently.
MODULES = ["market", "sec", "macro", "flows", "mosaic", "verify", "predict", "ui", "read", "screen"]
# third-party packages every install needs (name as imported)
DEPENDENCIES = ["requests", "numpy", "textual", "rich", "pypdf"]

FIX_HINT = ('fix: re-run the installer, or in the mt environment run: pip install -e "<repo>/mosaic-terminal" '
            "(a plain install includes every dependency)")


def build():
    """-> (parser, failed) where failed maps module name -> 'ExcType: message' for modules that did not load."""
    ap = argparse.ArgumentParser(prog="mt", description="Market terminal for Claude Code. Add --json to any command for machine output.")
    ap.add_argument("--version", action="store_true", help="print version and loaded modules")
    sub = ap.add_subparsers(dest="cmd", metavar="command")
    failed = {}
    for m in MODULES:
        try:
            importlib.import_module(f"mt.{m}").register(sub)
        except Exception as e:  # noqa: BLE001  a broken module must not take the whole CLI down, but must be visible
            failed[m] = f"{type(e).__name__}: {e}"
    _register_doctor(sub)
    return ap, failed


def _register_doctor(sub):
    p = sub.add_parser("doctor", help="import every module and dependency and show the real errors")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_doctor)


def check_imports():
    """Import every dependency and every mt module; return rows {kind, name, ok, version, error}."""
    rows = []
    for dep in DEPENDENCIES:
        try:
            mod = importlib.import_module(dep)
            rows.append({"kind": "dependency", "name": dep, "ok": True, "version": getattr(mod, "__version__", ""), "error": None})
        except Exception as e:  # noqa: BLE001
            rows.append({"kind": "dependency", "name": dep, "ok": False, "version": "", "error": f"{type(e).__name__}: {e}"})
    for m in MODULES:
        try:
            importlib.import_module(f"mt.{m}")
            rows.append({"kind": "module", "name": m, "ok": True, "version": "", "error": None})
        except Exception as e:  # noqa: BLE001
            rows.append({"kind": "module", "name": m, "ok": False, "version": "", "error": f"{type(e).__name__}: {e}"})
    return rows


def _doctor(args):
    import json
    rows = check_imports()
    bad = [r for r in rows if not r["ok"]]
    if getattr(args, "json", False):
        json.dump({"ok": not bad, "checks": rows}, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        for r in rows:
            mark = "OK  " if r["ok"] else "FAIL"
            extra = r["version"] if r["ok"] else r["error"]
            print(f"{mark}  {r['kind']:<10} {r['name']:<10} {extra}")
        print("all modules and dependencies import" if not bad else f"{len(bad)} problem(s). {FIX_HINT}")
    if bad:
        raise SystemExit(1)


def _version(failed):
    try:
        from importlib.metadata import version
        v = version("mosaic-terminal")
    except Exception:  # noqa: BLE001
        v = "unknown"
    loaded = [m for m in MODULES if m not in failed]
    print(f"mt {v}  modules loaded: {', '.join(loaded)}")
    for m, err in failed.items():
        print(f"  NOT LOADED {m}: {err}")


def main(argv=None):
    ap, failed = build()
    argv = sys.argv[1:] if argv is None else list(argv)
    if "--version" in argv:
        _version(failed)
        return 1 if failed else 0
    if failed and not (argv and argv[0] == "doctor"):
        # always visible (stderr, so --json stdout stays clean): which module failed and why
        for m, err in failed.items():
            print(f"mt: module '{m}' failed to load: {err}", file=sys.stderr)
        print(f"mt: {FIX_HINT}. Run `mt doctor` for details.", file=sys.stderr)
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:  # argparse 'invalid choice' for a command whose module failed to load
        if failed and e.code == 2:
            print("mt: that command may belong to a module that failed to load (see above)", file=sys.stderr)
        raise
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    try:
        args.func(args)
    except MTError as e:
        print(f"mt: {e}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
