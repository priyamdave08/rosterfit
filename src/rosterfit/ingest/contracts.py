"""Player contracts and team payrolls from Basketball-Reference's team salary pages.

One page per team (``/contracts/BOS.html``) lists every player the team is paying:
live contracts first, then dead money (waived players) under a separator row. Option
years are marked by cell class (``salary-pl`` player option, ``salary-tm`` team option)
and the notes table says how each contract was acquired, which decides when a newly
signed free agent may be traded.

    python -m rosterfit.ingest.contracts      # writes data/processed/contracts.parquet
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime

import pandas as pd
from bs4 import BeautifulSoup

from rosterfit import config
from rosterfit.ingest.http import fetch

log = logging.getLogger("rosterfit.ingest.contracts")

BASE = "https://www.basketball-reference.com/contracts/{team}.html"
TEAMS = ["ATL", "BOS", "BRK", "CHI", "CHO", "CLE", "DAL", "DEN", "DET", "GSW", "HOU", "IND", "LAC", "LAL", "MEM",
         "MIA", "MIL", "MIN", "NOP", "NYK", "OKC", "ORL", "PHI", "PHO", "POR", "SAC", "SAS", "TOR", "UTA", "WAS"]
YEARS = 6
OPTION_CLASS = {"salary-pl": "player", "salary-tm": "team"}
_DATE = r"([A-Z][a-z]+ \d{1,2}, \d{4})"
# A free agent signed this offseason may not be traded until the later of December 15
# and three months after signing (CBA Article VIII). Extensions, rookie-scale deals,
# two-way and 10-day contracts follow other rules and are not flagged here.
_FA_SIGNING = re.compile(r"^Signed (?!.*(?:extension|two-way|10-day|rookie scale|sign and trade)).*contract (?:on )?"
                         + _DATE)


def _money(text: str) -> float | None:
    digits = re.sub(r"[^\d]", "", text or "")
    return float(digits) if digits else None


def trade_eligible(note: str, season_start: date) -> date | None:
    """Date a newly signed free agent becomes tradable, or None if he already is.

    Notes list events newest first. Only a free-agent signing made this offseason that has
    not been followed by a trade restricts the player.
    """
    for sentence in re.split(r"(?<=\.)\s+", note or ""):
        if sentence.startswith("Traded"):
            return None
        m = _FA_SIGNING.match(sentence)
        if m:
            signed = datetime.strptime(m.group(1), "%B %d, %Y").date()
            if signed < season_start:
                return None
            three_months = date(signed.year + (signed.month + 2) // 12, (signed.month + 2) % 12 + 1,
                                min(signed.day, 28))
            return max(date(season_start.year, 12, 15), three_months)
    return None


def parse_team(html: str, team: str) -> pd.DataFrame:
    soup = BeautifulSoup(re.sub(r"<!--|-->", "", html), "lxml")
    table = soup.find("table", id="contracts")
    if table is None:
        raise ValueError(f"no contracts table for {team}")
    first_season = int(table.find("th", {"data-stat": "y1"}).get_text(strip=True)[:4]) + 1
    notes = {}
    note_table = soup.find("table", id="payroll-notes")
    for tr in note_table.find_all("tr") if note_table else []:
        cell, text = tr.find(["th", "td"], {"data-stat": "player"}), tr.find("td", {"data-stat": "notes"})
        if cell and text:
            notes[cell.get_text(strip=True)] = text.get_text(" ", strip=True)

    rows, dead = [], False
    for tr in table.find("tbody").find_all("tr"):
        if "thead" in (tr.get("class") or []):
            dead = True  # everything under the separator is dead money
            continue
        cell = tr.find(["th", "td"], {"data-stat": "player"})
        if cell is None:
            continue
        name = cell.get_text(strip=True)
        link = cell.find("a", href=True)
        pid = cell.get("data-append-csv") or (
            re.search(r"/players/\w/(\w+)\.html", link["href"]).group(1) if link else None)
        rec = {"team_abbr": team, "player": name, "player_id": pid, "first_season": first_season,
               "note": notes.get(name, "")}
        for i in range(1, YEARS + 1):
            td = tr.find("td", {"data-stat": f"y{i}"})
            rec[f"salary_y{i}"] = _money(td.get_text(strip=True)) if td else None
            opt = [OPTION_CLASS[c] for c in (td.get("class") or []) if c in OPTION_CLASS] if td else []
            rec[f"option_y{i}"] = opt[0] if opt else None
        gtd = tr.find("td", {"data-stat": "remain_gtd"})
        rec["guaranteed"] = _money(gtd.get_text(strip=True)) if gtd else None
        two_way = "two-way" in rec["note"].split(".")[0] or (rec["salary_y1"] is None and not dead)
        rec["kind"] = "dead" if dead else ("two_way" if two_way else "active")
        rows.append(rec)
    df = pd.DataFrame(rows)
    season_start = date(first_season - 1, 7, 1)
    df["trade_eligible"] = [trade_eligible(n, season_start) if k == "active" else None
                            for n, k in zip(df["note"], df["kind"], strict=False)]
    return df


def build(refresh: bool = False) -> pd.DataFrame:
    frames = []
    for team in TEAMS:
        try:
            frames.append(parse_team(fetch(BASE.format(team=team), refresh=refresh), team))
        except Exception as exc:  # noqa: BLE001 - one bad page should not sink the rest
            log.warning("contracts %s failed: %s", team, exc)
    df = pd.concat(frames, ignore_index=True)
    df["trade_eligible"] = pd.to_datetime(df["trade_eligible"])
    df.to_parquet(config.PROCESSED_DIR / "contracts.parquet", index=False)
    log.info("contracts: %d rows (%d active, %d dead money, %d two-way)", len(df), (df["kind"] == "active").sum(),
             (df["kind"] == "dead").sum(), (df["kind"] == "two_way").sum())
    return df


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    build()
