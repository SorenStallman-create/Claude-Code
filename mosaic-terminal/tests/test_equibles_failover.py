"""Offline regression tests for daily-price provider failures at the quote entry point."""
import datetime as dt
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from mt import core, equibles, market


class EquiblesResilience(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(core, "CACHE_DIR", Path(tmp)))
        stack.enter_context(patch.dict(os.environ, {"EQUIBLES_API_KEY": "test-only", "MT_PRICE_SOURCE": "equibles"}))
        stack.enter_context(patch.object(core.time, "sleep"))
        stack.enter_context(patch.dict(core.STALE, clear=True))
        self.today = dt.date.today().isoformat()
        self.data = json.dumps({"data": [{"date": self.today, "close": 11}]})
        self.eq, self.fallback = 200, 200
        self.calls = []
        stack.enter_context(patch.object(core.requests, "get", side_effect=self.respond))

    def respond(self, url, params, headers, timeout):
        self.calls.append((url, params))
        status, body = 503, ""
        if "equibles.com/" in url:
            status, body = self.eq, self.data
        elif "stooq.com/" in url:
            status = self.fallback
            body = f"Date,Open,High,Low,Close,Volume\n{self.today},17,18,15,16,10\n"
        return type("Reply", (), {"status_code": status, "content": body.encode(), "headers": {}})()

    def expire_equibles(self):
        url, params = next(c for c in self.calls if "equibles.com/" in c[0])
        os.utime(core._cache_path(url, params), (1, 1))

    def test_unexpired_cache_still_works_offline(self):
        self.assertEqual(market.quote_one("QQQ")["price"], 11)
        self.eq = self.fallback = 503
        self.assertEqual(market.quote_one("QQQ")["price"], 11)
        self.assertEqual(len(self.calls), 1)

    def test_expired_cache_falls_back(self):
        self.assertEqual(market.quote_one("QQQ")["price"], 11)
        self.expire_equibles()
        self.eq = 503
        quote = market.quote_one("QQQ")
        self.assertEqual(quote["price"], 16)
        self.assertIn("Stooq", quote["source"])

    def test_expired_cache_with_all_feeds_down_has_no_price(self):
        self.assertEqual(market.quote_one("QQQ")["price"], 11)
        self.expire_equibles()
        self.eq = self.fallback = 503
        quote = market.quote_one("QQQ")
        self.assertIn("error", quote)
        self.assertNotIn("price", quote)

    def test_bad_provider_payloads_fail_over(self):
        for i, payload in enumerate(("<html>", "[]", '{"data":{}}', '{"data":[null]}',
                                     '{"data":[{"date":"bogus","close":11}]}',
                                     '{"data":[{"date":"2026-01-01","close":"11"}]}',
                                     '{"data":[{"date":"2026-01-01","close":true}]}',
                                     '{"data":[{"date":"2026-01-01","close":NaN}]}',
                                     '{"data":[],"meta":{"hasMore":"false"}}')):
            with self.subTest(payload=payload):
                self.data = payload
                quote = market.quote_one(f"T{i}")
                self.assertEqual(quote["price"], 16)
                self.assertIn("Stooq", quote["source"])

    def test_incomplete_pagination_is_not_a_complete_quote(self):
        self.data = json.dumps({"data": [{"date": self.today, "close": 11}], "meta": {"hasMore": True}})
        with patch.object(equibles, "MAX_PAGES", 1):
            self.assertEqual(market.quote_one("QQQ")["price"], 16)
