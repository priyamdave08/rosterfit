"""Cap rules, contract parsing and contract value."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from rosterfit.engine import cap, value
from rosterfit.ingest.contracts import parse_team, trade_eligible

M = 1_000_000


# --------------------------------------------------------------------------- cap rules
def test_tiers_follow_the_cap():
    assert cap.tier(cap.CAP - 1) == "under the cap"
    assert cap.tier(cap.CAP) == "over the cap"
    assert cap.tier(cap.TAX + 1) == "in the luxury tax"
    assert cap.tier(cap.FIRST_APRON) == "above the first apron"
    assert cap.tier(cap.SECOND_APRON + 1) == "above the second apron"


def test_matching_thresholds_are_indexed_to_the_cap():
    # 2023 CBA base amounts grown by 164.961 / 136.021
    assert cap.TIER_1 == pytest.approx(9.096 * M, rel=1e-3)
    assert cap.TIER_2 == pytest.approx(35.171 * M, rel=1e-3)


@pytest.mark.parametrize("out,expected", [
    (4 * M, 8 * M + cap.MATCH_CUSHION),             # small salaries: 200% + $250K
    (20 * M, 20 * M + cap.TIER_1),                  # middle: outgoing + flat amount
    (40 * M, 50 * M + cap.MATCH_CUSHION),           # large: 125% + $250K
])
def test_max_incoming_by_tier(out, expected):
    assert cap.max_incoming(out, payroll_after=cap.TAX) == pytest.approx(expected)


def test_first_apron_limits_matching_to_100_percent():
    assert cap.max_incoming(20 * M, payroll_after=cap.FIRST_APRON + 1) == 20 * M


def test_tax_bill_brackets():
    assert cap.tax_bill(cap.TAX) == 0
    assert cap.tax_bill(cap.TAX + M) == pytest.approx(1.5 * M)
    two = cap.TAX + cap.TAX_BRACKET + M
    assert cap.tax_bill(two) == pytest.approx(1.5 * cap.TAX_BRACKET + 1.75 * M)


def _side(payroll, out, inc, roster=14):
    return cap.check_side(cap.TradeSide("X", payroll, out, inc, roster))


def test_under_cap_team_absorbs_salary():
    side = _side(cap.CAP - 20 * M, [], [19 * M])
    assert side.legal


def test_over_cap_team_needs_matching():
    assert not _side(cap.TAX - 30 * M, [10 * M], [25 * M]).legal
    assert _side(cap.TAX - 30 * M, [10 * M], [19 * M]).legal


def test_second_apron_blocks_aggregation():
    side = _side(cap.SECOND_APRON + 5 * M, [10 * M, 10 * M], [15 * M])
    assert not side.legal
    assert any(c.rule == "Second apron" for c in side.checks)


def test_roster_limit():
    side = _side(cap.CAP - 30 * M, [], [M, M], roster=15)
    assert not side.legal and side.summary()["roster_after"] == 17


def test_signing_paths_by_payroll():
    under = cap.signing_paths(cap.CAP - 20 * M, 12 * M)
    assert under[0]["path"] == "Cap room" and under[0]["fits"]
    mid = cap.signing_paths(cap.TAX - 10 * M, 12 * M)
    assert mid[0]["path"] == "Non-taxpayer mid-level" and mid[0]["fits"]
    apron = cap.signing_paths(cap.FIRST_APRON + M, 12 * M)
    assert apron[0]["path"] == "Taxpayer mid-level" and not apron[0]["fits"]
    assert cap.signing_paths(cap.SECOND_APRON + M, 12 * M)[0]["path"] == "Minimum contract"


# --------------------------------------------------------------------------- contract pages
PAGE = """
<table id="contracts"><thead><tr><th data-stat="player">Player</th><th data-stat="y1">2026-27</th>
<th data-stat="y2">2027-28</th></tr></thead><tbody>
<tr><th data-stat="player" data-append-csv="starsa01"><a href="/players/s/starsa01.html">Sam Star</a></th>
 <td data-stat="y1">$30,000,000</td><td class="right salary-pl" data-stat="y2">$32,000,000</td>
 <td data-stat="remain_gtd">$30,000,000</td></tr>
<tr><th data-stat="player" data-append-csv="newgu01"><a href="/players/n/newgu01.html">New Guy</a></th>
 <td data-stat="y1">$5,000,000</td><td class="right salary-tm" data-stat="y2">$5,000,000</td></tr>
<tr><th data-stat="player" data-append-csv="twowa01"><a href="/players/t/twowa01.html">Two Way</a></th>
 <td class="right iz" data-stat="y1"></td><td data-stat="y2"></td></tr>
<tr class="thead"><td></td></tr>
<tr class="partial_table"><th data-stat="player" data-append-csv="gonegu01"><a href="/players/g/gonegu01.html">Gone Guy</a></th>
 <td data-stat="y1">$2,000,000</td><td data-stat="y2"></td></tr>
</tbody></table>
<table id="payroll-notes"><tr><th data-stat="player">New Guy</th>
 <td data-stat="notes">2027-28 is a team option. Signed 2-yr/$10M contract July 10, 2026.</td></tr>
<tr><th data-stat="player">Two Way</th><td data-stat="notes">Signed two-way contract July 22, 2026.</td></tr></table>
"""


def test_parse_team_page():
    df = parse_team(PAGE, "BOS").set_index("player_id")
    assert df.loc["starsa01", "salary_y1"] == 30 * M and df.loc["starsa01", "option_y2"] == "player"
    assert df.loc["newgu01", "option_y2"] == "team"
    assert df.loc["twowa01", "kind"] == "two_way"
    assert df.loc["gonegu01", "kind"] == "dead"
    assert pd.Timestamp(df.loc["newgu01", "trade_eligible"]).date() == date(2026, 12, 15)
    assert df.loc["starsa01", "trade_eligible"] is None
    assert (df["first_season"] == 2027).all()


def test_trade_eligibility_rules():
    start = date(2026, 7, 1)
    assert trade_eligible("Signed 1-yr minimum contract July 6, 2026.", start) == date(2026, 12, 15)
    assert trade_eligible("Signed 1-yr/$3M contract November 20, 2026.", start) == date(2027, 2, 20)
    assert trade_eligible("Traded from A to B July 9, 2026. Signed 3-yr contract July 6, 2026.", start) is None
    assert trade_eligible("Signed 4-yr/$45M contract extension July 23, 2026.", start) is None
    assert trade_eligible("Signed 2-yr/$5M contract July 6, 2025.", start) is None


# --------------------------------------------------------------------------- value
def test_wins_formula_matches_vorp_definition():
    # A +3 BPM player over 3936 minutes is 5 VORP, i.e. 13.5 wins
    assert value.wins(3.0, value.TEAM_MINUTES) == pytest.approx(13.5)
    assert value.wins(value.REPLACEMENT_BPM, 2000) == 0


def test_aging_curve_is_non_increasing():
    rng = np.random.default_rng(0)
    rows = []
    for pid in range(400):
        age0 = rng.integers(19, 34)
        for k in range(4):
            age = age0 + k
            rows.append({"player_id": pid, "season": 2015 + k, "age": age, "mp": 1500,
                         "bpm": 1.0 - 0.02 * (age - 27) ** 2 + rng.normal(0, 0.5)})
    curve = value.aging_curve(pd.DataFrame(rows))
    assert (np.diff(curve.to_numpy()) <= 1e-9).all()
    assert curve.loc[21] > 0 > curve.loc[33]


def test_project_bpm_regresses_small_samples():
    seasons = pd.DataFrame({"player_id": ["a", "b"], "season": [2026, 2026], "age": [25, 25],
                            "mp": [3000, 100], "bpm": [5.0, 5.0]})
    out = value.project_bpm(seasons, 2026)
    assert out.loc["a", "bpm"] > out.loc["b", "bpm"] > value.PRIOR_BPM


def test_options_are_used_by_whoever_holds_them():
    proj = pd.DataFrame({"player_id": "p", "t": [0, 1], "age": [27, 28], "bpm": [5, 5], "minutes": [2500, 2500],
                         "wins": [10.0, 10.0]})
    per_win = 3 * M

    def surplus(option, salary):
        con = pd.DataFrame({"salary_y1": [20 * M], "salary_y2": [salary], "option_y2": [option]}, index=["p"])
        detail, _ = value.contract_value(proj, con, per_win)
        return detail.loc[detail["t"] == 1, "surplus"].iloc[0]

    worth = 10 * per_win * (1 + value.CAP_GROWTH)
    assert surplus("player", 20 * M) == 0                      # he opts out of a bargain
    assert surplus("player", 40 * M) == pytest.approx(worth - 40 * M)   # and opts in to an overpay
    assert surplus("team", 40 * M) == 0                        # the team declines an overpay
    assert surplus(None, 40 * M) == pytest.approx(worth - 40 * M)


def test_remaining_share_prorates_this_season():
    start, end = cap.REGULAR_SEASON
    assert value.remaining_share(start, start, end) == 1.0
    assert value.remaining_share(end, start, end) == 0.0
    proj = pd.DataFrame({"player_id": "p", "t": [0], "age": [27], "bpm": [0], "minutes": [0], "wins": [0.0]})
    con = pd.DataFrame({"salary_y1": [10 * M]}, index=["p"])
    _, summary = value.contract_value(proj, con, 3 * M, remaining=0.25)
    assert summary.loc["p", "salary_left"] == pytest.approx(2.5 * M)
