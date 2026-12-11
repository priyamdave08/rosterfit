"""Contract value: what a player is projected to be worth, year by year, against what he is paid.

Method
------
1. Wins above replacement per season = 2.7 x (BPM + 2) x minutes / 3936, the
   Basketball-Reference VORP-to-wins conversion (a replacement player is a -2.0 BPM).
2. BPM projection: the last three full seasons and this one, weighted 3/4/5/6 per minute
   from oldest to newest, plus 1,500 minutes at league average (0.0) so small samples
   regress. Backtested on 2021-26, it cuts the error of "next season = last season" by
   about 15% (see ``backtest_bpm``). Players with no NBA minutes keep their college
   translation.
   BPM then ages along a curve estimated from this data: the minutes-weighted change in
   BPM from one season to the next at each age, forced to fall (or stay level) with age.
3. Minutes: this season uses his blended recent playing time; later seasons average that
   with his typical workload (median of the last three full seasons), so one injured year
   does not erase a healthy player's future.
4. Price of a win: league payroll above the minimum salary divided by the wins it buys
   (rostered players' projected wins). This is what teams actually pay per win today; it
   rises with the cap each season.
5. Surplus = value - salary each season, with options handled as the holder would use
   them: a player opts out when he is worth more than his salary, a team declines when he
   is worth less. This season counts only the share still to be played.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

from rosterfit.engine import cap

WINS_PER_VORP = 2.7
REPLACEMENT_BPM = -2.0
TEAM_MINUTES = 48 * 82          # one player-share of a season's minutes
CAP_GROWTH = 0.07               # assumed yearly cap growth (last two seasons: +10.0%, +6.7%)
MAX_MINUTES = 3000.0
SEASON_WEIGHTS = (5, 4, 3)      # last full season, the one before, the one before that
CURRENT_WEIGHT = 6              # the in-progress season, per minute
PRIOR_MINUTES = 1500.0
PRIOR_BPM = 0.0
MIN_AGE, MAX_AGE = 19, 38


def aging_curve(seasons: pd.DataFrame, min_minutes: float = 300) -> pd.Series:
    """Expected BPM change from age a to a+1, indexed by age.

    ``seasons``: player_id, season, age, mp, bpm (one row per player-season). Pairs of
    consecutive seasons with ``min_minutes`` in both are weighted by the harmonic mean of
    the two minute totals.
    """
    s = seasons[["player_id", "season", "age", "mp", "bpm"]].dropna()
    nxt = s.assign(season=s["season"] - 1)
    pairs = s.merge(nxt, on=["player_id", "season"], suffixes=("", "_next"))
    pairs = pairs[(pairs["mp"] >= min_minutes) & (pairs["mp_next"] >= min_minutes)]
    if pairs.empty:
        return pd.Series(0.0, index=range(MIN_AGE, MAX_AGE + 1))
    w = 2 / (1 / pairs["mp"] + 1 / pairs["mp_next"])
    age = pairs["age"].clip(MIN_AGE, MAX_AGE).to_numpy(dtype=float)
    iso = IsotonicRegression(increasing=False, out_of_bounds="clip").fit(age, (pairs["bpm_next"] - pairs["bpm"]).to_numpy(), sample_weight=w)
    ages = np.arange(MIN_AGE, MAX_AGE + 1)
    return pd.Series(iso.predict(ages), index=ages)


def project_bpm(seasons: pd.DataFrame, last_full: int, current: int | None = None) -> pd.DataFrame:
    """Weighted, regressed BPM for every player with NBA minutes in the window.

    Returns player_id-indexed ``bpm`` and ``age`` (his age in the last season he played).
    ``current`` adds the in-progress season at ``CURRENT_WEIGHT``.
    """
    w = {last_full - k: wt for k, wt in enumerate(SEASON_WEIGHTS)}
    if current is not None:
        w[current] = CURRENT_WEIGHT
    win = seasons[seasons["season"].isin(w)].dropna(subset=["bpm", "mp"])
    if win.empty:
        return pd.DataFrame(columns=["bpm", "age"])
    wm = win["season"].map(w) * win["mp"]
    g = pd.DataFrame({"num": wm * win["bpm"], "den": wm, "player_id": win["player_id"]}).groupby("player_id").sum()
    out = pd.DataFrame({"bpm": (g["num"] + PRIOR_MINUTES * PRIOR_BPM) / (g["den"] + PRIOR_MINUTES)})
    full = win[win["season"] <= last_full].sort_values("season")
    out["age"] = full.groupby("player_id")["age"].last().reindex(out.index)
    return out


def backtest_bpm(seasons: pd.DataFrame, targets: range, curve: pd.Series, min_minutes: float = 500) -> dict:
    """Minutes-weighted mean absolute error predicting each target season's BPM, by method."""
    rows = []
    for S in targets:
        actual = seasons[(seasons["season"] == S) & (seasons["mp"] >= min_minutes)].set_index("player_id")
        prev = seasons[seasons["season"] == S - 1].set_index("player_id")
        proj = project_bpm(seasons[seasons["season"] < S], S - 1).reindex(actual.index)
        aged = proj["bpm"] + curve.reindex(proj["age"].clip(MIN_AGE, MAX_AGE).round().fillna(26).astype(int)).to_numpy()
        last = prev["bpm"].reindex(actual.index)
        ok = aged.notna() & last.notna()
        a = actual[ok]

        def mae(x, a=a, ok=ok):
            return float(np.average(np.abs(x[ok] - a["bpm"]), weights=a["mp"]))
        rows.append({"season": S, "n": int(ok.sum()), "last_season": mae(last), "projection": mae(aged)})
    df = pd.DataFrame(rows)
    return {"seasons": f"{targets.start}-{targets.stop - 1}", "n": int(df["n"].sum()),
            "mae_last_season": float(df["last_season"].mean()), "mae_projection": float(df["projection"].mean()),
            "by_season": df.to_dict(orient="records")}


def wins(bpm: np.ndarray | float, minutes: np.ndarray | float) -> np.ndarray:
    return WINS_PER_VORP * (np.asarray(bpm) - REPLACEMENT_BPM) * np.asarray(minutes) / TEAM_MINUTES


def project_minutes(players: pd.DataFrame, games_share: float) -> pd.Series:
    """This season's minutes: last full season and the current pace, recent minutes weighted 1.5x.

    ``games_share`` is the share of this season already in the stats (games played / 82).
    """
    mp_now = players["mp_current"].fillna(0)
    mp_last = (players["mp"].fillna(0) - mp_now).clip(lower=0)
    has_last = (mp_last > 0).astype(float)
    denom = has_last + 1.5 * max(games_share, 1e-3)
    proj = ((has_last * mp_last + 1.5 * mp_now) / denom).clip(upper=MAX_MINUTES)
    proj[players["source"] == "college"] = 900.0      # rookies credited a bench role, as in the lineup pool
    proj[players["source"] == "replacement"] = 0.0
    return proj


def price_per_win(salaries: pd.Series, proj_wins: pd.Series, minimum: float) -> float:
    """League payroll above the minimum per projected win above replacement."""
    joined = pd.concat([salaries.rename("s"), proj_wins.rename("w")], axis=1, join="inner").dropna()
    spend = (joined["s"] - minimum).clip(lower=0).sum()
    bought = joined["w"].clip(lower=0).sum()
    return float(spend / bought) if bought > 0 else float("nan")


def _age_step(curve: pd.Series, age: np.ndarray) -> np.ndarray:
    return curve.reindex(np.clip(np.round(age), MIN_AGE, MAX_AGE).astype(int)).to_numpy()


def project_years(players: pd.DataFrame, history: pd.DataFrame, curve: pd.Series, usual_minutes: pd.Series,
                  games_share: float, years: int = 6) -> pd.DataFrame:
    """Long table: one row per player per season (t = 0 is this season) with projected BPM, minutes, wins.

    ``history`` is ``project_bpm`` output (BPM and age as of the last full season). Players
    missing from it (no NBA minutes yet) start from their profile BPM at their current age.
    """
    now = project_minutes(players, games_share)
    usual = usual_minutes.reindex(players.index)
    later = np.where(usual.notna(), 0.5 * now + 0.5 * usual.clip(upper=MAX_MINUTES).fillna(0), now)
    hist = history.reindex(players.index)
    current_age = players["bio_age"].fillna(players["age"]).fillna(26).to_numpy(dtype=float)
    seen = hist["bpm"].notna().to_numpy()
    # Seen players age one step from last season into this one; rookies start where they are.
    last_age = np.where(seen & hist["age"].notna(), hist["age"].fillna(0), current_age)
    bpm = np.where(seen, hist["bpm"].fillna(0) + np.where(seen, _age_step(curve, last_age), 0.0),
                   players["bpm"].fillna(REPLACEMENT_BPM).to_numpy(dtype=float))
    age0 = np.where(seen, last_age + 1, current_age)
    rows = []
    for t in range(years):
        age = age0 + t
        mins = now.to_numpy() if t == 0 else later
        rows.append(pd.DataFrame({"player_id": players.index, "t": t, "age": age, "bpm": bpm.copy(),
                                  "minutes": mins, "wins": wins(bpm, mins)}))
        bpm = bpm + _age_step(curve, age)
    return pd.concat(rows, ignore_index=True)


def contract_value(proj: pd.DataFrame, contracts: pd.DataFrame, per_win: float,
                   remaining: float = 1.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Join projections to contracts; return (per-season detail, per-player summary).

    ``contracts`` is indexed by player_id with salary_y1..y6 and option_y1..y6, y1 = this season.
    Summary money is what remains: this season counts only its unplayed share, ``remaining``.
    """
    by_player = {pid: g.set_index("t") for pid, g in proj.groupby("player_id")}
    detail = []
    for pid, c in contracts.iterrows():
        p = by_player.get(pid)
        for t in range(6):
            sal = c.get(f"salary_y{t + 1}")
            if sal is None or pd.isna(sal):
                break
            have = p is not None and t in p.index
            w = float(p.at[t, "wins"]) if have else 0.0
            share = remaining if t == 0 else 1.0
            value = max(w, 0.0) * per_win * (1 + CAP_GROWTH) ** t
            option = c.get(f"option_y{t + 1}") if t else None   # this season's option is already decided
            raw = value - sal
            surplus = min(raw, 0.0) if option == "player" else max(raw, 0.0) if option == "team" else raw
            detail.append({"player_id": pid, "t": t, "season": cap.SEASON + t, "salary": sal, "option": option,
                           "age": float(p.at[t, "age"]) if have else None, "wins": w, "value": value,
                           "share": share, "surplus": surplus * share})
    detail = pd.DataFrame(detail)
    if detail.empty:
        return detail, pd.DataFrame()
    detail["salary_left"] = detail["salary"] * detail["share"]
    detail["value_left"] = detail["value"] * detail["share"]
    now = detail[detail["t"] == 0].set_index("player_id")
    g = detail.groupby("player_id")
    summary = pd.DataFrame({"years": g["t"].max() + 1, "salary_now": now["salary"], "value_now": now["value"],
                            "wins_now": now["wins"], "salary_left": g["salary_left"].sum(),
                            "value_left": g["value_left"].sum(), "surplus": g["surplus"].sum()})
    return detail, summary


def remaining_share(today, start, end) -> float:
    """Share of the regular season (start..end dates) still to come on ``today``."""
    total = (end - start).days
    return float(np.clip((end - today).days / total, 0.0, 1.0))


def fair_salary(wins_now: float, per_win: float, minimum: float) -> float:
    """One-season price for a free agent: his projected wins at today's market rate."""
    return float(np.clip(max(wins_now, 0.0) * per_win, minimum, 0.30 * cap.CAP))
