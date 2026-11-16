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


def _slope(x: np.ndarray, r: np.ndarray, w: np.ndarray) -> float:
    """Possession-weighted least-squares slope of residual r on x."""
    xm, rm = np.average(x, weights=w), np.average(r, weights=w)
    return float(np.average((x - xm) * (r - rm), weights=w) / np.average((x - xm) ** 2, weights=w))


def fit_correction(pred: pd.DataFrame) -> dict[str, float]:
    """Per-non-shooter correction on each target, from out-of-season predictions.

    Only the non-shooter cost is learned from real lineups. Other construction effects
    (no big, two bigs) also show residuals, but those come from selection: coaches only
    keep playing an unusual lineup that works, so the ones with enough possessions to
    measure did unusually well, and learning from them would reward every hypothetical
    lineup of that shape. The non-shooter estimate has the same bias in the safe
    direction (it understates the cost), so it is applied as a conservative correction.
    """
    from rosterfit.models.lineup_model import CORRECTION_CAP

    x = pred["non_shooters"].clip(upper=CORRECTION_CAP).to_numpy(dtype=float)
    w = pred["poss"].to_numpy(dtype=float)
    return {"off_rtg_rel": _slope(x, (pred["off_rel"] - pred["pred_off"]).to_numpy(), w),
            "def_rtg_rel": _slope(x, (pred["def_rel"] - pred["pred_def"]).to_numpy(), w)}


def apply_correction(pred: pd.DataFrame, correction: dict[str, float]) -> pd.DataFrame:
    from rosterfit.models.lineup_model import CORRECTION_CAP, CORRECTION_PIVOT

    out = pred.copy()
    x = out["non_shooters"].clip(upper=CORRECTION_CAP) - CORRECTION_PIVOT
    out["pred_off"] = out["pred_off"] + correction.get("off_rtg_rel", 0.0) * x
    out["pred_def"] = out["pred_def"] + correction.get("def_rtg_rel", 0.0) * x
    out["pred_net"] = out["pred_off"] - out["pred_def"]
    return out


def validate_and_correct(features: list[str], blend: dict[str, float], train_df: pd.DataFrame,
                         min_poss: int = 300) -> tuple[dict[str, float], dict[str, float]]:
    """Fit the non-shooter correction on all real lineups, and score it honestly: every
    season's lineups are corrected with slopes fitted on the other seasons only."""
    from rosterfit.ingest.nba_lineups import lineups as fetch_lineups

    seasons = list(range(config.FIRST_SEASON + 1, config.LAST_FULL_SEASON + 1))
    raw = fetch_lineups(seasons, min_poss=min_poss)
    if raw.empty:
        raise RuntimeError("no real lineup data available")
    pred = leave_season_out_predictions(train_df, lineup_frame(raw), features, blend)
    correction = fit_correction(pred)

    held = []
    for idx in pred.groupby("season").groups.values():
        held.append(apply_correction(pred.loc[idx], fit_correction(pred.drop(index=idx))))
    corrected = pd.concat(held)

    metrics = {"lineup_n": float(len(pred)), "lineup_possessions": float(pred["poss"].sum()),
               "lineup_corr_talent": overall(pred)["corr_baseline"],
               "lineup_corr_model_uncorrected": overall(pred)["corr_model"],
               "lineup_corr_model": overall(corrected)["corr_model"],
               "lineup_correction_net_per_non_shooter": correction["off_rtg_rel"] - correction["def_rtg_rel"]}
    for label, frame in (("uncorrected", pred), ("corrected", corrected)):
        s = summarise(frame, "non_shooters")
        for r in s.itertuples():
            if r.non_shooters <= 3:
                metrics[f"lineup_bias_{int(r.non_shooters)}_non_shooters_{label}"] = float(r.model_bias)
    return correction, metrics
