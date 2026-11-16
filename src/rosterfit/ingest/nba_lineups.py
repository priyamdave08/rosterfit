"""OPTIONAL: real five-man lineup results from stats.nba.com via `nba_api`.

The lineup model trains on team-seasons because lineup data is not part of the core
public pipeline. These lineups are used only to *validate* it: does a rating built
from team-seasons hold up on lineups that actually played, and does it hold up for
unusual constructions such as two bigs? Like shot locations, stats.nba.com can be
unreachable from cloud hosts, so nothing in the core pipeline depends on this.

Each season is cached to ``data/raw/nba_lineups/<season>.parquet`` on first fetch.
"""
from __future__ import annotations

import logging
import time
import unicodedata

import pandas as pd

from rosterfit import config
from rosterfit.db.warehouse import query
from rosterfit.ingest.nba_shots import season_string

log = logging.getLogger("rosterfit.lineups_ingest")
CACHE = config.RAW_DIR / "nba_lineups"

# stats.nba.com abbreviations that differ from Basketball-Reference's.
NBA_TO_BREF = {"BKN": "BRK", "CHA": "CHO", "PHX": "PHO"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def norm_name(name: str) -> str:
    """Accent-folded, punctuation-free, suffix-free name for matching across sources."""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    s = "".join(ch if ch.isalnum() or ch == " " else " " for ch in s)
    return " ".join(t for t in s.split() if t not in SUFFIXES)


def fetch_season(season: int, timeout: int = 60) -> pd.DataFrame | None:
    """Raw five-man lineups (Advanced measures, regular season totals) for a season."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{season}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    try:
        from nba_api.stats.endpoints import leaguedashlineups
    except ImportError:
        log.warning("nba_api is not installed; skipping lineup data")
        return None
    try:
        df = leaguedashlineups.LeagueDashLineups(
            season=season_string(season), group_quantity=5, measure_type_detailed_defense="Advanced",
            per_mode_detailed="Totals", season_type_all_star="Regular Season", timeout=timeout,
        ).get_data_frames()[0]
    except Exception as exc:  # noqa: BLE001 - network errors, throttling, schema changes
        log.warning("stats.nba.com lineups unavailable for %s: %s", season, exc)
        return None
    keep = ["GROUP_ID", "GROUP_NAME", "TEAM_ABBREVIATION", "GP", "MIN", "POSS",
            "OFF_RATING", "DEF_RATING", "NET_RATING"]
    df = df[keep].copy()
    df.to_parquet(path, index=False)
    time.sleep(1.0)  # be polite between seasons
    return df


def _nba_names() -> dict[int, str]:
    from nba_api.stats.static import players

    return {p["id"]: p["full_name"] for p in players.get_players()}


def lineups(seasons: list[int], min_poss: int = 0) -> pd.DataFrame:
    """One row per lineup with five Basketball-Reference player ids, or fewer rows if
    a player cannot be matched (those lineups are dropped and counted in the log)."""
    names = _nba_names()
    stints = query("SELECT season, team_id, player_id, player FROM mart_player_team_season")
    stints["key"] = stints["player"].map(norm_name)
    out, dropped = [], 0
    for season in seasons:
        raw = fetch_season(season)
        if raw is None:
            continue
        s = stints[stints["season"] == season]
        by_team = {(r.team_id, r.key): r.player_id for r in s.itertuples()}
        by_name = s.drop_duplicates("key").set_index("key")["player_id"].to_dict()
        for r in raw[raw["POSS"] >= min_poss].itertuples():
            team = NBA_TO_BREF.get(r.TEAM_ABBREVIATION, r.TEAM_ABBREVIATION)
            ids = []
            for nba_id in (int(x) for x in str(r.GROUP_ID).strip("-").split("-") if x):
                key = norm_name(names.get(nba_id, ""))
                ids.append(by_team.get((team, key)) or by_name.get(key))
            if len(ids) != 5 or any(i is None for i in ids):
                dropped += 1
                continue
            out.append({"season": season, "team": team, "player_ids": ids, "group_name": r.GROUP_NAME,
                        "minutes": float(r.MIN), "poss": float(r.POSS), "off_rtg": float(r.OFF_RATING),
                        "def_rtg": float(r.DEF_RATING), "net_rtg": float(r.NET_RATING)})
    log.info("matched %d lineups, dropped %d with an unmatched player", len(out), dropped)
    return pd.DataFrame(out)
