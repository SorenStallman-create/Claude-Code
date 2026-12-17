"""Offline forecast input regressions. Run via unittest or pytest; no data service needed."""
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from mt import core, forecast_data as F, predict as P
from mt.tz import eastern

FIX = Path(__file__).parent / "fixtures" / "predict"
QQQ = (FIX / "QQQ.csv").read_text(encoding="utf-8-sig")
LAST = "2024-09-30"
PREV = "2024-09-27"


def stamp(day, hour=9, minute=30):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hour, minute), eastern()).timestamp()


def chart():
    """Repackage the checked-in daily bars in Yahoo's shape; times are simulated."""
    rows = list(csv.DictReader(QQQ.splitlines()))
    meta = {"symbol": "QQQ", "dataGranularity": "1d", "exchangeTimezoneName": "America/New_York",
            "currentTradingPeriod": {"regular": {"end": stamp(LAST, 16, 0)}}}
    indicators = {"quote": [{"close": [float(row["close"]) for row in rows]}],
                  "adjclose": [{"adjclose": [float(row["adj"]) for row in rows]}]}
    return {"chart": {"result": [{"meta": meta, "timestamp": [stamp(row["date"]) for row in rows],
                                  "indicators": indicators}]}}


class ForecastInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for context in (patch.object(P, "CACHE_DIR", self.root), patch.object(core, "CACHE_DIR", self.root),
                        patch.object(core, "STALE", {}), patch.dict(os.environ, {"MT_DATA": tmp.name, "MT_CONFIG": tmp.name}),
                        patch.object(core.requests, "get", side_effect=AssertionError("unexpected network request"))):
            context.start()
            self.addCleanup(context.stop)
        self.j = chart()
        self.r = self.j["chart"]["result"][0]

    def test_settlement_boundary_and_unknown_session(self):
        end = stamp(LAST, 16, 0)
        self.assertEqual(str(P.parse_chart(self.j, end + 599)["dates"][-1]), PREV)
        self.assertEqual(str(P.parse_chart(self.j, end + 600)["dates"][-1]), LAST)
        for end_value in [None, stamp(PREV, 16, 0), stamp("2024-10-01", 16, 0), "bad"]:
            self.r["meta"]["currentTradingPeriod"]["regular"]["end"] = end_value
            d = P.parse_chart(self.j, end + 900)
            self.assertEqual(str(d["dates"][-1]), PREV)
            self.assertIn("unsettled", d["warnings"][0])

    def test_future_and_unsettled_are_both_filtered(self):
        d = P.parse_chart(self.j, stamp(PREV, 12, 0))
        self.assertEqual(str(d["dates"][-1]), "2024-09-26")
        self.assertIn("future", " ".join(d["warnings"]))
        self.assertIn("unsettled", " ".join(d["warnings"]))

    def test_crypto_never_uses_in_progress_day(self):
        self.r["meta"]["instrumentType"] = "CRYPTOCURRENCY"
        self.assertEqual(str(P.parse_chart(self.j, stamp(LAST, 17, 0))["dates"][-1]), PREV)

    def test_misaligned_or_unusable_prices_rejected(self):
        prices = self.r["indicators"]["quote"][0]["close"]
        for bad in [float("nan"), float("inf"), 10**400, 0, -1, True, "42"]:
            prices[-1] = bad
            with self.subTest(bad=bad), self.assertRaises(core.MTError):
                P.parse_chart(self.j, stamp(LAST, 17, 0))
        prices.pop()
        with self.assertRaisesRegex(core.MTError, "length"):
            P.parse_chart(self.j, stamp(LAST, 17, 0))

    def test_missing_bar_and_unadjusted_source_are_visible(self):
        self.r["indicators"]["quote"][0]["close"][-1] = None
        del self.r["indicators"]["adjclose"]
        d = P.parse_chart(self.j, stamp(LAST, 17, 0))
        self.assertEqual(str(d["dates"][-1]), PREV)
        self.assertIn("missing", " ".join(d["warnings"]))
        self.assertIn("unadjusted", P.forecast(d)["source"])

    def test_duplicate_or_bad_timestamps_rejected(self):
        for bad in [self.r["timestamp"][-2], None, float("inf"), 10**30]:
            self.r["timestamp"][-1] = bad
            with self.subTest(bad=bad), self.assertRaises(core.MTError):
                P.parse_chart(self.j, stamp(LAST, 17, 0))

    def seed_cache(self, when):
        params = {"period1": P.HIST_START, "period2": 2000000000, "interval": "1d"}
        with patch.object(core.time, "time", return_value=when), patch.object(core, "_fetch", return_value=json.dumps(self.j)):
            core.get(P.YF.format("QQQ"), params, ttl=P.HIST_TTL, provenance={})
        return core._timed_cache_path(core._cache_path(P.YF.format("QQQ"), params))

    def test_cache_retains_pre_close_time_across_process_reload(self):
        end = stamp(LAST, 16, 0)
        clock = [end + 599]

        def fetch(*_args, **_kwargs):
            clock[0] = end + 601      # response arrives after eligibility boundary
            return json.dumps(self.j)

        with patch.object(core.time, "time", side_effect=lambda: clock[0]), patch.object(core, "_fetch", side_effect=fetch):
            first = P.load_series("QQQ")
        self.assertEqual(str(first["dates"][-1]), PREV)
        self.assertEqual(first["retrieved_utc"], "2024-09-30T20:09:59Z")
        params = {"period1": P.HIST_START, "period2": 2000000000, "interval": "1d"}
        cache = core._timed_cache_path(core._cache_path(P.YF.format("QQQ"), params))
        os.utime(cache, (end + 601, end + 601))
        program = '''
import json, sys
from unittest.mock import patch
from mt import core, predict as P
with patch.object(core.time, "time", return_value=float(sys.argv[1])), patch.object(core, "_fetch", side_effect=core.MTError("offline")) as http:
    d = P.load_series("QQQ")
print(json.dumps([str(d["dates"][-1]), d["retrieved_utc"], d["stale"], http.call_count]))
'''
        cmd = [sys.executable, "-B", "-c", program, str(end + 663)]
        text = subprocess.check_output(cmd, cwd=FIX.parents[2], env={**os.environ, "MT_CACHE": str(self.root)}, text=True)
        self.assertEqual(json.loads(text), [PREV, "2024-09-30T20:09:59Z", True, 1])

    def test_legacy_cache_is_not_proof_of_settlement(self):
        from mt.app import server
        now = stamp(LAST, 17, 0)
        params = {"period1": P.HIST_START, "period2": 2000000000, "interval": "1d"}
        legacy = core._cache_path(P.YF.format("QQQ"), params)
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(json.dumps(self.j), encoding="utf-8")
        os.utime(legacy, (now, now))
        key = ("fc", "QQQ", 21)
        old = self.root / "app_cache" / (hashlib.sha1(repr(key).encode()).hexdigest()[:24] + ".json")
        old.parent.mkdir()
        old.write_text(json.dumps({"saved": "2024-09-30 21:00 UTC", "val": {"as_of": LAST}}))
        with patch.object(server, "_cache", {}), patch.object(core.time, "time", return_value=now), \
                patch.object(core, "_fetch", side_effect=core.MTError("offline")):
            with self.assertRaisesRegex(core.MTError, "offline"):
                P.load_series("QQQ")
            with self.assertRaisesRegex(core.MTError, "offline"):
                server.ep_forecast({"sym": "QQQ", "h": "21"})

    def test_invalid_refresh_does_not_poison_good_cache(self):
        cache = self.seed_cache(stamp(LAST, 12, 0))
        before = cache.read_bytes()
        for body in ['{"chart":', json.dumps(self.j).replace('"QQQ"', '"SPY"')]:
            with self.subTest(body=body[:20]), patch.object(core.time, "time", return_value=stamp(LAST, 17, 0)), \
                    patch.object(core, "_fetch", return_value=body):
                current = P.load_series("QQQ")
            self.assertTrue(current["stale"])
            self.assertEqual(str(current["dates"][-1]), PREV)
            self.assertEqual(cache.read_bytes(), before)

    def test_cached_midday_price_cannot_mature_when_offline(self):
        self.seed_cache(stamp(LAST, 12, 0))
        with patch.object(core.time, "time", return_value=stamp(LAST, 17, 0)), \
                patch.object(core, "_fetch", side_effect=core.MTError("offline")) as http:
            d = P.load_series("QQQ")
        self.assertEqual(http.call_count, 1)
        self.assertEqual(str(d["dates"][-1]), PREV)
        self.assertEqual(d["retrieved_utc"], "2024-09-30T16:00:00Z")
        self.assertIn("STALE", d["warnings"][0])

    def test_post_close_revalidates_once_then_uses_warm_snapshot(self):
        self.seed_cache(stamp(LAST, 12, 0))
        with patch.object(core.time, "time", return_value=stamp(LAST, 17, 0)), \
                patch.object(core, "_fetch", return_value=json.dumps(self.j)) as http:
            first = P.load_series("QQQ")
            second = P.load_series("QQQ")
        self.assertEqual(http.call_count, 1)
        self.assertEqual(str(first["dates"][-1]), LAST)
        self.assertEqual(first["retrieved_utc"], second["retrieved_utc"])

    def test_fred_validation_and_strict_previous_observation(self):
        text = "\ufeffobservation_date,T10Y2Y\n2024-01-01,-0.4\n2024-01-02,.\n2024-01-03,0.3"
        with patch.object(P, "get", return_value=text):
            days, rates = P.load_fred("T10Y2Y")
        self.assertEqual(rates.tolist(), [-0.4, 0.3])
        self.assertEqual(P.fred_asof(days, days, rates)[-1], -0.4)
        for wrong in [text.replace("T10Y2Y", "WRONG"), text.replace("03,", "01,"),
                      text.replace("0.3", "nan"), text.replace("0.3", "1.3,3")]:
            with self.assertRaises(core.MTError):
                F.parse_fred_csv(wrong, "T10Y2Y")
        days, rates = F.parse_fred_csv((FIX / "T10Y2Y.csv").read_text(), "T10Y2Y")
        self.assertEqual(len(days), len(rates))
        self.assertGreater(len(days), 1000)

    def test_late_iv_falls_back_explicitly(self):
        d = F.parse_price_csv(QQQ, "QQQ", as_of=LAST)
        iv = F.parse_price_csv(QQQ, "^VXN", as_of="2024-09-20")
        with patch.object(P, "load_series", return_value=iv):
            P.attach_iv(d, {"vol": "iv"})
        self.assertNotIn("iv", d)
        self.assertIn("too old", d["warnings"][-1])

    def test_evaluation_cache_tracks_price_date_and_iv_corrections(self):
        d = F.parse_price_csv(QQQ, "QQQ", as_of=LAST)
        d["iv"] = d["dates"].copy(), d["close"].copy()
        method = {**P.METHOD, "vol": "iv"}
        with patch.object(P, "evaluate", return_value={"ok": True}) as evaluate:
            P.cached_eval(d, 21, method=method)
            P.cached_eval(d, 21, method=method)
            self.assertEqual(evaluate.call_count, 1)
            d["close"][0] += 1
            P.cached_eval(d, 21, method=method)
            d["adj"][0] += 1
            P.cached_eval(d, 21, method=method)
            d["dates"][0] -= np.timedelta64(1, "D")
            P.cached_eval(d, 21, method=method)
            d["iv"][1][0] += 1
            P.cached_eval(d, 21, method=method)
            self.assertEqual(evaluate.call_count, 5)

    def test_local_replay_excludes_later_rows_and_live_evidence(self):
        for alias in ["adj", "adj_close", "Adj Close"]:
            d = F.parse_price_csv(QQQ.replace("adj", alias), "QQQ", as_of=PREV)
            with patch.object(P, "_band_record", side_effect=AssertionError("live evidence")):
                out = P.forecast(d, h=5)
            self.assertEqual((out["as_of"], out["price"]), (PREV, 486.75))
            self.assertIn("Local daily CSV", out["source"])
            self.assertIn("excluded 1", " ".join(out["warnings"]))
            self.assertIsNone(out["tested_band_record"])
        stale = F.parse_price_csv(QQQ, "QQQ", as_of="2024-10-10")
        self.assertIn("STALE", " ".join(stale["warnings"]))

    def test_csv_fails_closed(self):
        for text in ["date,close\n2024-02-01,1", "date,close,adj,Adj Close\n2024-02-01,1,2,3",
                     "date,close,adj,ticker\n2024-01-01,1,2,SPY",
                     "date,close,adj\n2024-02-30,1,2", "date,close,adj\n2024-01-01,1,",
                     "date,close,adj\n2024-01-01,0,1", "date,close,adj\n2024-01-01,nan,1",
                     "date,close,adj\n2024-01-01,1,2\n2024-01-01,1,2", "date,close,adj\n2024-01-01,1,2,3"]:
            with self.subTest(text=text), self.assertRaises(core.MTError):
                F.parse_price_csv(text, "QQQ", as_of=LAST)
        with self.assertRaises(core.MTError):
            F.parse_price_csv(QQQ, "QQQ", as_of="2999-01-01")

    def test_app_forecast_exposes_original_capture_and_settled_close(self):
        from mt.app import server
        self.seed_cache(stamp(LAST, 12, 0))
        with patch.object(server, "_cache", {}), patch.object(core.time, "time", return_value=stamp(LAST, 17, 0)), \
                patch.object(core, "_fetch", side_effect=core.MTError("offline")):
            result = server.ep_forecast({"sym": "QQQ", "h": "21"})
        self.assertEqual(result["as_of"], PREV)
        self.assertEqual(result["retrieved_utc"], "2024-09-30T16:00:00Z")
        self.assertIn("STALE", result["warnings"][0])
        self.assertIn("Yahoo", result["source"])
        self.assertTrue(server.envelope(result)["stale"])

    def test_stale_or_replayed_data_cannot_enter_forward_ledger(self):
        d = F.parse_price_csv(QQQ, "QQQ", as_of=LAST)
        for series in (d, {**d, "meta": {}, "stale": True}, {**d, "meta": {}, "age_days": 7}):
            with self.assertRaisesRegex(core.MTError, "cannot log"):
                P.log_forecast(series)
        self.assertFalse((self.root / "forecast_ledger.jsonl").exists())

    def test_symbol_mismatch_rejected(self):
        with patch.object(core, "_fetch", return_value=json.dumps(self.j)), self.assertRaisesRegex(core.MTError, "different symbol"):
            P.load_series("SPY")

    def test_csv_cli_runs_on_real_spy_fixture(self):
        cmd = [sys.executable, "-B", "-m", "mt.forecast_data", str(FIX / "SPY.csv"),
               "--symbol", "SPY", "--as-of", "2023-10-31"]
        out = json.loads(subprocess.check_output(cmd, cwd=FIX.parents[2], text=True))
        self.assertEqual((out["as_of"], out["price"]), ("2023-10-31", 418.2))
        self.assertFalse((self.root / "forecast_ledger.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
