import pandas as pd

from rosterfit.ingest.headshots import match_prospects


def _espn(rows):
    df = pd.DataFrame(rows, columns=["espn_team", "school", "player", "headshot"])
    from rosterfit.engine.context import _norm

    df["name_key"] = _norm(df["player"])
    return df


def test_exact_name_matches_and_school_breaks_ties():
    espn = _espn([
        ("1", "Duke", "Patrick Ngongba", "https://x/1.png"),
        ("2", "Kansas", "Jayden Smith", "https://x/2.png"),
        ("3", "Penn State", "Jayden Smith", "https://x/3.png"),
    ])
    prospects = pd.DataFrame({"player": ["Patrick Ngongba II", "Jayden Smith"], "team": ["Duke", "Penn St."]},
                             index=[10, 11])
    got = match_prospects(prospects, espn)
    assert got[10] == "https://x/1.png"  # suffixes and punctuation are ignored
    assert got[11] == "https://x/3.png"  # the namesake at the right school


def test_namesake_at_another_school_is_not_used():
    espn = _espn([
        ("1", "Houston", "Joseph Tugler", "https://x/1.png"),
        ("1", "Houston", "Milos Uzan", "https://x/2.png"),
        ("9", "Rice", "Emanuel Sharp", "https://x/9.png"),
    ])
    prospects = pd.DataFrame({"player": ["Joseph Tugler", "Milos Uzan", "Emanuel Sharp"],
                              "team": ["Houston", "Houston", "Houston"]}, index=[1, 2, 3])
    got = match_prospects(prospects, espn)
    assert got[1] == "https://x/1.png"
    # Houston is anchored to ESPN team 1, which has no Emanuel Sharp: no photo beats a wrong one.
    assert 3 not in got.index


def test_school_names_differ_between_sources():
    espn = _espn([
        ("41", "UConn", "Alex Karaban", "https://x/a.png"),
        ("41", "UConn", "Solo Ball", "https://x/b.png"),
    ])
    prospects = pd.DataFrame({"player": ["Alex Karaban", "Solo Ball"], "team": ["Connecticut", "Connecticut"]},
                             index=[1, 2])
    got = match_prospects(prospects, espn)
    assert got.to_dict() == {1: "https://x/a.png", 2: "https://x/b.png"}


def test_fuzzy_fallback_within_school():
    espn = _espn([
        ("1", "Houston", "Joseph Tugler", "https://x/1.png"),
        ("1", "Houston", "Milos Uzan", "https://x/2.png"),
    ])
    prospects = pd.DataFrame({"player": ["Joseph Tugler", "Milos Uzanne"], "team": ["Houston", "Houston"]},
                             index=[1, 2])
    got = match_prospects(prospects, espn)
    assert got[2] == "https://x/2.png"


def test_no_rosters_returns_nothing():
    prospects = pd.DataFrame({"player": ["A B"], "team": ["X"]}, index=[1])
    assert match_prospects(prospects, _espn([])).empty
