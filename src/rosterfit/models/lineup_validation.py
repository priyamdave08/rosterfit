"""Validate the team-season lineup model on real five-man lineups.

The lineup model never sees a real lineup: it learns from team-seasons. This checks
whether it holds up on lineups that actually played (from stats.nba.com, via
``rosterfit.ingest.nba_lineups``), and in particular whether it is biased on unusual
constructions such as two-big lineups, where selection is strongest: coaches only
keep playing a clunky lineup when its players are good enough to justify it.

Every lineup in season ``s`` is predicted by a model refit without season ``s``,
because a lineup's possessions are part of its own team-season target. Player
profiles come from season ``s - 1``, exactly as in training. Lineup ratings are very
noisy (a 300-possession sample has a standard error of roughly 8 points of net
rating), so every summary is weighted by possessions and compared with a talent-only
baseline rather than read as an absolute accuracy.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from rosterfit import config
from rosterfit.db.warehouse import query
from rosterfit.features.lineups import (
    BIG_POS,
    NON_SHOOTER_3PAR,
    SHOOTER_3P,
    SHOOTER_3PA100,
    lineup_features_batch,
)
from rosterfit.features.players import PROFILE_COLS, season_profiles
from rosterfit.models.lineup_model import (
    TARGETS,
    gradient_booster,
    replacement_profile,
    ridge_model,
    signs_for,
)


def lineup_frame(lineups: pd.DataFrame) -> pd.DataFrame:
    """Attach prior-season features (and simple composition counts) to real lineups."""
    pos_now = query("SELECT season, team_id, player_id, pos_num FROM mart_player_team_season")
    frames = []
    for season, g in lineups.groupby("season"):
        prior = season_profiles(season - 1).set_index("player_id")
        repl = replacement_profile(prior.reset_index())
        pos = pos_now[pos_now["season"] == season].drop_duplicates("player_id").set_index("player_id")["pos_num"]
        P = np.empty((len(g), 5, len(PROFILE_COLS)))
        for i, ids in enumerate(g["player_ids"]):
            prof = prior.reindex(ids)[PROFILE_COLS].fillna(repl)
            prof["pos_num"] = pos.reindex(ids).fillna(prof["pos_num"]).to_numpy()
            P[i] = prof.to_numpy(dtype=float)
        X = lineup_features_batch(P, PROFILE_COLS)
        col = {c: P[:, :, PROFILE_COLS.index(c)] for c in ("pos_num", "fg3a_rate", "fg3a_per_poss", "fg3_pct_eb")}
        X["bigs"] = (col["pos_num"] >= BIG_POS).sum(axis=1)
        X["non_shooters"] = (col["fg3a_rate"] < NON_SHOOTER_3PAR).sum(axis=1)
        X["shooters"] = ((col["fg3a_per_poss"] >= SHOOTER_3PA100) & (col["fg3_pct_eb"] >= SHOOTER_3P)).sum(axis=1)
        frames.append(pd.concat([g.reset_index(drop=True), X], axis=1))
    out = pd.concat(frames, ignore_index=True)
    # Ratings relative to that season's league average, the scale the model predicts on.
    league = query("SELECT season, avg(off_rtg) AS lg FROM mart_team_season GROUP BY season")
    out = out.merge(league, on="season", how="left")
    out["off_rel"] = out["off_rtg"] - out["lg"]
    out["def_rel"] = out["def_rtg"] - out["lg"]
    return out


def leave_season_out_predictions(train_df: pd.DataFrame, lineups: pd.DataFrame, features: list[str],
                                 blend: dict[str, float]) -> pd.DataFrame:
    """Predicted net rating for each lineup from a model refit without its season, plus
    a talent-only (average BPM) baseline refit the same way."""
    out = lineups.copy()
    for c in ("pred_off", "pred_def", "pred_net", "base_net"):
        out[c] = np.nan
    for season, idx in out.groupby("season").groups.items():
        tr = train_df[train_df["season"] != season]
        Xl = out.loc[idx, features]
        parts = {}
        base = np.zeros(len(idx))
        for t, sign in zip(TARGETS, (1, -1), strict=True):
            w = blend[t]
            r = ridge_model(t, features).fit(tr[features], tr[t])
            m = gradient_booster(signs_for(t, features)).fit(tr[features], tr[t])
            b = LinearRegression().fit(tr[["avg_bpm"]], tr[t])
            parts[t] = (1 - w) * r.predict(Xl) + w * m.predict(Xl)
            base += sign * b.predict(out.loc[idx, ["avg_bpm"]])
        out.loc[idx, "pred_off"] = parts["off_rtg_rel"]
        out.loc[idx, "pred_def"] = parts["def_rtg_rel"]
        out.loc[idx, "pred_net"] = parts["off_rtg_rel"] - parts["def_rtg_rel"]
        out.loc[idx, "base_net"] = base
    return out


def _wcorr(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    cov = np.average((x - mx) * (y - my), weights=w)
    return float(cov / np.sqrt(np.average((x - mx) ** 2, weights=w) * np.average((y - my) ** 2, weights=w)))


def summarise(pred: pd.DataFrame, by: str = "bigs") -> pd.DataFrame:
    """Possession-weighted actual vs predicted net rating per group, with the bias of
    both the model and the talent-only baseline (negative bias = over-rated)."""
    rows = []
    for key, g in pred.groupby(by):
        w = g["poss"].to_numpy()
        actual = np.average(g["net_rtg"], weights=w)
        model = np.average(g["pred_net"], weights=w)
        base = np.average(g["base_net"], weights=w)
        rows.append({by: key, "lineups": len(g), "possessions": int(w.sum()), "actual_net": actual,
                     "model_net": model, "model_bias": actual - model, "baseline_net": base,
                     "baseline_bias": actual - base})
    return pd.DataFrame(rows)


def overall(pred: pd.DataFrame) -> dict[str, float]:
    w = pred["poss"].to_numpy()
    return {"lineups": len(pred), "possessions": int(w.sum()),
            "corr_model": _wcorr(pred["pred_net"].to_numpy(), pred["net_rtg"].to_numpy(), w),
            "corr_baseline": _wcorr(pred["base_net"].to_numpy(), pred["net_rtg"].to_numpy(), w)}


def run(min_poss: int = 300, seasons: list[int] | None = None) -> tuple[pd.DataFrame, dict]:
    from rosterfit.ingest.nba_lineups import lineups as fetch_lineups
    from rosterfit.models.registry import load

    lm = load("lineup_model")
    seasons = seasons or list(range(config.FIRST_SEASON + 1, config.LAST_FULL_SEASON + 1))
    raw = fetch_lineups(seasons, min_poss=min_poss)
    frame = lineup_frame(raw)
    train_df = pd.read_parquet(config.PROCESSED_DIR / "lineup_training.parquet")
    pred = leave_season_out_predictions(train_df, frame, lm.feature_names, lm.blend)
    return pred, overall(pred)


def _terms(pred: pd.DataFrame) -> np.ndarray:
    from rosterfit.models.lineup_model import construction_terms

    return construction_terms(pred["non_shooters"], pred["bigs"])


def fit_correction(pred: pd.DataFrame) -> dict[str, dict[str, float]]:
    """Construction effects on each target, from out-of-season predictions.

    A possession-weighted regression of the model's error on the construction terms
    (extra non-shooters, two or more bigs, no big), with a fixed effect per season to
    absorb level differences. It should be fitted on every lineup that got real minutes,
    not only long-running ones: coaches keep an unusual lineup only when it works, so
    among lineups with 300+ possessions two-big units *beat* the model, while across
    every two-big lineup that was tried, including the ones that were dropped, they
    fall short of it.
    """
    from rosterfit.models.lineup_model import CONSTRUCTION_TERMS

    T = _terms(pred)
    seasons = pd.get_dummies(pred["season"].astype(int), drop_first=True).to_numpy(dtype=float)
    X = np.column_stack([np.ones(len(pred)), T, seasons])
    w = np.sqrt(pred["poss"].to_numpy(dtype=float))
    out = {}
    for target, actual, predicted in (("off_rtg_rel", "off_rel", "pred_off"), ("def_rtg_rel", "def_rel", "pred_def")):
        r = (pred[actual] - pred[predicted]).to_numpy(dtype=float)
        b = np.linalg.lstsq(X * w[:, None], r * w, rcond=None)[0]
        # A construction no real lineup in this sample had cannot be estimated.
        present = T.any(axis=0)
        out[target] = {k: float(b[1 + i]) if present[i] else 0.0 for i, k in enumerate(CONSTRUCTION_TERMS)}
    return out


def apply_correction(pred: pd.DataFrame, correction: dict[str, dict[str, float]]) -> pd.DataFrame:
    from rosterfit.models.lineup_model import CONSTRUCTION_TERMS

    out = pred.copy()
    T = _terms(out)
    for target, col in (("off_rtg_rel", "pred_off"), ("def_rtg_rel", "pred_def")):
        c = correction.get(target, {})
        out[col] = out[col] + T @ np.array([c.get(k, 0.0) for k in CONSTRUCTION_TERMS])
    out["pred_net"] = out["pred_off"] - out["pred_def"]
    return out


def _net(correction: dict[str, dict[str, float]], term: str) -> float:
    return correction["off_rtg_rel"][term] - correction["def_rtg_rel"][term]


def conservative(effects: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    """Keep only the construction effects that lower a lineup's net rating.

    Coaches choose which lineups to play and when (a small-ball unit against a bench,
    two bigs against a big opponent), so the results of any construction that gets
    minutes flatter it. A measured shortfall is therefore a floor on the true cost and
    safe to apply, but a measured surplus (no-big units beat the model by about two
    points) may be that selection, and applying it would push untried units to the top.
    """
    keep = {k for k in effects["off_rtg_rel"] if _net(effects, k) < 0}
    return {t: {k: (v if k in keep else 0.0) for k, v in c.items()} for t, c in effects.items()}


def validate_and_correct(features: list[str], blend: dict[str, float], train_df: pd.DataFrame,
                         min_poss: int = 300, fit_min_poss: int = 25,
                         ) -> tuple[dict[str, dict[str, float]], dict[str, float]]:
    """Fit the construction correction on every real lineup with ``fit_min_poss`` or more
    possessions, and score it honestly: every season's lineups are corrected with effects
    fitted on the other seasons only. Accuracy is reported on lineups with ``min_poss``
    or more possessions, whose results are reliable enough to read one by one."""
    from rosterfit.ingest.nba_lineups import lineups as fetch_lineups

    seasons = list(range(config.FIRST_SEASON + 1, config.LAST_FULL_SEASON + 1))
    raw = fetch_lineups(seasons, min_poss=fit_min_poss)
    if raw.empty:
        raise RuntimeError("no real lineup data available")
    pred = leave_season_out_predictions(train_df, lineup_frame(raw), features, blend)
    effects = fit_correction(pred)
    correction = conservative(effects)

    held = []
    for idx in pred.groupby("season").groups.values():
        held.append(apply_correction(pred.loc[idx], conservative(fit_correction(pred.drop(index=idx)))))
    corrected = pd.concat(held).loc[pred.index]

    long = pred["poss"] >= min_poss
    metrics = {"lineup_n": float(long.sum()), "lineup_possessions": float(pred.loc[long, "poss"].sum()),
               "lineup_n_fit": float(len(pred)), "lineup_possessions_fit": float(pred["poss"].sum()),
               "lineup_corr_talent": overall(pred[long])["corr_baseline"],
               "lineup_corr_model_uncorrected": overall(pred[long])["corr_model"],
               "lineup_corr_model": overall(corrected[long])["corr_model"],
               "lineup_correction_net_per_non_shooter": _net(correction, "non_shooters"),
               "lineup_correction_net_two_big": _net(correction, "two_big"),
               "lineup_correction_net_no_big": _net(correction, "no_big"),
               "lineup_effect_net_no_big": _net(effects, "no_big")}
    for label, frame in (("uncorrected", pred), ("corrected", corrected)):
        for r in summarise(frame, "non_shooters").itertuples():
            if r.non_shooters <= 3:
                metrics[f"lineup_bias_{int(r.non_shooters)}_non_shooters_{label}"] = float(r.model_bias)
        for r in summarise(frame.assign(big_group=frame["bigs"].clip(upper=2)), "big_group").itertuples():
            metrics[f"lineup_bias_{int(r.big_group)}_bigs_{label}"] = float(r.model_bias)
    return correction, metrics
