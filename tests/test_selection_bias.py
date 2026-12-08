"""Guards for the selection-bias fixes in the lineup model (see lineup_model.SIGN_CONSTRAINTS
and lineup_validation): sign constraints hold, and the real-lineup construction correction
is centred, capped and recovers planted effects."""
import numpy as np
import pandas as pd
import pytest

from rosterfit.models.lineup_model import (
    CORRECTION_CAP,
    CORRECTION_PIVOT,
    LineupModel,
    SignConstrainedRidge,
    signs_for,
)
from rosterfit.models.lineup_validation import apply_correction, conservative, fit_correction


def test_sign_constraints_hold_when_the_data_point_the_other_way():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(400, 3))
    # Feature 0 truly *hurts* the target; the constraint says it may only help.
    y = -2.0 * X[:, 0] + 1.0 * X[:, 1] + rng.normal(scale=0.1, size=400)
    free = SignConstrainedRidge().fit(X, y)
    held = SignConstrainedRidge(signs=(1, 0, 0)).fit(X, y)
    assert free.coef_[0] < -1.5
    assert held.coef_[0] >= 0.0
    assert 0.5 < held.coef_[1] <= 1.05  # ridge shrinks it a little; the constraint must not distort it


def test_unconstrained_fit_matches_ridge():
    from sklearn.linear_model import Ridge

    rng = np.random.default_rng(1)
    X = rng.normal(size=(200, 4))
    y = X @ np.array([1.0, -0.5, 0.0, 2.0]) + rng.normal(size=200)
    m = SignConstrainedRidge().fit(X, y)
    ref = Ridge(alpha=m.alpha_).fit(X, y)
    np.testing.assert_allclose(m.coef_, ref.coef_, atol=1e-6)
    np.testing.assert_allclose(m.predict(X), ref.predict(X), atol=1e-6)


def test_offense_signs_cover_the_spacing_features():
    feats = ["n_shooters", "paint_clog", "avg_bpm"]
    assert signs_for("off_rtg_rel", feats) == (1, -1, 0)
    assert signs_for("def_rtg_rel", feats) == (0, 0, 0)


def test_correction_is_zero_at_the_pivot_and_capped():
    lm = LineupModel(lineup_correction={"off_rtg_rel": {"non_shooters": -1.0, "two_big": -0.8, "no_big": 0.6},
                                        "def_rtg_rel": {"non_shooters": 0.5}})
    X = pd.DataFrame({"n_non_shooters": [CORRECTION_PIVOT, 2.0, CORRECTION_CAP, CORRECTION_CAP + 1, 1.0, 1.0, 0.0],
                      "n_bigs": [1.0, 1.0, 1.0, 1.0, 2.0, 0.0, 1.0]})
    off = lm._correction(X, "off_rtg_rel")
    assert off[0] == 0.0 and off[6] == 0.0  # one big, at most one non-shooter: the reference lineup
    assert off[1] == pytest.approx(-1.0)
    assert off[2] == off[3]  # no extra penalty beyond the cap
    assert off[4] == pytest.approx(-0.8) and off[5] == pytest.approx(0.6)


def test_models_saved_before_the_bigs_terms_still_predict():
    legacy = LineupModel(lineup_correction={"off_rtg_rel": -1.0, "def_rtg_rel": 0.5})
    X = pd.DataFrame({"n_non_shooters": [3.0], "n_bigs": [2.0]})
    assert legacy._correction(X, "off_rtg_rel")[0] == pytest.approx(-2.0)  # non-shooters only
    lm = LineupModel()
    del lm.lineup_correction  # an older pickle has no such attribute
    assert not lm._correction(X, "off_rtg_rel").any()


def test_fit_correction_recovers_planted_construction_effects():
    rng = np.random.default_rng(2)
    n = 3000
    ns = rng.integers(0, 4, size=n).astype(float)
    bigs = rng.choice([0, 1, 2], size=n, p=[0.15, 0.75, 0.10]).astype(float)
    season = rng.integers(2015, 2020, size=n)
    pred = pd.DataFrame({"non_shooters": ns, "bigs": bigs, "season": season,
                         "poss": rng.integers(25, 900, size=n).astype(float), "pred_off": 0.0, "pred_def": 0.0})
    level = (season - 2017) * 0.5  # season-to-season level shifts must not leak into the effects
    extra = np.maximum(ns, 1) - 1
    pred["off_rel"] = -1.2 * extra - 0.9 * (bigs >= 2) + 0.7 * (bigs == 0) + level + rng.normal(scale=0.2, size=n)
    pred["def_rel"] = 0.6 * extra + 0.3 * (bigs >= 2) + level + rng.normal(scale=0.2, size=n)
    c = fit_correction(pred)
    assert c["off_rtg_rel"]["non_shooters"] == pytest.approx(-1.2, abs=0.05)
    assert c["off_rtg_rel"]["two_big"] == pytest.approx(-0.9, abs=0.05)
    assert c["off_rtg_rel"]["no_big"] == pytest.approx(0.7, abs=0.05)
    assert c["def_rtg_rel"]["two_big"] == pytest.approx(0.3, abs=0.05)
    fixed = apply_correction(pred.assign(pred_net=0.0), c)
    # Once corrected, the error no longer depends on how the lineup is built.
    again = fit_correction(fixed)
    assert all(abs(v) < 0.02 for t in again.values() for v in t.values())


def test_only_effects_that_lower_a_rating_are_applied():
    effects = {"off_rtg_rel": {"non_shooters": -0.7, "two_big": -1.2, "no_big": 1.1},
               "def_rtg_rel": {"non_shooters": 1.1, "two_big": -0.3, "no_big": -0.9}}
    kept = conservative(effects)
    assert kept["off_rtg_rel"] == {"non_shooters": -0.7, "two_big": -1.2, "no_big": 0.0}
    assert kept["def_rtg_rel"] == {"non_shooters": 1.1, "two_big": -0.3, "no_big": 0.0}
