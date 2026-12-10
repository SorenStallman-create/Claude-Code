"""mt.app.tradecheck: pure checklist math and edge cases (offline)."""
import pytest

from mt.app import tradecheck as TC


def status(r, cid):
    return next(c["status"] for c in r["checks"] if c["id"] == cid)


def test_position_tax_and_percent_math():
    r = TC.check("NVDA", 10, 100.0, 0, 10_000, [])
    assert r["position_usd"] == 1000.0
    assert r["pct_of_account"] == 10.0
    t = r["after_tax"]
    assert t["term"] == "short" and t["rate"] == 0.2975
    assert t["gain_usd"] == 100.0
    assert t["tax_usd"] == pytest.approx(29.75)
    assert t["net_pct"] == pytest.approx(7.025, abs=0.01)
    assert t["days_to_long_term"] == 366
    assert status(r, "tax") == "WARN"


def test_long_term_boundary_and_days_left():
    at_365 = TC.check("NVDA", 1, 100, 365, 10_000, [])["after_tax"]
    assert at_365["term"] == "short" and at_365["days_to_long_term"] == 1
    at_366 = TC.check("NVDA", 1, 100, 366, 10_000, [])["after_tax"]
    assert at_366["term"] == "long" and at_366["rate"] == 0.2075
    assert at_366["days_to_long_term"] == 0
    assert status(TC.check("NVDA", 1, 100, 400, 10_000, []), "tax") == "PASS"
    assert TC.check("NVDA", 1, 100, 400, 10_000, [])["after_tax"]["net_pct"] == pytest.approx(7.925, abs=0.01)


def test_one_percent_rule_max_shares_default_stop():
    # 1% of 10,000 = 100; stop 8% of 100 = 8 per share -> 12.5 -> floor 12
    r = TC.check("NVDA", 12, 100, 0, 10_000, [])
    assert r["size"]["max_shares"] == 12
    assert r["size"]["loss_at_stop_usd"] == 96.0
    assert r["stop_source"] == "default" and r["stop_pct"] == 8.0
    assert status(r, "size") == "PASS"
    over = TC.check("NVDA", 13, 100, 0, 10_000, [])
    assert over["size"]["max_shares"] == 12
    assert status(over, "size") == "FAIL"


def test_custom_stop_changes_size():
    r = TC.check("NVDA", 50, 100, 0, 10_000, [], stop_pct=4)
    assert r["size"]["max_shares"] == 25
    assert r["stop_source"] == "param"


def test_exact_boundary_is_not_a_fail():
    # 1% / (price * stop) lands exactly on a whole number: 100 / (50 * 0.1) = 20 sh
    r = TC.check("XYZ", 20, 50, 0, 10_000, [], stop_pct=10)
    assert r["size"]["max_shares"] == 20
    assert status(r, "size") == "PASS"


def test_single_bet_cap_and_core_exempt():
    r = TC.check("NVDA", 11, 100, 0, 10_000, [])
    assert r["concentration"]["single_pct"] == 11.0
    assert status(r, "single") == "FAIL"
    core = TC.check("QQQ", 500, 100, 0, 10_000, [])
    assert core["concentration"]["core_exempt"] is True
    assert status(core, "single") == "PASS"
    assert status(core, "total") == "PASS"


def test_conviction_total_counts_existing_non_core_not_core():
    holdings = [{"symbol": "QQQ", "value": 8000}, {"symbol": "AMD", "value": 600}]
    r = TC.check("NVDA", 5, 100, 0, 10_000, holdings)  # +500 NVDA -> conviction 1100 = 11%
    assert r["concentration"]["conviction_total_pct"] == 11.0
    assert status(r, "total") == "FAIL"
    ok = TC.check("QQQ", 5, 100, 0, 10_000, holdings)  # core buy does not add to conviction
    assert ok["concentration"]["conviction_total_pct"] == 6.0
    assert status(ok, "total") == "PASS"


def test_same_symbol_held_counts_toward_single_bet():
    holdings = [{"symbol": "NVDA", "value": 800}]
    r = TC.check("NVDA", 3, 100, 0, 10_000, holdings)  # 800 + 300 = 11%
    assert r["concentration"]["single_pct"] == 11.0
    assert status(r, "single") == "FAIL"


def test_leverage_flag_and_gross_cap():
    r = TC.check("QLD", 10, 100, 0, 10_000, [])  # 1000 x2 = 20%
    assert r["leverage"]["multiplier"] == 2
    assert r["leverage"]["gross_pct"] == 20.0
    assert status(r, "lev") == "WARN"
    assert status(r, "gross") == "PASS"
    big = TC.check("TQQQ", 50, 100, 0, 10_000, [{"symbol": "QQQ", "value": 9000}])  # 9000 + 5000*3 = 24000
    assert big["leverage"]["gross_pct"] == 240.0
    assert status(big, "gross") == "FAIL"


def test_existing_leveraged_holding_is_flagged():
    r = TC.check("QQQ", 1, 100, 0, 10_000, [{"symbol": "QLD", "value": 2000}])
    assert r["leverage"]["held_leveraged"] == ["QLD"]
    assert status(r, "lev") == "WARN"
    assert r["leverage"]["gross_pct"] == pytest.approx((2000 * 2 + 100) / 100)


def test_zero_shares_is_fail_not_exception():
    r = TC.check("NVDA", 0, 100, 0, 10_000, [])
    assert status(r, "shares") == "FAIL"
    assert r["position_usd"] is None and r["size"] is None
    assert r["overall"] == "FAIL"


def test_negative_and_non_numeric_shares():
    assert status(TC.check("NVDA", -3, 100, 0, 10_000, []), "shares") == "FAIL"
    assert status(TC.check("NVDA", "abc", 100, 0, 10_000, []), "shares") == "FAIL"
    assert status(TC.check("NVDA", float("nan"), 100, 0, 10_000, []), "shares") == "FAIL"


def test_missing_price_skips_price_checks():
    for px in (None, 0, -5, "x"):
        r = TC.check("NVDA", 10, px, 0, 10_000, [])
        assert status(r, "price") == "FAIL"
        assert r["position_usd"] is None and r["pct_of_account"] is None
        assert r["overall"] == "FAIL"


@pytest.mark.parametrize("bad", ["", "  ", "1NVDA?", "NVDA ETF", "A" * 11, None, "$NVDA"])
def test_bad_symbol(bad):
    r = TC.check(bad, 10, 100, 0, 10_000, [])
    assert status(r, "symbol") == "FAIL"
    assert r["symbol"] is None
    assert r["overall"] == "FAIL"


def test_symbol_normalised_and_dot_dash_allowed():
    assert TC.check(" brk.b ", 1, 100, 0, 10_000, [])["symbol"] == "BRK.B"
    assert TC.check("brk-b", 1, 100, 0, 10_000, [])["symbol"] == "BRK-B"


def test_unknown_account_warns_and_skips_percent_checks():
    r = TC.check("NVDA", 10, 100, 0, None, [])
    assert r["pct_of_account"] is None and r["size"] is None
    assert status(r, "account") == "WARN"
    assert status(r, "size") == "WARN"
    assert r["after_tax"]["net_pct"] == pytest.approx(7.025, abs=0.01)  # % of position still known
    assert r["overall"] == "WARN"


def test_bad_stop_fails_and_bad_hold_days_fail():
    assert status(TC.check("NVDA", 1, 100, 0, 10_000, [], stop_pct=0), "stop") == "FAIL"
    assert status(TC.check("NVDA", 1, 100, 0, 10_000, [], stop_pct=120), "stop") == "FAIL"
    assert status(TC.check("NVDA", 1, 100, -1, 10_000, []), "hold") == "FAIL"
    assert status(TC.check("NVDA", 1, 100, 2.5, 10_000, []), "hold") == "FAIL"


def test_unknown_hold_days_assumes_short_term_with_warning():
    r = TC.check("NVDA", 1, 100, None, 10_000, [])
    assert r["after_tax"]["term"] == "short" and r["after_tax"]["days_to_long_term"] is None
    assert any("hold days unknown" in w for w in r["warnings"])


def test_overall_is_worst_and_signs_are_words_and_symbols():
    r = TC.check("NVDA", 10, 100, 400, 10_000, [])
    assert r["overall"] == "PASS"
    for c in r["checks"]:
        assert c["status"] in ("PASS", "WARN", "FAIL")
        assert c["sign"] == TC.SIGN[c["status"]]
    assert TC.check("NVDA", 10, 100, 0, 10_000, [])["overall"] == "WARN"


def test_resolve_account_prefers_holdings_file():
    assert TC.resolve_account(5000, 12000) == (12000, "holdings")
    assert TC.resolve_account(5000, None) == (5000, "param")
    assert TC.resolve_account(None, None) == (None, None)
    assert TC.resolve_account("abc", 0) == (None, None)


def test_mcp_tool_registered_and_runs(monkeypatch):
    from mt.app import mcp, server
    assert any(t[0] == "mosaic_trade_check" for t in mcp.TOOLS)
    monkeypatch.setattr(server, "ep_tradecheck", lambda q: {"seen": q, "overall": "PASS"}, raising=False)
    monkeypatch.setattr(mcp, "_server", lambda: server)
    out = mcp.t_trade_check({"symbol": "NVDA", "shares": 5, "price": None, "account_usd": 1000})
    assert out["seen"] == {"symbol": "NVDA", "shares": 5, "account_usd": 1000}


def test_fractional_shares_judged_on_loss_not_floored_max():
    # budget 100; 8% stop on 100 = 8 per share, so 12.5 sh is exactly the budget and 12.1 sh is inside it
    assert status(TC.check("NVDA", 12.1, 100, 0, 10_000, []), "size") == "PASS"
    assert status(TC.check("NVDA", 12.5, 100, 0, 10_000, []), "size") == "PASS"
    assert status(TC.check("NVDA", 12.6, 100, 0, 10_000, []), "size") == "FAIL"


@pytest.mark.parametrize("sh, px, acct, stop", [(1e-200, 1e-200, 10_000, None), (1e200, 1e200, 10_000, None),
                                                (1e10, 1e10, 1e-300, None), (1, 1e-300, 10_000, 1e-300)])
def test_extreme_magnitudes_fail_cleanly(sh, px, acct, stop):
    import json
    r = TC.check("NVDA", sh, px, 0, acct, [], stop_pct=stop)
    json.dumps(r, allow_nan=False)  # no inf or nan reaches the JSON layer
    assert r["overall"] == "FAIL"


def test_unpriced_holding_is_flagged_not_silently_dropped():
    r = TC.check("NVDA", 10, 100, 0, 10_000, [{"symbol": "QLD", "value": None}])
    assert status(r, "held") == "WARN"
    assert "QLD" in next(c["detail"] for c in r["checks"] if c["id"] == "held")
    assert r["overall"] == "WARN"


def test_unknown_holdings_warn_and_count_nothing():
    r = TC.check("NVDA", 10, 100, 400, 10_000, None)
    assert status(r, "held") == "WARN"
    assert r["concentration"]["conviction_before_usd"] == 0
    assert r["overall"] == "WARN"


def _pv(origin, rows=(("QQQ", 3600.0), ("QLD", 900.0)), total=4500.0):
    return {"holdings": {"origin": origin, "entry_date": "2026-11-02", "message": None},
            "positions": [{"symbol": s, "value": v} for s, v in rows], "totals": {"value": total, "cash": 0.0}, "as_of": "2026-12-10"}


def test_endpoint_s1_placeholder_is_not_counted_as_holdings(monkeypatch):
    from mt.app import server
    monkeypatch.setattr(server, "ep_positions", lambda q: _pv("s1-default"))
    monkeypatch.setattr(server, "ep_quote", lambda q: [{"price": 555.0}])
    r = server.ep_tradecheck({"symbol": "NVDA", "shares": "5", "price": "100", "account_usd": "10000"})
    assert r["concentration"]["conviction_before_usd"] == 0
    assert status(r, "held") == "WARN"
    assert r["account_usd"] == 10_000 and r["account_source"] == "param"


def test_endpoint_typed_price_is_used_as_typed(monkeypatch):
    from mt.app import server
    calls = []
    monkeypatch.setattr(server, "ep_positions", lambda q: _pv("/x/holdings.json", (), 0.0))
    monkeypatch.setattr(server, "ep_quote", lambda q: calls.append(q) or [{"price": 555.0}])
    for bad in ("0", "-5", "abc"):
        r = server.ep_tradecheck({"symbol": "NVDA", "shares": "5", "price": bad, "account_usd": "10000"})
        assert status(r, "price") == "FAIL" and r["price_source"] is None
    assert calls == []  # an entered price is never replaced by the quote
    ok = server.ep_tradecheck({"symbol": "NVDA", "shares": "5", "price": "", "account_usd": "10000"})
    assert ok["price_source"] == "quote" and calls


def test_endpoint_typed_account_is_flagged_when_holdings_file_sets_it(monkeypatch):
    from mt.app import server
    monkeypatch.setattr(server, "ep_positions", lambda q: _pv("/x/holdings.json"))
    monkeypatch.setattr(server, "ep_quote", lambda q: [{"price": 555.0}])
    r = server.ep_tradecheck({"symbol": "NVDA", "shares": "5", "price": "100", "account_usd": "3000"})
    assert r["account_usd"] == 4500.0 and r["account_source"] == "holdings"
    assert any("not used" in w for w in r["warnings"])


def test_endpoint_unreadable_holdings_warn(monkeypatch):
    from mt.app import server

    def boom(q):
        raise server.MTError("quote service down")
    monkeypatch.setattr(server, "ep_positions", boom)
    monkeypatch.setattr(server, "ep_quote", lambda q: [{"price": 555.0}])
    r = server.ep_tradecheck({"symbol": "NVDA", "shares": "5", "price": "100", "account_usd": "10000", "hold_days": "0"})
    assert status(r, "held") == "WARN" and r["overall"] == "WARN"


# ---- S1 sleeve: its own bucket, outside the conviction cap, with its own line
def test_s1_symbols_match_the_built_in_s1_default():
    from mt import positions
    assert TC.S1_SYMS == frozenset(k for k in positions.S1_DEFAULT if k not in ("cost", "entry_date", "cash"))


def test_s1_holding_does_not_count_toward_conviction_cap():
    holdings = [{"symbol": "QLD", "value": 9000}]
    r = TC.check("NVDA", 5, 100, 0, 10_000, holdings)  # QLD is S1 sleeve: conviction = 500 = 5%
    assert r["concentration"]["conviction_total_pct"] == 5.0
    assert status(r, "total") == "PASS"
    assert r["s1_sleeve"]["pct_of_account"] == 90.0
    assert r["s1_sleeve"]["line"] == "S1 sleeve: 90.00% of account"
    assert status(r, "s1") == "PASS"


def test_s1_buy_is_exempt_from_single_cap_but_gross_cap_still_applies():
    r = TC.check("QLD", 20, 100, 0, 10_000, [])  # 2000 = 20% in S1 sleeve, 40% gross
    assert status(r, "single") == "PASS" and r["concentration"]["bucket"] == "s1"
    assert r["s1_sleeve"]["pct_of_account"] == 20.0
    assert status(r, "gross") == "PASS" and r["leverage"]["gross_pct"] == 40.0
    big = TC.check("QLD", 80, 100, 0, 10_000, [])  # 8000 x2 = 160% gross
    assert status(big, "gross") == "FAIL"


def test_s1_line_with_unknown_account_or_holdings():
    assert TC.check("QQQ", 1, 100, 0, None, [])["s1_sleeve"]["line"] == "S1 sleeve: account size unknown"
    r = TC.check("NVDA", 1, 100, 0, 10_000, None)
    assert r["s1_sleeve"]["line"] == "S1 sleeve: holdings unknown" and status(r, "s1") == "WARN"


def test_s1_held_usd_param_counts_placeholder_sleeve():
    r = TC.check("NVDA", 5, 100, 0, 10_000, None, s1_held_usd=4500)
    assert r["s1_sleeve"]["pct_of_account"] == 45.0
    assert r["concentration"]["conviction_before_usd"] == 0


# ---- long-term from dates
def test_entry_date_anniversary_is_exact():
    # sold on the same calendar date one year later is still short-term; the next day is long-term
    same = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2025-12-10", trade_date="2026-12-10")
    assert same["after_tax"]["term"] == "short" and same["after_tax"]["days_to_long_term"] == 1
    nxt = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2025-12-10", trade_date="2026-12-11")
    assert nxt["after_tax"]["term"] == "long" and nxt["hold_days"] == 366


def test_entry_date_leap_year_counts_the_extra_day():
    # 2024-02-28 -> 2025-02-28 is the same calendar date one year later: still short-term; 2025-03-01 is long-term
    r = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2024-02-28", trade_date="2025-02-28")
    assert r["after_tax"]["term"] == "short"
    r3 = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2024-02-28", trade_date="2025-03-01")
    assert r3["after_tax"]["term"] == "long" and r3["hold_days"] == 367
    # 2024-03-01 -> 2025-02-28 is 364 days: still short
    r2 = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2024-03-01", trade_date="2025-02-28")
    assert r2["after_tax"]["term"] == "short" and r2["after_tax"]["days_to_long_term"] == 2


def test_feb_29_anniversary_uses_mar_1():
    r = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2024-02-29", trade_date="2025-02-28")
    assert r["after_tax"]["term"] == "short"
    r2 = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2024-02-29", trade_date="2025-03-02")
    assert r2["after_tax"]["term"] == "long"


def test_entry_date_overrides_hold_days_with_warning():
    r = TC.check("NVDA", 1, 100, 10, 10_000, [], entry_date="2024-01-01", trade_date="2026-01-01")
    assert r["after_tax"]["term"] == "long" and r["hold_days"] == 731
    assert any("ignored" in w for w in r["warnings"])


def test_bad_or_future_entry_date_fails_and_falls_back():
    bad = TC.check("NVDA", 1, 100, 400, 10_000, [], entry_date="2026-13-01", trade_date="2026-12-10")
    assert status(bad, "entry") == "FAIL" and bad["after_tax"]["term"] == "long"  # falls back to hold_days
    fut = TC.check("NVDA", 1, 100, None, 10_000, [], entry_date="2026-12-11", trade_date="2026-12-10")
    assert status(fut, "entry") == "FAIL" and fut["overall"] == "FAIL"


def test_bad_trade_date_fails():
    r = TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="yesterday")
    assert status(r, "date") == "FAIL" and r["overall"] == "FAIL"


# ---- side and wash sale
def test_invalid_side_fails():
    r = TC.check("NVDA", 1, 100, 0, 10_000, [], side="short")
    assert status(r, "side") == "FAIL" and r["overall"] == "FAIL"


def test_sell_at_loss_warns_with_wash_text():
    r = TC.check("NVDA", 10, 90, 400, 10_000, [], side="sell", cost_basis=100)
    assert status(r, "wash") == "WARN"
    detail = next(c["detail"] for c in r["checks"] if c["id"] == "wash")
    assert detail.startswith("Wash-sale: buying the same or substantially identical security within 30 days before or after the sale disallows the loss (IRS Pub 550)")
    assert r["wash_sale"]["at_loss"] is True
    assert r["size"] is None and r["concentration"] is None  # buy-only rules are skipped on a sell


def test_sell_at_gain_passes_and_uses_holdings_cost():
    holdings = [{"symbol": "NVDA", "value": 1200, "shares": 10, "cost": 1000}]  # basis 100
    gain = TC.check("NVDA", 10, 120, 400, 10_000, holdings, side="sell")
    assert status(gain, "wash") == "PASS" and gain["wash_sale"]["at_loss"] is False
    loss = TC.check("NVDA", 10, 90, 400, 10_000, holdings, side="sell")
    assert status(loss, "wash") == "WARN" and loss["wash_sale"]["basis_source"] == "holdings"


def test_sell_without_basis_warns_unknown():
    r = TC.check("NVDA", 10, 90, 400, 10_000, [], side="sell")
    assert status(r, "wash") == "WARN" and "cost basis unknown" in next(c["detail"] for c in r["checks"] if c["id"] == "wash")


def test_sell_ignores_stop_value():  # a bad stop does not block a sell
    r = TC.check("NVDA", 10, 90, 400, 10_000, [], side="sell", stop_pct=150, cost_basis=100)
    assert not any(c["id"] == "stop" for c in r["checks"])


def test_buy_after_recent_loss_sale_within_30_days_warns():
    recent = [{"symbol": "NVDA", "date": "2026-11-25", "loss": True}]
    before = TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="2026-12-10", recent_sales=recent)  # 15 days after sale
    assert status(before, "wash") == "WARN"
    assert "15 days before this buy" in next(c["detail"] for c in before["checks"] if c["id"] == "wash")
    after = TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="2026-11-20", recent_sales=recent)  # sale 5 days after this buy
    assert status(after, "wash") == "WARN"


def test_buy_outside_window_or_gain_sale_passes():
    old = [{"symbol": "NVDA", "date": "2026-10-01", "loss": True}]
    assert status(TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="2026-12-10", recent_sales=old), "wash") == "PASS"
    gain = [{"symbol": "NVDA", "date": "2026-12-01", "loss": False}]
    assert status(TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="2026-12-10", recent_sales=gain), "wash") == "PASS"
    other = [{"symbol": "AMD", "date": "2026-12-01", "loss": True}]
    assert status(TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="2026-12-10", recent_sales=other), "wash") == "PASS"


def test_window_is_inclusive_at_30_days():
    recent = [{"symbol": "NVDA", "date": "2026-11-10", "loss": True}]
    assert status(TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="2026-12-10", recent_sales=recent), "wash") == "WARN"
    recent31 = [{"symbol": "NVDA", "date": "2026-11-09", "loss": True}]
    assert status(TC.check("NVDA", 1, 100, 0, 10_000, [], trade_date="2026-12-10", recent_sales=recent31), "wash") == "PASS"


def test_bad_recent_sales_entries_warn_not_crash():
    r = TC.check("NVDA", 1, 100, 0, 10_000, [], recent_sales=[{"symbol": "NVDA", "date": "nope"}, "x"])
    assert any("ignored" in w for w in r["warnings"])
    assert not any(c["id"] == "wash" for c in TC.check("NVDA", 1, 100, 0, 10_000, [], recent_sales="junk")["checks"])
    assert json_ok(r)


def json_ok(r):
    import json
    json.dumps(r, allow_nan=False)
    return True


def test_recent_sales_not_given_is_a_warning_not_a_row():
    r = TC.check("NVDA", 1, 100, 0, 10_000, [])
    assert not any(c["id"] == "wash" for c in r["checks"])
    assert any("recent_sales not given" in w for w in r["warnings"])


def test_endpoint_passes_side_recent_and_entry(monkeypatch):
    import json as _json
    from mt.app import server
    monkeypatch.setattr(server, "ep_positions", lambda q: _pv("/x/holdings.json", (("NVDA", 1200.0),), 1200.0))
    monkeypatch.setattr(server, "ep_quote", lambda q: [{"price": 90.0}])
    recent = _json.dumps([{"symbol": "NVDA", "date": "2026-12-01", "loss": True}])
    r = server.ep_tradecheck({"symbol": "NVDA", "shares": "1", "price": "", "account_usd": "", "side": "buy", "recent_sales": recent,
                              "trade_date": "2026-12-10", "entry_date": "2025-01-01"})
    assert status(r, "wash") == "WARN" and r["after_tax"]["term"] == "long"
    bad = server.ep_tradecheck({"symbol": "NVDA", "shares": "1", "price": "100", "account_usd": "10000", "recent_sales": "{not json"})
    assert any("not valid JSON" in w for w in bad["warnings"])
    sell = server.ep_tradecheck({"symbol": "NVDA", "shares": "1", "price": "90", "account_usd": "10000", "side": "sell",
                                 "cost_basis": "100"})
    assert status(sell, "wash") == "WARN" and sell["side"] == "sell"
