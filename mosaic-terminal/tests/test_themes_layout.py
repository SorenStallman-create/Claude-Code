"""Static checks for the theme layout/motion layer (theme.js LAYOUT + themes.css)."""
import re
from pathlib import Path

S = Path(__file__).resolve().parent.parent / "mt" / "app" / "static"
JS = (S / "theme.js").read_text()
CSS = (S / "themes.css").read_text()


def _ids():
    return re.findall(r"^  \['([a-z-]+)', '", JS, re.M)


def test_every_theme_has_layout():
    ids = _ids()
    assert len(ids) >= 20
    block = JS.split("export const LAYOUT = {")[1].split("};")[0]
    for i in ids:
        m = re.search(r"(?:'%s'|\b%s\b): \['(left|slim|top)', '(compact|cozy|airy)', '(snap|spring|slow)'\]" % (i, i), block)
        assert m, i
    assert {"left", "slim", "top"} <= set(re.findall(r"'(left|slim|top)'", block))


def test_css_covers_every_rail_density_motion():
    for sel in ['data-rail="slim"', 'data-rail="top"', 'data-dens="compact"', 'data-dens="airy"',
                'data-motion="snap"', 'data-motion="spring"', 'data-motion="slow"']:
        assert sel in CSS, sel


def test_reduced_motion_disables_new_animation():
    tail = CSS.split("@keyframes pn-in")[1]
    rm = tail.split("@media (prefers-reduced-motion: reduce)")[1]
    assert "animation: none" in rm and ".th-veil { display: none; }" in rm


def test_brutal_and_liquid_panels_not_white():
    assert re.search(r'\[data-theme="brutal"\] \{[^}]*--panel: #FFF0B0', CSS)
    assert "rgba(255,255,255,.74)" not in CSS.split("fixes: Neo-Brutal")[1]


def test_picks_table_scrolls_instead_of_clipping():
    assert ".panel:has(.tbl.picks)" in CSS and "overflow-x: auto" in CSS
