"""verify runs checks concurrently with a per-check budget: a hung source is a WARN, never a hang."""
import time

from mt import verify


def test_slow_check_times_out_as_warn_and_others_still_report():
    def fast():
        return {"status": "PASS", "detail": "ok"}

    def slow():
        time.sleep(5)
        return {"status": "PASS", "detail": "late"}
    seen = []
    t0 = time.time()
    res = verify.run_checks([("fast", fast), ("slow", slow)], budget=0.5, progress=seen.append)
    assert time.time() - t0 < 3
    assert [r["status"] for r in res] == ["PASS", "WARN"] and "timed out" in res[1]["detail"]
    assert len(seen) == 2 and "slow" in seen[1]
