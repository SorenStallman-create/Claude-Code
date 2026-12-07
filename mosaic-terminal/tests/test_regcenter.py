"""tools/regcenter/run.py: offline tests on synthetic data (no network, no real ledger)."""
import importlib.util
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from mt import predict as P

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("regcenter_run", ROOT / "tools" / "regcenter" / "run.py")
RC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RC)


def bdays(n, start="2002-01-07"):
    d = np.arange(np.datetime64(start), np.datetime64(start) + np.timedelta64(int(n * 1.5) + 10, "D"))
    return np.array([x for x in d if x.astype("datetime64[D]").astype(object).weekday() < 5])[:n]


def series(n, seed, sym="SYN"):
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, 0.01, n)
    return P.make_series(bdays(n), 100 * np.exp(np.cumsum(r)), symbol=sym)


# ---------------------------------------------------------------- integrity
def test_prereg_hash_matches_file():
    assert RC.verify_prereg() == RC.sha256_file(ROOT / "tools" / "regcenter" / "PREREG.md")


def test_prereg_tamper_is_refused(tmp_path):
    for f in ("PREREG.md", "PREREG.sha256"):
        shutil.copy(ROOT / "tools" / "regcenter" / f, tmp_path / f)
    (tmp_path / "PREREG.md").write_text((tmp_path / "PREREG.md").read_text() + "\nedited after the fact\n")
    with pytest.raises(SystemExit):
        RC.verify_prereg(tmp_path)


def test_reference_is_predict_method():
    assert RC.REF == P.METHOD == {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}


# ---------------------------------------------------------------- candidate
def test_delta_is_zero_when_regime_mean_equals_overall_mean():
    # three regimes (sig 1,2,3), each holding +1/-1 windows in equal numbers -> every regime mean is 0 = overall mean
    sw = np.tile([1.0, 2.0, 3.0], 100)
    Ys = np.tile([1.0, -1.0], 150)
    for sig_t in (1.0, 2.0, 3.0):
        delta, n_r = RC.regime_delta_arrays(Ys, sw, sig_t)
        assert n_r == 100 and abs(delta) < 1e-12


def test_delta_moves_toward_the_current_regime_mean_with_shrinkage():
    sw = np.tile([1.0, 2.0, 3.0], 100)
    Ys = np.where(sw == 3.0, 1.0, -0.5)          # high-vol windows are shifted up
    delta, n_r = RC.regime_delta_arrays(Ys, sw, 3.0)
    m_all = Ys.mean()
    w = n_r / (n_r + RC.K_SHRINK)
    assert delta == pytest.approx(w * (1.0 - m_all)) and delta > 0
    low_delta, _ = RC.regime_delta_arrays(Ys, sw, 1.0)
    assert low_delta < 0


def test_candidate_adds_one_constant_shift_to_all_levels():
    d = series(3000, 1)
    prep = P.fhs_prepare(d, 21, "blend")
    t = 2500
    ref, cand, delta = RC.cand_quantiles(prep, t, 21)
    assert np.allclose(ref, P.forecast_at(prep, t, 21, RC.REF)["qlog"])
    assert np.allclose(cand - ref, prep["sig"][t] * math.sqrt(21) * delta)


def test_no_lookahead_windows_after_t_minus_h_do_not_change_the_delta():
    d = series(3000, 3)
    prep = P.fhs_prepare(d, 21, "blend")
    t = 2400
    a = RC.regime_delta(prep, t, 21)[0]
    poisoned = dict(prep)
    Y = prep["Y"].copy()
    Y[t - 21 + 1:] = 1e6                          # windows not yet realized at t
    poisoned["Y"] = Y
    assert RC.regime_delta(poisoned, t, 21)[0] == pytest.approx(a)


def test_no_lookahead_future_prices_do_not_change_a_past_candidate():
    d = series(3000, 4)
    t = 2400
    a = RC.cand_quantiles(P.fhs_prepare(P.slice_series(d, t + 1), 21, "blend"), t, 21)[1]
    d2 = dict(d)
    d2["adj"], d2["close"] = d["adj"].copy(), d["close"].copy()
    d2["adj"][t + 1:] *= 3.0
    d2["close"][t + 1:] *= 3.0
    b = RC.cand_quantiles(P.fhs_prepare(d2, 21, "blend"), t, 21)[1]
    assert np.allclose(a, b)


def test_placebo_permutation_is_seeded_and_reproducible():
    sw = np.tile([1.0, 2.0, 3.0], 100)
    Ys = np.where(sw == 3.0, 1.0, -0.5)
    a = RC.regime_delta_arrays(Ys, sw, 3.0, np.random.default_rng(5))
    b = RC.regime_delta_arrays(Ys, sw, 3.0, np.random.default_rng(5))
    assert a == b


# ---------------------------------------------------------------- metrics and rule
def test_decide_requires_all_four_items():
    def blk(skill, t, c90r, c90c, placebo):
        return {"skill_pct": skill, "t": t, "c90_ref": c90r, "c90_cand": c90c, "placebo_skill_pct": placebo}
    ok = {"develop": blk(1.0, 0, 80, 80, 0), "unseen": blk(2.0, 2.5, 85, 86, 0.5)}
    assert RC.decide(ok)["verdict"] == "ADOPT"
    assert RC.decide({"develop": ok["develop"], "unseen": blk(2.0, 2.0, 85, 86, 0.5)})["verdict"] == "NO IMPROVEMENT"
    assert RC.decide({"develop": ok["develop"], "unseen": blk(2.0, 2.5, 89, 92.5, 0.5)})["verdict"] == "NO IMPROVEMENT"
    assert RC.decide({"develop": ok["develop"], "unseen": blk(2.0, 2.5, 85, 86, 1.5)})["verdict"] == "NO IMPROVEMENT"
    assert RC.decide({"develop": blk(-0.1, 0, 80, 80, 0), "unseen": ok["unseen"]})["verdict"] == "NO IMPROVEMENT"


def test_cut_and_split_by_month():
    months = [f"2020-{m:02d}" for m in range(1, 11)]
    assert RC.global_cut(months) == (6, "2020-07")
    assert RC.split_months(["2020-03", "2020-08", "2020-09"], "2020-07") == 1


def test_origin_metrics_columns_and_coverage():
    y = np.array([0.0, 2.0])
    Q = np.array([[-1, -0.5, 0, 0.5, 1.0], [-1, -0.5, 0, 0.5, 1.0]])
    M = RC.origin_metrics(y, Q, Q, Q)
    assert M.shape == (2, len(RC.COLS))
    assert M[0, RC.CI["c90r"]] == 1 and M[1, RC.CI["a95r"]] == 1 and M[0, RC.CI["c50c"]] == 1
    assert M[1, RC.CI["c90c"]] == 0 and M[0, RC.CI["b05c"]] == 0
