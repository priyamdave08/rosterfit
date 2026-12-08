"""Lineup efficiency model: predict offensive and defensive rating vs. league
average from the five players' *prior-season* profiles.

Training data
-------------
Public 5-man lineup data is paywalled, but a team-season is exactly the
minutes-weighted average of the lineups it played. So every team-season since
2011-12 becomes one training row: features = lineup_features(players, minutes
share), target = team ORtg / DRtg relative to league average that season.

Player features come from the PREVIOUS season, so the model is genuinely
predictive ("given what we know about these players, how will this group
perform?") rather than re-deriving a team's rating from its own box score.

Validation is leave-one-season-out (GroupKFold on season), so no season's
information leaks into its own prediction.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import lsq_linear
from sklearn.base import BaseEstimator, RegressorMixin, clone
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression, RidgeCV
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from rosterfit import config
from rosterfit.db.warehouse import query
from rosterfit.features.lineups import FEATURE_NAMES, lineup_features, sampled_lineup_features
from rosterfit.features.players import PROFILE_COLS, season_profiles
from rosterfit.models.registry import save, tracked_run

log = logging.getLogger("rosterfit.lineup")

TARGETS = ("off_rtg_rel", "def_rtg_rel")
# Lineup construction effects fitted on real five-man lineups
# (rosterfit.models.lineup_validation), applied on top of the team-season model:
# non-shooters beyond the first (one is the most common construction; capped at four,
# beyond which there are too few real lineups), two or more bigs, and no big.
CORRECTION_PIVOT = 1.0
CORRECTION_CAP = 4.0
CONSTRUCTION_TERMS = ("non_shooters", "two_big", "no_big")


def construction_terms(n_non_shooters, n_bigs) -> np.ndarray:
    """(n, 3) design matrix of the construction terms, zero for a lineup with one big
    and at most one non-shooter."""
    ns = np.clip(np.asarray(n_non_shooters, dtype=float), CORRECTION_PIVOT, CORRECTION_CAP) - CORRECTION_PIVOT
    bigs = np.asarray(n_bigs, dtype=float)
    return np.column_stack([ns, (bigs >= 1.5).astype(float), (bigs < 0.5).astype(float)])

# Signs the data cannot be trusted to learn on its own. Playing time is earned, so the
# non-shooters who log minutes in team-season data are the ones good enough to justify
# the spacing cost, and an unconstrained fit learns that more non-shooters (and fewer
# shooters) *help* an offense. Validated on real five-man lineups, that made the model
# over-rate lineups with two or three non-shooters by 2 to 4 points of net rating.
# +1: the target may only rise with the feature; -1: it may only fall.
SIGN_CONSTRAINTS: dict[str, dict[str, int]] = {
    "off_rtg_rel": {"n_shooters": 1, "spacing_index": 1, "shooter_talent": 1, "avg_fg3a_rate": 1,
                    "paint_clog": -1, "n_non_shooters": -1},
    "def_rtg_rel": {},
}


def signs_for(target: str, features: list[str]) -> tuple[int, ...]:
    rules = SIGN_CONSTRAINTS.get(target, {})
    return tuple(int(rules.get(f, 0)) for f in features)


class SignConstrainedRidge(RegressorMixin, BaseEstimator):
    """Ridge regression whose coefficients obey per-feature sign constraints.

    The penalty is chosen exactly as RidgeCV would choose it unconstrained; the fit is
    then the same penalised least squares solved with bounds on the constrained
    coefficients (``scipy.optimize.lsq_linear`` on the ridge-augmented system).
    """

    def __init__(self, signs: tuple[int, ...] = (), alphas: tuple[float, ...] = tuple(np.logspace(-1, 3, 30))):
        self.signs = signs
        self.alphas = alphas

    def fit(self, X, y):
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        self.alpha_ = float(RidgeCV(alphas=np.asarray(self.alphas)).fit(X, y).alpha_)
        xm, ym = X.mean(axis=0), y.mean()
        n_feat = X.shape[1]
        A = np.vstack([X - xm, np.sqrt(self.alpha_) * np.eye(n_feat)])
        b = np.concatenate([y - ym, np.zeros(n_feat)])
        signs = np.asarray(self.signs or (0,) * n_feat)
        lb = np.where(signs > 0, 0.0, -np.inf)
        ub = np.where(signs < 0, 0.0, np.inf)
        self.coef_ = lsq_linear(A, b, bounds=(lb, ub)).x
        self.intercept_ = float(ym - xm @ self.coef_)
        return self

    def predict(self, X):
        return np.asarray(X, dtype=float) @ self.coef_ + self.intercept_


def ridge_model(target: str, features: list[str]):
    return make_pipeline(StandardScaler(), SignConstrainedRidge(signs=signs_for(target, features)))


def gradient_booster(signs: tuple[int, ...] | None = None):
    """XGBoost when its native lib loads (Linux / brew libomp), else sklearn's HGB, with
    the same sign rules as monotonic constraints."""
    try:
        from xgboost import XGBRegressor

        extra = {"monotone_constraints": "(" + ",".join(map(str, signs)) + ")"} if signs and any(signs) else {}
        return XGBRegressor(n_estimators=400, max_depth=3, learning_rate=0.03, subsample=0.8,
                            colsample_bytree=0.7, min_child_weight=5, reg_lambda=5.0,
                            random_state=config.RANDOM_STATE, n_jobs=2, **extra)
    except Exception:  # noqa: BLE001 - xgboost raises XGBoostError if libomp is missing
        extra = {"monotonic_cst": list(signs)} if signs and any(signs) else {}
        return HistGradientBoostingRegressor(max_depth=3, learning_rate=0.04, max_iter=400,
                                             min_samples_leaf=12, l2_regularization=2.0,
                                             random_state=config.RANDOM_STATE, **extra)


def replacement_profile(profiles: pd.DataFrame) -> pd.Series:
    """Fallback for players with no prior NBA season: a typical end-of-bench player."""
    bench = profiles[(profiles["mp"] > 150) & (profiles["mp"] < 900)]
    return bench[PROFILE_COLS].median()


def build_training_set() -> pd.DataFrame:
    stints = query("SELECT season, team_id, player_id, mp, pos_num FROM mart_player_team_season WHERE mp > 0")
    teams = query("SELECT season, team_abbr, off_rtg_rel, def_rtg_rel, net_rtg FROM mart_team_season")
    rows = []
    rng = np.random.default_rng(config.RANDOM_STATE)
    for season in range(config.FIRST_SEASON + 1, config.LAST_FULL_SEASON + 1):
        prior = season_profiles(season - 1).set_index("player_id")
        repl = replacement_profile(prior.reset_index())
        cur = stints[stints["season"] == season]
        for team, g in cur.groupby("team_id"):
            prof = prior.reindex(g["player_id"])[PROFILE_COLS]
            missing = prof.isna().all(axis=1).to_numpy()
            prof = prof.fillna(repl)
            # Position is a current-season fact; take it from this season's stint.
            prof["pos_num"] = g["pos_num"].to_numpy()
            feats = sampled_lineup_features(prof.reset_index(drop=True), g["mp"].to_numpy(), rng=rng)
            feats["avg_bpm_minutes_weighted"] = lineup_features(prof.reset_index(drop=True),
                                                                g["mp"].to_numpy())["avg_bpm"]
            feats.update(season=season, team=team, new_player_share=float(
                np.sum(g["mp"].to_numpy() * missing) / g["mp"].sum()))
            rows.append(feats)
    df = pd.DataFrame(rows).merge(teams, left_on=["season", "team"], right_on=["season", "team_abbr"])
    return df.drop(columns="team_abbr")


@dataclass
class LineupModel:
    models: dict[str, object] = field(default_factory=dict)
    feature_names: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    blend: dict[str, float] = field(default_factory=dict)  # weight on the GBM per target
    background: pd.DataFrame | None = None
    # Construction effects in points per 100 on each target, {target: {term: coef}} over
    # CONSTRUCTION_TERMS, fitted on real five-man lineups (rosterfit.models.lineup_validation).
    # Empty when lineup data was unavailable at training time: no correction is applied.
    # Models saved before the bigs terms existed hold {target: non-shooter slope}.
    lineup_correction: dict[str, object] = field(default_factory=dict)

    def _correction_parts(self, X: pd.DataFrame, target: str) -> np.ndarray:
        """(n, 3) per-term correction for ``target``, in CONSTRUCTION_TERMS order."""
        c = (getattr(self, "lineup_correction", {}) or {}).get(target, 0.0)
        coefs = dict(c) if isinstance(c, dict) else {"non_shooters": float(c or 0.0)}
        if not any(coefs.values()) or "n_non_shooters" not in X:
            return np.zeros((len(X), len(CONSTRUCTION_TERMS)))
        bigs = X["n_bigs"] if "n_bigs" in X else np.ones(len(X))
        b = np.array([coefs.get(k, 0.0) for k in CONSTRUCTION_TERMS])
        return construction_terms(X["n_non_shooters"], bigs) * b

    def _correction(self, X: pd.DataFrame, target: str) -> np.ndarray:
        return self._correction_parts(X, target).sum(axis=1)

    def _predict_target(self, t: str, X: pd.DataFrame) -> np.ndarray:
        ridge, gbm = self.models[t]
        w = self.blend[t]
        return (1 - w) * ridge.predict(X) + w * gbm.predict(X)

    def predict_frame(self, X: pd.DataFrame) -> pd.DataFrame:
        X = X[self.feature_names]
        off = self._predict_target("off_rtg_rel", X) + self._correction(X, "off_rtg_rel")
        dfn = self._predict_target("def_rtg_rel", X) + self._correction(X, "def_rtg_rel")
        return pd.DataFrame({"off_rtg_rel": off, "def_rtg_rel": dfn, "net_rtg": off - dfn}, index=X.index)

    def predict_lineup(self, players: pd.DataFrame) -> dict[str, float]:
        f = lineup_features(players[PROFILE_COLS].reset_index(drop=True))
        X = pd.DataFrame([f])
        return {**self.predict_frame(X).iloc[0].to_dict(), "features": f}

    def explain(self, players: pd.DataFrame, top: int = 8) -> pd.DataFrame:
        """Ridge-component attribution of the net rating, per feature (exact for the
        linear part; it's what a coach can actually read)."""
        f = pd.DataFrame([lineup_features(players[PROFILE_COLS].reset_index(drop=True))])[self.feature_names]
        contrib = np.zeros(len(self.feature_names))
        for t, sign in (("off_rtg_rel", 1), ("def_rtg_rel", -1)):
            ridge = self.models[t][0]
            scaler, reg = ridge[0], ridge[-1]
            z = (f.to_numpy()[0] - scaler.mean_) / scaler.scale_
            contrib += sign * reg.coef_ * z
            # Each real-lineup correction is shown on the row it is about.
            parts = self._correction_parts(f, t)[0]
            for term, row in zip(CONSTRUCTION_TERMS, ("n_non_shooters", "n_bigs", "n_bigs"), strict=True):
                if row in self.feature_names:
                    contrib[self.feature_names.index(row)] += sign * parts[CONSTRUCTION_TERMS.index(term)]
        out = pd.DataFrame({"feature": self.feature_names, "value": f.iloc[0].to_numpy(),
                            "net_impact": contrib})
        return out.reindex(out["net_impact"].abs().sort_values(ascending=False).index).head(top)


def _cv_predictions(model, X, y, groups) -> np.ndarray:
    pred = np.zeros(len(y))
    for tr, te in GroupKFold(n_splits=min(10, len(np.unique(groups)))).split(X, y, groups):
        m = clone(model).fit(X.iloc[tr], y.iloc[tr])
        pred[te] = m.predict(X.iloc[te])
    return pred


def train(df: pd.DataFrame | None = None) -> LineupModel:
    df = build_training_set() if df is None else df
    df.to_parquet(config.PROCESSED_DIR / "lineup_training.parquet", index=False)
    feats = [c for c in FEATURE_NAMES if c in df.columns]
    X, groups = df[feats], df["season"]
    lm = LineupModel(feature_names=feats, background=X.sample(min(100, len(X)), random_state=0))

    with tracked_run("lineup_model") as log_run:
        metrics: dict[str, float] = {"n_team_seasons": len(df)}
        net_preds = {}
        for t in TARGETS:
            y = df[t]
            ridge_proto = ridge_model(t, feats)
            gbm_proto = gradient_booster(signs_for(t, feats))
            p_ridge = _cv_predictions(ridge_proto, X, y, groups)
            p_gbm = _cv_predictions(gbm_proto, X, y, groups)
            p_base = _cv_predictions(LinearRegression(), X[["avg_bpm"]], y, groups)
            # Choose blend weight on held-out predictions (grid search, 0 = pure ridge).
            grid = np.linspace(0, 1, 11)
            maes = [mean_absolute_error(y, (1 - w) * p_ridge + w * p_gbm) for w in grid]
            w = float(grid[int(np.argmin(maes))])
            lm.blend[t] = w
            blend_pred = (1 - w) * p_ridge + w * p_gbm
            net_preds[t] = (blend_pred, p_base)
            metrics.update({
                f"{t}_r2_blend": r2_score(y, blend_pred), f"{t}_mae_blend": mean_absolute_error(y, blend_pred),
                f"{t}_r2_ridge": r2_score(y, p_ridge), f"{t}_r2_gbm": r2_score(y, p_gbm),
                f"{t}_r2_bpm_baseline": r2_score(y, p_base), f"{t}_gbm_weight": w,
            })
            lm.models[t] = (clone(ridge_proto).fit(X, y), clone(gbm_proto).fit(X, y))

        net_true = df["off_rtg_rel"] - df["def_rtg_rel"]
        net_pred = net_preds["off_rtg_rel"][0] - net_preds["def_rtg_rel"][0]
        net_base = net_preds["off_rtg_rel"][1] - net_preds["def_rtg_rel"][1]
        metrics.update(net_r2=r2_score(net_true, net_pred), net_mae=mean_absolute_error(net_true, net_pred),
                       net_r2_bpm_baseline=r2_score(net_true, net_base),
                       net_mae_bpm_baseline=mean_absolute_error(net_true, net_base))
        # Real five-man lineups (optional: stats.nba.com is often unreachable from cloud hosts).
        try:
            from rosterfit.models.lineup_validation import validate_and_correct

            lm.lineup_correction, lineup_metrics = validate_and_correct(feats, lm.blend, df)
            metrics.update(lineup_metrics)
        except Exception as exc:  # noqa: BLE001 - network, missing nba_api, schema changes
            log.warning("real-lineup validation skipped, no construction correction applied: %s", exc)
        lm.metrics = metrics
        log_run(params={"features": len(feats), "gbm": type(gbm_proto).__name__,
                        "validation": "leave-season-out GroupKFold"}, metrics=metrics)
    log.info("lineup model: %s", {k: round(v, 3) for k, v in metrics.items()})
    save("lineup_model", lm)
    return lm
