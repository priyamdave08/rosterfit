"""Player headshot links from ESPN, keyed by RosterFit's own player ids.

ESPN's NBA rosters already carry a headshot for every rostered player (``raw_rosters``). This
fills in the rest after the warehouse is built:

* NBA players who are not on a roster today (free agents), found through ESPN's player search
  by exact normalised name, keeping only links that resolve.
* College prospects, matched against every Division I roster on ESPN: by exact name (the
  school breaks ties), then by a close spelling within the school his teammates matched to.

Only links are stored; the images stay on ESPN's CDN. Run after ``rosterfit build``:

    python -m rosterfit.ingest.headshots

It writes ``data/processed/headshots.parquet`` (``player_id``, ``headshot``), which the next
warehouse build loads as ``raw_headshots``. Prospect ids are ``prospect:<torvik_id>``.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from urllib.parse import quote

import pandas as pd
import requests
from rapidfuzz import fuzz, process

from rosterfit import config
from rosterfit.ingest.http import fetch

log = logging.getLogger("rosterfit.ingest.headshots")

SEARCH_URL = "https://site.web.api.espn.com/apis/common/v3/search?query={q}&limit=10&type=player"
NBA_HEADSHOT = "https://a.espncdn.com/i/headshots/nba/players/full/{id}.png"
NCAA_TEAMS_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams?limit=1000"
NCAA_ROSTER_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams/{tid}/roster"
OUT = config.PROCESSED_DIR / "headshots.parquet"


def _norm(names: pd.Series) -> pd.Series:
    from rosterfit.engine.context import _norm as norm  # one normalisation for every name match

    return norm(names.astype(str))


def _resolves(url: str) -> bool:
    try:
        r = requests.head(url, timeout=15, allow_redirects=True, headers={"User-Agent": config.USER_AGENT})
        return r.status_code == 200 and r.headers.get("content-type", "").startswith("image/")
    except requests.RequestException:
        return False


# --------------------------------------------------------------------------- NBA free agents
def nba_search(name: str) -> str | None:
    """ESPN headshot for an NBA player by exact normalised name, or None if ambiguous or absent."""
    data = json.loads(fetch(SEARCH_URL.format(q=quote(name)), suffix=".json"))
    key = _norm(pd.Series([name])).iloc[0]
    hits = [i for i in data.get("items", [])
            if i.get("league") == "nba" and _norm(pd.Series([i.get("displayName", "")])).iloc[0] == key]
    if len(hits) != 1:
        return None
    url = NBA_HEADSHOT.format(id=hits[0]["id"])
    return url if _resolves(url) else None


# --------------------------------------------------------------------------- college prospects
def college_rosters() -> pd.DataFrame:
    """Every Division I player ESPN lists with a headshot, with his school."""
    teams = json.loads(fetch(NCAA_TEAMS_URL, suffix=".json"))["sports"][0]["leagues"][0]["teams"]
    rows = []
    for t in teams:
        t = t["team"]
        try:
            data = json.loads(fetch(NCAA_ROSTER_URL.format(tid=t["id"]), suffix=".json"))
        except Exception as exc:  # noqa: BLE001 - one missing roster should not stop the rest
            log.warning("ESPN roster %s failed: %s", t.get("displayName"), exc)
            continue
        for a in data.get("athletes", []):
            href = (a.get("headshot") or {}).get("href")
            if href:
                rows.append({"espn_team": t["id"], "school": t.get("location", ""), "player": a["fullName"],
                             "headshot": href})
    df = pd.DataFrame(rows)
    if len(df):
        df["name_key"] = _norm(df["player"])
    return df


def _school_sim(a: str, b: str) -> float:
    return fuzz.token_set_ratio(str(a).lower(), str(b).lower())


def match_prospects(prospects: pd.DataFrame, espn: pd.DataFrame) -> pd.Series:
    """torvik_id -> headshot. ``prospects`` needs ``player`` and ``team`` and is indexed by torvik_id.

    Torvik and ESPN name schools differently ("Connecticut" / "UConn"), so each Torvik school is
    first tied to the ESPN team most of its players match by exact, unique name. A prospect is
    then looked up only on that roster (exact name, else a close spelling), which keeps a
    namesake at another school from lending him his face. Schools with no such anchor fall back
    to an exact name match, the closest school name breaking ties.
    """
    if not len(espn) or not len(prospects):
        return pd.Series(dtype=object)
    keys = _norm(prospects["player"])
    by_key = {k: g for k, g in espn.groupby("name_key")}

    votes: dict[str, Counter] = {}
    for tid, key in keys.items():
        cands = by_key.get(key)
        if cands is not None and len(cands) == 1:
            votes.setdefault(prospects.at[tid, "team"], Counter())[cands.iloc[0]["espn_team"]] += 1
    school_team = {s: c.most_common(1)[0][0] for s, c in votes.items()}
    rosters = {t: g for t, g in espn.groupby("espn_team")}

    out: dict[int, str] = {}
    for tid, key in keys.items():
        school = prospects.at[tid, "team"]
        team = school_team.get(school)
        if team is not None:
            roster = rosters[team]
            exact = roster[roster["name_key"] == key]
            if len(exact):
                out[tid] = exact.iloc[0]["headshot"]
                continue
            hit = process.extractOne(key, roster["name_key"].to_dict(), scorer=fuzz.ratio, score_cutoff=85)
            if hit:
                out[tid] = roster.at[hit[2], "headshot"]
            continue
        cands = by_key.get(key)
        if cands is not None:
            best = max((r for _, r in cands.iterrows()), key=lambda r: _school_sim(r["school"], school))
            out[tid] = best["headshot"]
    return pd.Series(out, dtype=object)


# --------------------------------------------------------------------------- build
def build() -> pd.DataFrame:
    from rosterfit.engine.context import get_context

    c = get_context()
    rows = []

    missing = c.players[c.players["headshot"].isna() & (c.players["source"] != "replacement")]
    found = 0
    for pid, name in missing["player"].items():
        url = nba_search(str(name))
        if url:
            rows.append({"player_id": pid, "headshot": url})
            found += 1
    log.info("NBA players without a roster headshot: %d, found %d", len(missing), found)

    espn = college_rosters()
    matched = match_prospects(c.prospects, espn)
    rows += [{"player_id": f"prospect:{tid}", "headshot": url} for tid, url in matched.items()]
    log.info("college prospects: %d, with a headshot %d (ESPN lists %d D-I players with one)",
             len(c.prospects), len(matched), len(espn))

    df = pd.DataFrame(rows, columns=["player_id", "headshot"])
    df.to_parquet(OUT, index=False)
    log.info("wrote %s (%d rows)", OUT, len(df))
    return df


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    build()
