from mt import heatkit


def test_geometry_fits():
    for w in (40, 80, 120, 160):
        tw, per = heatkit.tile_geometry(w, 12)
        assert per * tw + (per - 1) <= w and tw >= 8


def test_intensity_steps():
    assert heatkit.intensity(0, 3) == 0 and heatkit.intensity(None, 3) == 0
    assert heatkit.intensity(0.1, 3) == 1 and heatkit.intensity(-9, 3) == heatkit.STEPS


def test_tile_text_exact_width():
    a, b = heatkit.tile_text("^VIX", 3.74, 10)
    assert len(a) == len(b) == 10 and "VIX" in a and "+3.74%" in b
