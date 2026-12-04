"""mt: Bloomberg-style terminal. One subcommand per module; add a module by listing it in MODULES."""
import argparse
import importlib
import os
import sys

from .core import MTError

# module name -> must define register(sub). Failures to import are reported, not fatal.
MODULES = ["market", "sec", "macro", "flows", "mosaic", "verify", "predict", "ui", "read", "screen"]


def build():
    ap = argparse.ArgumentParser(prog="mt", description="Market terminal for Claude Code. Add --json to any command for machine output.")
    sub = ap.add_subparsers(dest="cmd", metavar="command")
    skipped = []
    for m in MODULES:
        try:
            importlib.import_module(f"mt.{m}").register(sub)
        except ModuleNotFoundError as e:
            if e.name == f"mt.{m}":
                skipped.append(m)
            else:  # a missing optional dependency (e.g. textual for `ui`) must not take the CLI down
                skipped.append(f"{m} (missing {e.name})")
        except Exception as e:  # a broken module must not take the whole CLI down
            skipped.append(f"{m} ({type(e).__name__}: {e})")
    return ap, skipped


def main(argv=None):
    ap, skipped = build()
    if skipped and os.environ.get("MT_DEBUG"):
        print("mt: modules skipped: " + "; ".join(skipped), file=sys.stderr)
    args = ap.parse_args(argv)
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
