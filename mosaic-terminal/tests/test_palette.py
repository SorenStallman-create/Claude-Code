import asyncio

from mt import palette, ui


def test_fuzzy_basics():
    assert palette.fuzzy("", "anything") == 0
    assert palette.fuzzy("zz", "tab HOME") is None
    assert palette.fuzzy("HOME", "tab home") is not None
    assert palette.fuzzy("th", "tab home") is not None and palette.fuzzy("ht", "tab") is None


def test_fuzzy_ranking():
    assert palette.fuzzy("ra", "range 1d") > palette.fuzzy("ra", "chart style rank")
    es = palette.entries_for(ui.TABS, ui.TAB_LABEL, ["purple", "mono"])
    top = palette.rank("chart", es)
    assert top[0][0] == "tab CHART" or top[0][0].startswith("chart")
    assert palette.rank("ref", es)[0][1] == "refresh"
    assert palette.rank("mono", es)[0][:2] == ("theme mono", "theme")


def test_ticker_entry_first():
    es = palette.entries_for(ui.TABS, ui.TAB_LABEL, ["purple"], "nvda")
    assert es[0] == ("chart NVDA", "symbol", ("NVDA",))
    assert palette.entries_for(ui.TABS, ui.TAB_LABEL, ["purple"], "two words")[0][1] != "symbol"


def test_palette_app_flow():
    App = ui.make_app_class()

    async def go():
        app = App(demo=True, no_anim=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.5)
            await app.workers.wait_for_complete()
            await pilot.press("colon")
            await pilot.pause(0.2)
            assert type(app.screen).__name__ == "PaletteScreen"
            await pilot.press(*"macro")
            await pilot.press("enter")
            await pilot.pause(0.3)
            assert app.active_tab == "macro"
            await pilot.press("ctrl+p")
            await pilot.pause(0.2)
            await pilot.press(*"range 1y")
            await pilot.press("enter")
            await pilot.pause(0.3)
            assert app.active_tab == "chart" and app.ctx.chart_rng == "1y"
            await pilot.press("colon")
            await pilot.pause(0.2)
            await pilot.press(*"msft")
            await pilot.press("enter")
            await pilot.pause(0.3)
            assert app.ctx.chart_sym == "MSFT"
            await pilot.press("colon")
            await pilot.press("escape")
            await pilot.pause(0.2)
            assert type(app.screen).__name__ != "PaletteScreen"
        return True
    assert asyncio.run(go())
