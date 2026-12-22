"""mt: Bloomberg-style terminal. One subcommand per module; add a module by listing it in MODULES."""
import argparse
import importlib
import os
import re
import sys
from pathlib import Path

from . import __version__
from . import term
from .core import MTError

# module name -> must define register(sub). A module that fails to load is reported loudly, never silently.
MODULES = ["market", "sec", "macro", "flows", "mosaic", "verify", "predict", "ui", "read", "screen", "positions", "rank", "insiderdata", "track", "ledger", "risk", "pead", "drops", "next", "picks", "app", "amon"]
# third-party packages every install needs (name as imported)
DEPENDENCIES = ["requests", "numpy", "textual", "rich", "pypdf"]

FIX_HINT = ('fix: re-run the installer, or in the mt environment run: pip install -e "<repo>/mosaic-terminal" '
            "(a plain install includes every dependency)")


def build_id():
    """Which build is this? git HEAD short hash if the package sits in a checkout, else the text of a BUILD file
    (written by CI / the installer, next to the package or one level up), else 'zip' (a downloaded snapshot)."""
    here = Path(__file__).resolve().parent
    for d in (here, *here.parents[:3]):
        g = d / ".git"
        try:
            if g.is_file():                                   # worktree / submodule: "gitdir: path"
                g = (d / g.read_text(encoding="utf-8").split(":", 1)[1].strip()).resolve()
            if g.is_dir():
                head = (g / "HEAD").read_text(encoding="utf-8").strip()
                if head.startswith("ref:"):
                    ref = head.split(None, 1)[1]
                    f = g / ref
                    if f.exists():
                        head = f.read_text(encoding="utf-8").strip()
                    else:
                        head = next((ln.split()[0] for ln in (g / "packed-refs").read_text(encoding="utf-8").splitlines()
                                     if ln.strip().endswith(" " + ref)), "")
                if re.fullmatch(r"[0-9a-f]{7,40}", head or ""):
                    return head[:7]
        except (OSError, IndexError, ValueError):
            pass
    for f in (here / "BUILD", here.parent / "BUILD", here.parents[1] / "BUILD"):   # last = the install root, where update.ps1/update.sh write it
        try:
            v = f.read_text(encoding="utf-8").strip().splitlines()[0].strip()
            if v:
                return v[:40]
        except (OSError, IndexError):
            pass
    return "zip"


def _skipped_list(failed):
    """failed dict -> entries: plain `module` (file absent: stale ZIP) or `module (ExcType: message)`."""
    return [m if err.startswith("missing from this download") else f"{m} ({err})" for m, err in failed.items()]


def status(ap_skipped=None):
    """-> dict(version, build, modules (all), loaded, skipped [(name, why)]). Used by `mt --version` and `mosaic doctor`."""
    skipped = _skipped_list(build()[1]) if ap_skipped is None else ap_skipped
    bad = {s.split(" ", 1)[0] for s in skipped}
    return {"version": __version__, "build": build_id(), "modules": list(MODULES),
            "loaded": [m for m in MODULES if m not in bad], "skipped": list(skipped)}


def version_text():
    st = status()
    lines = [f"mt {st['version']} (build {st['build']}, python {sys.version.split()[0]}, {sys.platform})",
             "modules loaded:  " + " ".join(st["loaded"]),
             "modules skipped: " + ("; ".join(st["skipped"]) if st["skipped"] else "none")]
    stale = [s for s in st["skipped"] if " " not in s]       # plain name: the module file itself is absent
    broken = [s for s in st["skipped"] if " " in s]          # name (Type: message): present but failed to import
    if stale:
        lines.append(f"WARNING: {', '.join(stale)} missing: your download is older than the branch; re-download the ZIP and re-run the installer")
    if broken:
        lines.append("WARNING: modules failed to import (dependency missing or broken): pip install -e ./mosaic-terminal, or re-run the installer")
    return "\n".join(lines)


class _Version(argparse.Action):
    def __init__(self, option_strings, dest=argparse.SUPPRESS, default=argparse.SUPPRESS, help=None):
        super().__init__(option_strings, dest, nargs=0, default=default, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        print(version_text())
        parser.exit()


class _Parser(argparse.ArgumentParser):
    """Top-level parser: when a command is unknown AND some module failed to load, say why (the real exception) instead of
    only argparse's 'invalid choice', which hides a missing dependency such as numpy."""
    skipped = ()

    def error(self, message):
        if self.skipped and "invalid choice" in message:
            sys.stderr.write("mt: some modules failed to load, so their commands are missing:\n")
            for s in self.skipped:
                sys.stderr.write(f"  {s}\n")
            sys.stderr.write("fix: re-run the installer, or `pip install -e ./mosaic-terminal` (installs every dependency); "
                             "`mt --version` lists loaded and skipped modules\n")
        super().error(message)


def build():
    """-> (parser, failed). failed maps module name -> 'ExcType: message' for modules that did not load
    (a plain name with no message is a module file absent from this download: stale ZIP)."""
    ap = _Parser(prog="mt", description="Market terminal for Claude Code. Add --json to any command for machine output.")
    ap.add_argument("--version", action=_Version, help="print version, build id and the loaded/skipped modules")
    sub = ap.add_subparsers(dest="cmd", metavar="command")
    failed = {}
    for m in MODULES:
        try:
            importlib.import_module(f"mt.{m}").register(sub)
        except ModuleNotFoundError as e:
            failed[m] = "missing from this download (stale ZIP)" if e.name == f"mt.{m}" else f"{type(e).__name__}: {e}"
        except Exception as e:  # noqa: BLE001  a broken module must not take the whole CLI down, but must be visible
            failed[m] = f"{type(e).__name__}: {e}"
    ap.skipped = tuple(_skipped_list(failed))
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


def main(argv=None):
    term.force_utf8_stdio()   # Windows consoles/pipes default to cp1252: never let a glyph raise UnicodeEncodeError
    ap, failed = build()
    argv = sys.argv[1:] if argv is None else list(argv)
    if failed and not (argv and argv[0] in ("doctor", "--version")):
        # always visible (stderr, so --json stdout stays clean): which module failed and why
        for m, err in failed.items():
            print(f"mt: module '{m}' failed to load: {err}", file=sys.stderr)
        print(f"mt: {FIX_HINT}. Run `mt doctor` for details.", file=sys.stderr)
    try:
        args = ap.parse_args(argv)
        if not getattr(args, "func", None):
            ap.print_help()
            return 0
        args.func(args)
    except MTError as e:
        print(f"mt: {e}", file=sys.stderr)
        if getattr(e, "hint", None):
            print(f"mt: hint: {e.hint}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        try:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")   # silence the interpreter's flush-at-exit error after a closed pipe
        except OSError:
            pass
        return 0
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
