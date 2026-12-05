"""Terminal capability layer: UTF-8 stdio, ANSI/VT enabling on Windows, color policy, and the glyph tier.

Glyph tiers (what the UI and CLI may draw):
  full    braille canvas (2x4 dots), spinner/decode glyphs (✻✶✳✢·), box drawing, all blocks, ◆ ▲ ● arrows
  blocks  no braille, no dingbat spinners: half/full blocks (▁..█ ▌ ░▒▓ ▀▄), box drawing and a few CP437-safe symbols
  ascii   + - | # . * o only (every non-ASCII glyph is mapped 1:1 to ASCII)
Choice (first match wins): MT_GLYPHS=full|blocks|ascii; TERM=dumb -> ascii;
stdout encoding that cannot encode the tier's glyphs -> the best tier it can; Windows: Windows Terminal (WT_SESSION),
VS Code (TERM_PROGRAM/VSCODE_*), mintty/Git Bash (MSYSTEM), ConEmu, WezTerm, Alacritty -> full, legacy conhost -> blocks
(ascii if VT could not be enabled); other OS with a UTF-8 stream -> full. MT_BRAILLE=0 keeps working (canvas falls back
to half blocks only; see `braille_ok`). Color: MT_COLOR=0/1, NO_COLOR, else TTY. All functions take explicit inputs
(`env`, `nt`, `encoding`) so the selection matrix is unit-testable on any OS."""
import os
import sys

TIERS = ("full", "blocks", "ascii")
_FULL_SAMPLE = "⠿✻✶✳✢·█▌◆"
_BLOCK_SAMPLE = "█▌▀▄░▒▓│─"


def is_windows(nt=None):
    return (os.name == "nt" or sys.platform == "win32") if nt is None else nt


# ---------------------------------------------------------------- stdio
def force_utf8_stdio():
    """Windows consoles/pipes default to cp1252 (or the OEM page): printing box/braille/arrow glyphs would raise
    UnicodeEncodeError. Reconfigure stdout/stderr to UTF-8 with errors='replace' (never raises) and tell children
    (`python -m mt ...` subprocesses) to do the same. Safe on every OS and on streams that cannot be reconfigured."""
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    for s in (sys.stdout, sys.stderr, sys.stdin):
        try:
            if s is None:
                continue
            enc = (getattr(s, "encoding", None) or "").lower().replace("_", "-")
            if enc not in ("utf-8", "utf8", "utf-8-sig"):
                s.reconfigure(encoding="utf-8", errors="replace")
            elif s is not sys.stdin and getattr(s, "errors", None) == "strict":
                s.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def child_env(extra=None):
    """Environment for `python -m mt` children: UTF-8 stdio regardless of the parent's locale."""
    e = dict(os.environ)
    e["PYTHONUTF8"] = "1"
    e["PYTHONIOENCODING"] = "utf-8"
    if extra:
        e.update(extra)
    return e


_VT_DONE = []


def enable_vt(nt=None):
    """Turn on ANSI escape processing for the Windows console (ENABLE_VIRTUAL_TERMINAL_PROCESSING on stdout and stderr).
    -> True when escapes will work (always True off Windows). Idempotent; never raises."""
    if not is_windows(nt):
        return True
    if _VT_DONE:
        return _VT_DONE[0]
    ok = False
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        ok = True
        for std in (-11, -12):                        # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            h = k32.GetStdHandle(std)
            mode = ctypes.c_uint32()
            if h and h != -1 and k32.GetConsoleMode(h, ctypes.byref(mode)):
                if not (mode.value & 0x0004):
                    ok = bool(k32.SetConsoleMode(h, mode.value | 0x0004)) and ok
    except Exception:
        try:
            os.system("")                              # classic trick: the shell call flips VT on as a side effect
            ok = True
        except Exception:
            ok = False
    _VT_DONE.append(ok)
    return ok


# ---------------------------------------------------------------- color
def color_policy(env=None, isatty=None):
    """-> True/False. MT_COLOR=0 off, =1 on; else on only for a TTY with NO_COLOR unset."""
    env = os.environ if env is None else env
    flag = env.get("MT_COLOR")
    if flag == "0":
        return False
    if flag == "1":
        return True
    if "NO_COLOR" in env:
        return False
    if isatty is None:
        try:
            isatty = sys.stdout.isatty()
        except (AttributeError, ValueError):
            isatty = False
    return bool(isatty)


# ---------------------------------------------------------------- glyph tier
def can_encode(sample, encoding):
    try:
        sample.encode(encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def _modern_windows_terminal(env):
    return any(env.get(k) for k in ("WT_SESSION", "VSCODE_PID", "VSCODE_INJECTION", "ConEmuPID", "WEZTERM_EXECUTABLE",
                                    "ALACRITTY_LOG", "ALACRITTY_WINDOW_ID", "MSYSTEM", "TABBY_CONFIG_DIRECTORY")) \
        or env.get("TERM_PROGRAM") in ("vscode", "WezTerm", "Tabby", "mintty", "Hyper", "iTerm.app")


def choose_tier(env=None, nt=None, encoding="utf-8", vt=True):
    """Pure glyph-tier selection (see module doc). `encoding` is the stdout encoding; `vt` is whether ANSI works."""
    env = os.environ if env is None else env
    forced = (env.get("MT_GLYPHS") or "").strip().lower()
    if forced in TIERS:
        return forced
    term = (env.get("TERM") or "").lower()
    if term == "dumb":
        return "ascii"
    tier = "full"
    if is_windows(nt):
        if not _modern_windows_terminal(env):
            tier = "blocks" if vt else "ascii"        # legacy conhost: Consolas/raster fonts lack braille + dingbats
    if tier == "full" and not can_encode(_FULL_SAMPLE, encoding):
        tier = "blocks"
    if tier == "blocks" and not can_encode(_BLOCK_SAMPLE, encoding):
        tier = "ascii"                                  # e.g. cp1252 has no block elements at all
    return tier


def stdout_encoding():
    return getattr(sys.stdout, "encoding", None) or "utf-8"


def detect_tier():
    """Tier for the current process (env + OS + stdout encoding + VT)."""
    return choose_tier(os.environ, None, stdout_encoding(), enable_vt())


def braille_ok(tier, env=None):
    env = os.environ if env is None else env
    return tier == "full" and env.get("MT_BRAILLE") != "0"


# ---------------------------------------------------------------- glyph degradation (1 char -> 1 char, widths preserved)
_BLOCKS_MAP = {"✻": "*", "✶": "*", "✳": "*", "✢": "*", "✽": "*", "✕": "x", "✓": "v", "✔": "v", "◆": "♦", "◇": "◊", "●": "•",
               "◂": "◄", "▸": "►", "◃": "◄", "▹": "►", "⚠": "!", "╌": "-", "┄": "-", "┈": "-", "▏": "▌", "▎": "▌", "▍": "▌",
               "▋": "▌", "▊": "█", "▉": "█", "…": "…", "·": "·", "⠀": " "}
_ASCII_MAP = {"█": "#", "▉": "#", "▊": "#", "▋": "#", "▌": "#", "▍": "#", "▎": "#", "▏": "#", "▐": "#", "▀": "#", "▄": "#",
              "▓": "#", "▒": "+", "░": ".", "▁": "_", "▂": ".", "▃": "-", "▅": "=", "▆": "+", "▇": "*", "│": "|", "┃": "|",
              "─": "-", "━": "-", "┄": "-", "╌": "-", "┈": "-", "═": "=", "║": "|", "┌": "+", "┐": "+", "└": "+", "┘": "+",
              "├": "+", "┤": "+", "┬": "+", "┴": "+", "┼": "+", "╭": "+", "╮": "+", "╯": "+", "╰": "+", "╔": "+", "╗": "+",
              "╚": "+", "╝": "+", "◆": "*", "◇": "o", "●": "o", "○": "o", "■": "#", "□": "o", "▲": "^", "▼": "v", "◂": "<",
              "▸": ">", "◄": "<", "►": ">", "◀": "<", "▶": ">", "✕": "x", "✓": "v", "✔": "v", "⚠": "!", "→": ">", "←": "<",
              "↑": "^", "↓": "v", "…": ".", "·": ".", "÷": "/", "≤": "<", "≥": ">", "Δ": "d", "›": ">", "‹": "<", "×": "x",
              "—": "-", "–": "-", "•": "*", "♦": "*", "◊": "o", "±": "+", "µ": "u", "σ": "s", "μ": "u", "°": "o", "≈": "~",
              "✻": "*", "✶": "*", "✳": "*", "✢": "+", "✽": "*"}
_TABLES = {}


def degrade_table(tier):
    """str.translate table for a tier (None for full). Mappings are 1:1 so cell widths and Rich spans stay valid."""
    if tier == "full":
        return None
    if tier not in _TABLES:
        if tier == "blocks":
            _TABLES[tier] = str.maketrans(_BLOCKS_MAP)
        else:
            _TABLES[tier] = str.maketrans(_ASCII_MAP)
    return _TABLES[tier]


def degrade(s, tier):
    """Map glyphs the tier cannot draw. ascii: anything still non-ASCII (braille included) becomes '#' or '?'."""
    if tier == "full" or not s or s.isascii():
        return s
    out = s.translate(degrade_table(tier))
    if tier == "ascii" and not out.isascii():
        out = "".join(c if ord(c) < 128 else ("#" if 0x2800 <= ord(c) <= 0x28FF else "?") for c in out)
    return out


SPIN_FULL = "·✢✳✶✻✽✻✶✳✢"
SPIN_BLOCKS = "▁▂▃▄▅▆▇█▇▆▅▄▃▂"
SPIN_ASCII = "|/-\\"


def spinner_set(tier):
    return {"full": SPIN_FULL, "blocks": SPIN_BLOCKS}.get(tier, SPIN_ASCII)


# decode/cipher glyph pools (the `!@#$%^&*()` look): full uses punctuation only already; blocks adds shade blocks
CIPHER_BLOCKS = "!@#$%^&*()_+=<>?/\\|{}[]~░▒▓"
