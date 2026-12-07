"""Command palette: pure fuzzy matching + entry list (no Textual import); the modal screen is built lazily by make_screen()."""

CHART_RANGES = [("1d", "1d"), ("5d", "5d"), ("1mo", "1mo"), ("3mo", "3mo"), ("6mo", "6mo"), ("1y", "1y"), ("2y", "2y"), ("5y", "5y")]


def fuzzy(query, text):
    """Subsequence match. Returns a score (higher is better) or None. Case-insensitive; empty query matches everything with 0.
    Rewards a prefix, word starts and consecutive runs; penalises gaps and late starts."""
    q, t = query.lower().replace(" ", ""), text.lower()
    if not q:
        return 0
    score, pos, prev = 0, 0, -2
    for ch in q:
        i = t.find(ch, pos)
        if i < 0:
            return None
        score += 10
        if i == prev + 1:
            score += 8                                   # consecutive run
        if i == 0 or t[i - 1] in " /-_:":
            score += 6                                   # word start
        score -= min(i - pos, 5)                         # gap
        prev, pos = i, i + 1
    if t.startswith(q):
        score += 20
    return score - len(t) // 8


def rank(query, entries, limit=40):
    """entries: [(label, action, arg)]. Sorted best first; ties keep list order."""
    out = []
    for n, e in enumerate(entries):
        s = fuzzy(query, e[0])
        if s is not None:
            out.append((-s, n, e))
    out.sort(key=lambda x: (x[0], x[1]))
    return [e for _, _, e in out[:limit]]


def entries_for(tabs, labels, themes, query=""):
    """Static entries (label, action name without `action_`, arg tuple). A typed ticker adds `chart <SYM>` first."""
    es = []
    q = query.strip()
    if q and q.replace(".", "").replace("-", "").replace("^", "").isalnum() and len(q) <= 12:
        es.append((f"chart {q.upper()}", "symbol", (q.upper(),)))
    es += [(f"tab {labels[t]}", "tab", (t,)) for t in tabs]
    es += [(f"range {r}", "range", (r,)) for r, _ in CHART_RANGES]
    es += [("chart style", "chart_style", ()), ("chart volume", "chart_vol", ()), ("chart sma", "chart_sma", ()), ("chart s1 lines", "chart_s1", ())]
    es += [(f"theme {t}", "theme", (t,)) for t in themes]
    es += [("refresh", "refresh", ()), ("errors", "errors", ()), ("help", "help", ()), ("quit", "quit", ())]
    return es


def make_screen():
    from textual.binding import Binding
    from textual.containers import Vertical
    from textual.screen import ModalScreen
    from textual.widgets import Input, OptionList
    from textual.widgets.option_list import Option

    class PaletteScreen(ModalScreen):
        BINDINGS = [Binding("escape", "dismiss_none", "close"), Binding("down", "move(1)", show=False, priority=True), Binding("up", "move(-1)", show=False, priority=True)]
        DEFAULT_CSS = """
        PaletteScreen { align: center top; }
        PaletteScreen > Vertical { width: 56; max-width: 95%; height: auto; max-height: 20; margin-top: 3; background: #1c1c24; border: heavy #8b5cf6; }
        PaletteScreen Input { border: none; height: 1; padding: 0 1; background: #25252f; }
        PaletteScreen OptionList { height: auto; max-height: 15; border: none; background: #1c1c24; }
        """

        def __init__(self, tabs, labels, themes):
            super().__init__()
            self._src = (tabs, labels, themes)
            self._shown = []

        def compose(self):
            with Vertical():
                yield Input(placeholder=": command, tab, or ticker", id="pal-in")
                yield OptionList(id="pal-list")

        def on_mount(self):
            self.query_one(Input).focus()
            self._fill("")

        def _fill(self, q):
            es = entries_for(*self._src, q)
            self._shown = rank(q, es) if q.strip() else es[:40]
            ol = self.query_one(OptionList)
            ol.clear_options()
            ol.add_options([Option(e[0]) for e in self._shown])
            if self._shown:
                ol.highlighted = 0

        def on_input_changed(self, event):
            self._fill(event.value)

        def on_input_submitted(self, event):
            ol = self.query_one(OptionList)
            i = ol.highlighted if ol.highlighted is not None else 0
            self.dismiss(self._shown[i] if self._shown else None)

        def on_option_list_option_selected(self, event):
            self.dismiss(self._shown[event.option_index])

        def action_move(self, d):
            ol = self.query_one(OptionList)
            if self._shown:
                ol.highlighted = ((ol.highlighted or 0) + int(d)) % len(self._shown)

        def action_dismiss_none(self):
            self.dismiss(None)

    return PaletteScreen
