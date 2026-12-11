"""Team books: contracts, payrolls and contract value, assembled once per context build.

Everything date-dependent (how much of this season is left to pay, who is still
trade-restricted) is applied at request time, so a cached context does not go stale.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from rosterfit import config
from rosterfit.db.warehouse import query
from rosterfit.engine import cap, value

log = logging.getLogger("rosterfit.books")


@dataclass
class Books:
    contracts: pd.DataFrame      # live and two-way contracts, indexed by player_id
    teams: pd.DataFrame          # per team: payroll, dead money, standard roster count
    projections: pd.DataFrame    # value.project_years output for every player
    curve: pd.Series             # BPM aging curve
    per_win: float               # market price of a win above replacement, this season
    minimum: float               # lowest salary on a standard contract
    games_share: float           # share of this season already in the stats
    backtest: dict | None = None  # BPM projection vs "same as last season", held-out seasons

    # ------------------------------------------------------------------ lookups
    def salary(self, pid: str) -> float:
        """This season's cap figure (two-way and unsigned players count as 0)."""
        if pid in self.contracts.index and self.contracts.at[pid, "kind"] == "active":
            v = self.contracts.at[pid, "salary_y1"]
            return float(v) if pd.notna(v) else 0.0
        return 0.0

    def team_of(self, pid: str) -> str | None:
        return self.contracts.at[pid, "team_abbr"] if pid in self.contracts.index else None

    def payroll(self, team: str) -> float:
        return float(self.teams.at[team, "payroll"]) if team in self.teams.index else 0.0

    def roster_count(self, team: str) -> int:
        return int(self.teams.at[team, "roster"]) if team in self.teams.index else 0

    def wins_now(self, pid: str) -> float:
        p = self.projections
        hit = p[(p["player_id"] == pid) & (p["t"] == 0)]
        return float(hit["wins"].iloc[0]) if len(hit) else 0.0

    def restricted_until(self, pid: str, today: date) -> date | None:
        if pid not in self.contracts.index:
            return None
        d = self.contracts.at[pid, "trade_eligible"]
        if d is None or pd.isna(d):
            return None
        d = pd.Timestamp(d).date()
        return d if d > today else None

    def value(self, pids: list[str], today: date) -> tuple[pd.DataFrame, pd.DataFrame]:
        """(per-season detail, summary) for the players among ``pids`` who hold a contract."""
        live = self.contracts[(self.contracts["kind"] == "active") & self.contracts.index.isin(pids)]
        share = value.remaining_share(today, *cap.REGULAR_SEASON)
        proj = self.projections[self.projections["player_id"].isin(pids)]
        return value.contract_value(proj, live, self.per_win, remaining=share)


def build(players: pd.DataFrame) -> Books | None:
    """Assemble the books; None when the contracts table has not been loaded yet."""
    try:
        raw = query("SELECT * FROM raw_contracts")
    except Exception:  # noqa: BLE001 - a warehouse built before contracts existed
        return None
    if raw.empty:
        return None

    teams = raw[raw["kind"] != "two_way"].groupby("team_abbr").agg(
        payroll=("salary_y1", "sum"),
        dead=("salary_y1", lambda s: s[raw.loc[s.index, "kind"] == "dead"].sum()),
        roster=("kind", lambda k: int((k == "active").sum())))

    contracts = raw[raw["kind"] != "dead"].dropna(subset=["player_id"])
    contracts = contracts.sort_values("kind").drop_duplicates("player_id").set_index("player_id")
    # Draft picks signed this summer are tradable 30 days after signing, long since passed.
    rookies = query("SELECT DISTINCT player_id FROM stg_draft WHERE draft_year = ?", [config.CURRENT_SEASON - 1])
    contracts.loc[contracts.index.isin(rookies["player_id"]), "trade_eligible"] = pd.NaT

    seasons = query("SELECT player_id, season, age, mp, bpm, g FROM mart_player_season")
    curve = value.aging_curve(seasons[seasons["season"] <= config.LAST_FULL_SEASON])
    games = seasons.loc[seasons["season"] == config.CURRENT_SEASON, "g"].max()
    games_share = float(np.clip((games or 0) / 82, 0, 1))
    recent = seasons[seasons["season"].between(config.LAST_FULL_SEASON - 2, config.LAST_FULL_SEASON)]
    usual = recent.groupby("player_id")["mp"].median()

    history = value.project_bpm(seasons, config.LAST_FULL_SEASON, current=config.CURRENT_SEASON)
    proj = value.project_years(players, history, curve, usual, games_share)
    live = contracts[contracts["kind"] == "active"]
    minimum = float(live["salary_y1"].min())
    now = proj[proj["t"] == 0].set_index("player_id")["wins"]
    per_win = value.price_per_win(live["salary_y1"], now, minimum)
    log.info("books: %d contracts, $%.2fM per win, games share %.2f", len(live), per_win / 1e6, games_share)
    # Out-of-sample check of the BPM projection: the curve is fit only on seasons before the tests.
    test_from = config.LAST_FULL_SEASON - 5
    bt_curve = value.aging_curve(seasons[seasons["season"] < test_from])
    backtest = value.backtest_bpm(seasons[seasons["season"] <= config.LAST_FULL_SEASON],
                                  range(test_from, config.LAST_FULL_SEASON + 1), bt_curve)
    return Books(contracts, teams, proj, curve, per_win, minimum, games_share, backtest)


# --------------------------------------------------------------------------- move reports
def money_rows(bk: Books, pids: list[str], today: date) -> list[dict]:
    detail, summary = bk.value(pids, today)
    out = []
    for pid in pids:
        c = bk.contracts.loc[pid] if pid in bk.contracts.index else None
        kind = None if c is None else str(c["kind"])
        row = {"id": pid, "contract": kind or "none", "salary": bk.salary(pid), "wins_now": bk.wins_now(pid),
               "years": None, "value_now": None, "salary_left": None, "value_left": None, "surplus": None,
               "restricted_until": None, "seasons": []}
        if pid in summary.index:
            s = summary.loc[pid]
            row.update(years=int(s["years"]), value_now=s["value_now"], salary_left=s["salary_left"],
                       value_left=s["value_left"], surplus=s["surplus"])
            d = detail[detail["player_id"] == pid]
            row["seasons"] = d[["season", "salary", "option", "wins", "value", "surplus"]].to_dict(orient="records")
        until = bk.restricted_until(pid, today)
        row["restricted_until"] = until.isoformat() if until else None
        out.append(row)
    return out


def trade_report(bk: Books, team: str, incoming: list[str], outgoing: list[str], today: date) -> dict:
    """Cap legality for every team in the trade plus the contract value moving each way."""
    def standard(pids):
        return [p for p in pids if p in bk.contracts.index and bk.contracts.at[p, "kind"] == "active"]

    partners: dict[str, list[str]] = {}
    for p in incoming:
        partners.setdefault(bk.team_of(p) or "unknown", []).append(p)
    notes = []
    ours = cap.TradeSide(team, bk.payroll(team), [bk.salary(p) for p in standard(outgoing)],
                         [bk.salary(p) for p in standard(incoming)], bk.roster_count(team))
    sides = [cap.check_side(ours)]
    for partner, sent in partners.items():
        if partner == "unknown":
            notes.append("Some incoming players have no contract on file; they count as $0.")
            continue
        back = standard(outgoing) if len(partners) == 1 else []
        sides.append(cap.check_side(cap.TradeSide(partner, bk.payroll(partner), [bk.salary(p) for p in standard(sent)],
                                                  [bk.salary(p) for p in back], bk.roster_count(partner))))
    if len(partners) > 1:
        notes.append("With more than one partner, where the outgoing players land is not specified, so only "
                     "each partner's outgoing salary is checked.")
    money_in, money_out = money_rows(bk, incoming, today), money_rows(bk, outgoing, today)
    for row in money_in + money_out:
        if row["restricted_until"]:
            sides[0].checks.append(cap.Check("Recently signed", False,
                                             f"{bk.contracts.at[row['id'], 'player']} signed as a free agent this offseason and cannot be traded "
                                             f"until {row['restricted_until']}."))
    surplus_in = sum(r["surplus"] or 0 for r in money_in)
    surplus_out = sum(r["surplus"] or 0 for r in money_out)
    return {"kind": "trade", "sides": [s.summary() for s in sides], "legal": all(s.legal for s in sides),
            "incoming": money_in, "outgoing": money_out, "surplus_in": surplus_in, "surplus_out": surplus_out,
            "surplus_change": surplus_in - surplus_out,
            "wins_change": sum(r["wins_now"] for r in money_in) - sum(r["wins_now"] for r in money_out),
            "notes": notes}


def signing_report(bk: Books, team: str, incoming: list[str], today: date) -> dict:
    """Fair price for each free agent and how this team could pay it."""
    payroll = bk.payroll(team)
    rows = []
    for pid in incoming:
        w = bk.wins_now(pid)
        fair = value.fair_salary(w, bk.per_win, bk.minimum)
        rows.append({"id": pid, "wins_now": w, "fair_salary": fair, "paths": cap.signing_paths(payroll, fair)})
    after = payroll + sum(r["fair_salary"] for r in rows)
    notes = ["Fair salary is a one-season price: projected wins this season at the league's current price per win."]
    if len(rows) > 1:
        notes.append("A team has one mid-level exception; signing several players may need room or minimum deals.")
    if bk.roster_count(team) + len(rows) > cap.ROSTER_MAX:
        notes.append(f"That makes {bk.roster_count(team) + len(rows)} standard contracts; the limit is "
                     f"{cap.ROSTER_MAX}, so someone must be waived or traded first.")
    return {"kind": "signing", "payroll_before": payroll, "payroll_after": after,
            "tier_before": cap.tier(payroll), "tier_after": cap.tier(after),
            "tax_before": cap.tax_bill(payroll), "tax_after": cap.tax_bill(after),
            "roster_before": bk.roster_count(team), "roster_after": bk.roster_count(team) + len(rows),
            "players": rows, "notes": notes}


def market(bk: Books) -> dict:
    """League figures shown beside every money number."""
    return {"per_win": bk.per_win, "minimum": bk.minimum, "cap_growth": value.CAP_GROWTH,
            "levels": [{"label": k, "value": v} for k, v in cap.LEVELS]}
