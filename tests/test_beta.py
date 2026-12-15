"""Unit tests for the beta engine that need no network or HTV export."""
import numpy as np
import pandas as pd

from praevisa.beta import evaluate, outcome, scorecard, swing


def _mep(n_for=400, n_against=320):
    g = ["A"] * n_for + ["B"] * n_against
    return pd.DataFrame({"group_code": g, "national_party_id": range(len(g)),
                         "turnout": 1.0, "p_defect": 0.0, "abst_share": 0.0,
                         "deleg_bloc_rate": 0.0})


def test_simulate_loyal_majority_adopts():
    r = outcome.simulate({"A": "FOR", "B": "AGAINST"}, _mep(), n_sims=200)
    assert r["p_adopted"] == 1 - outcome.P_FLOOR
    assert round(r["for"]) == 400 and round(r["against"]) == 320


def test_simulate_absolute_majority():
    m = _mep(350, 370)
    r = outcome.simulate({"A": "FOR", "B": "ABSTENTION"}, m,
                         "MAJORITY_OF_COMPONENT_MEMBERS", n_sims=100)
    assert r["p_adopted"] == outcome.P_FLOOR   # 350 For < 361 required


def test_probs_rows_sum_to_one():
    line = np.array(["FOR", "AGAINST", "ABSTENTION"], dtype=object)
    P = evaluate._probs(line, np.array([.1, .2, .3]), np.array([.5, .5, .5]))
    assert np.allclose(P.sum(1), 1, atol=1e-3)
    assert np.isclose(P[0, 0], 0.9) and np.isclose(P[1, 1], 0.8)


def test_auc():
    assert swing._auc(np.array([.9, .8, .1, .2]), np.array([1, 1, 0, 0])) == 1.0


def test_logistic_recovers_sign():
    rng = np.random.default_rng(0)
    x = rng.normal(size=5000)
    y = (rng.random(5000) < 1 / (1 + np.exp(-(2 * x - 1)))).astype(float)
    w = swing.fit_logistic(np.column_stack([np.ones_like(x), x]), y, l2=0.01)
    assert 1.7 < w[1] < 2.3 and -1.3 < w[0] < -0.7
