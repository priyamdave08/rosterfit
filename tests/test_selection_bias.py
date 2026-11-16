"""Guards for the selection-bias fixes in the lineup model (see lineup_model.SIGN_CONSTRAINTS
and lineup_validation): sign constraints hold, the real-lineup correction is centred and
capped, and rarely played constructions are flagged."""
import numpy as np
import pandas as pd
import pytest

from rosterfit.features.lineups import BIG_POS, NON_SHOOTER_3PAR, rare_construction
from rosterfit.models.lineup_model import (
    CORRECTION_CAP,
    CORRECTION_PIVOT,
    LineupModel,
    SignConstrainedRidge,
    signs_for,
)
from rosterfit.models.lineup_validation import apply_correction, fit_correction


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
    lm = LineupModel(lineup_correction={"off_rtg_rel": -1.0, "def_rtg_rel": 0.5})
    X = pd.DataFrame({"n_non_shooters": [CORRECTION_PIVOT, 2.0, CORRECTION_CAP, CORRECTION_CAP + 1]})
    off = lm._correction(X, "off_rtg_rel")
    assert off[0] == 0.0
    assert off[1] == pytest.approx(-1.0)
    assert off[2] == off[3]  # no extra penalty beyond the cap


def test_models_saved_before_the_fix_still_predict_without_a_correction():
    lm = LineupModel()
    del lm.lineup_correction  # an older pickle has no such attribute
    assert not lm._correction(pd.DataFrame({"n_non_shooters": [3.0]}), "off_rtg_rel").any()


def test_fit_correction_recovers_a_planted_non_shooter_cost():
    rng = np.random.default_rng(2)
    n = 600
    ns = rng.integers(0, 4, size=n).astype(float)
    pred = pd.DataFrame({"non_shooters": ns, "poss": rng.integers(300, 900, size=n).astype(float),
                         "pred_off": 0.0, "pred_def": 0.0})
    pred["off_rel"] = -1.2 * ns + rng.normal(scale=0.2, size=n)
    pred["def_rel"] = 0.6 * ns + rng.normal(scale=0.2, size=n)
    c = fit_correction(pred)
    assert c["off_rtg_rel"] == pytest.approx(-1.2, abs=0.1)
    assert c["def_rtg_rel"] == pytest.approx(0.6, abs=0.1)
    fixed = apply_correction(pred.assign(pred_net=0.0), c)
    # Once corrected, the error no longer trends with the number of non-shooters.
    again = fit_correction(fixed)
    assert abs(again["off_rtg_rel"]) < 0.05 and abs(again["def_rtg_rel"]) < 0.05


@pytest.mark.parametrize("pos,fg3a_rate,expected", [
    ([1, 2, 3, 3.5, 5], [0.4, 0.4, 0.4, 0.3, 0.05], None),
    ([1, 2, 3, 3.5, 4.0], [0.4, 0.4, 0.4, 0.3, 0.05], "no big"),
    ([1, 2, 3, 4.5, 5], [0.4, 0.4, 0.4, 0.05, 0.05], "2 bigs"),
    ([1, 2, 3, 3.5, 5], [0.1, 0.1, 0.1, 0.3, 0.05], "4 non-shooters"),
])
def test_rare_construction(pos, fg3a_rate, expected):
    assert BIG_POS <= 5 and NON_SHOOTER_3PAR == 0.15
    assert rare_construction(np.array(pos), np.array(fg3a_rate)) == expected
