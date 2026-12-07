"""Home = the weekly briefing (owner 2026-12-04, N35 / N47 / N48): the previous week's scouting
and the coming week's assigned games, for everyone but scouts; a scout sees his own games."""
import datetime as dt

import pandas as pd

from lofc.core import home

D = dt.date


def _reps():
    rows = [
        # sid, scout, how, name, pid, club, home, away, match date, submitted, verdict, grade, positions
        ("s1", "Joe Austin", "Live", "Jack Fletcher", 7, "Bolton", "Bolton", "Wigan", D(2026, 11, 29), D(2026, 11, 30), "Sign", "B", ["RW"]),
        ("s2", "Cory Hall", "Video", "Jack Fletcher", 7, "Bolton", "Bolton", "Wigan", D(2026, 11, 29), D(2026, 12, 1), "Sign", "A", ["RW"]),
        ("s3", "Joe Austin", "Live", "Sam Back", 8, "Wigan", "Bolton", "Wigan", D(2026, 11, 29), D(2026, 11, 30), "Monitor", "C", ["LCB"]),
        ("s4", "Cory Hall", "Video", "Gary Keeper", None, "Hull", "Hull", "Leeds", D(2026, 12, 1), D(2026, 12, 2), "Don't sign", "D", ["GK"]),
        ("s5", "Joe Austin", "Live", "Old Game", 9, "Port Vale", "Port Vale", "Exeter", D(2026, 11, 10), D(2026, 12, 2), "Monitor", "C", ["CM"]),
        ("s6", "Joe Austin", "Live", "Too Early", 9, "Port Vale", "Port Vale", "Exeter", D(2026, 11, 10), D(2026, 11, 12), "Sign", "A", ["CM"]),
    ]
    cols = ["submission_id", "scout", "observation", "player_name", "player_id", "club_name", "home_team", "away_team",
            "fixture_date", "submitted_at", "verdict", "grade", "positions_played"]
    return pd.DataFrame(rows, columns=cols)


def test_the_previous_week_is_the_seven_days_before_today():
    assert home.previous_range(D(2026, 12, 4), 1) == (D(2026, 11, 27), D(2026, 12, 3))
    assert home.previous_range(D(2026, 12, 4), 2) == (D(2026, 11, 20), D(2026, 12, 3))


def test_figures_verdicts_and_late_reports():
    b = home.previous(_reps(), {}, {}, [], D(2026, 11, 27), D(2026, 12, 3))
    # games = one per match and scout: Joe at Bolton v Wigan (Live), Cory there (Video), Cory at Hull (Video)
    assert b["figures"] == {"live": 1, "video": 2, "reports": 4, "sign": 2}
    assert b["verdicts"] == [{"v": "Sign", "n": 2}, {"v": "Monitor", "n": 1}, {"v": "Don't sign", "n": 1}]
    assert b["late"] == 1          # s5: filed in the range for a game before it; s6 is outside both


def test_highlighted_is_one_card_per_player_with_his_best_grade():
    fx = [{"key": "m:1", "d": "2026-11-29", "h": "Bolton Wanderers", "a": "Wigan Athletic", "hg": 2, "ag": 1}]
    b = home.previous(_reps(), {"7": {"ov": 3.41, "pos": "Winger"}}, {("m:1", 7): 88}, [],
                      D(2026, 11, 27), D(2026, 12, 3), fixtures=fx)
    assert len(b["highlighted"]) == 1
    h = b["highlighted"][0]
    assert (h["n"], h["g"], h["signs"], h["ov"], h["gm"], h["pos"]) == ("Jack Fletcher", "A", 2, 3.41, 88, "Winger")
    assert h["sid"] == "s2" and h["scouts"] == ["Cory Hall", "Joe Austin"]


def test_games_covered_by_match_date_and_players_by_position():
    b = home.previous(_reps(), {}, {}, [], D(2026, 11, 27), D(2026, 12, 3))
    assert [(g["d"], g["s"], g["o"], [p["n"] for p in g["ps"]]) for g in b["games"]] == [
        ("2026-11-29", "Cory Hall", "Video", ["Jack Fletcher"]),
        ("2026-11-29", "Joe Austin", "Live", ["Jack Fletcher", "Sam Back"]),
        ("2026-12-01", "Cory Hall", "Video", ["Gary Keeper"])]
    assert [(g["group"], [r["n"] for r in g["rows"]]) for g in b["players"]] == [
        ("Goalkeepers", ["Gary Keeper"]), ("Defenders", ["Sam Back"]), ("Forwards", ["Jack Fletcher", "Jack Fletcher"])]
    assert b["players"][2]["rows"][0]["g"] == "A"      # Sign, best grade first


def test_standouts_follow_the_range_two_top_games_first():
    st = [{"pid": 1, "n": "One", "pos": "Winger", "lg": "League One", "pct": 95, "d": "2026-11-28", "h": "A", "a": "B"},
          {"pid": 2, "n": "Two", "pos": "Centre Back", "lg": "League Two", "pct": 85, "d": "2026-11-28", "h": "C", "a": "D"},
          {"pid": 2, "n": "Two", "pos": "Centre Back", "lg": "League Two", "pct": 90, "d": "2026-12-02", "h": "E", "a": "F"},
          {"pid": 3, "n": "Old", "pos": "Winger", "lg": "League One", "pct": 99, "d": "2026-11-20", "h": "G", "a": "H"}]
    b = home.previous(_reps().iloc[:0], {}, {}, st, D(2026, 11, 27), D(2026, 12, 3))
    assert [(s["n"], s["tops"], s["best"], s["h"]) for s in b["standouts"]] == [("Two", 2, 90, "E"), ("One", 1, 95, "A")]
    assert b["figures"] == {"live": 0, "video": 0, "reports": 0, "sign": 0}


def test_upcoming_is_assigned_games_only_with_their_players():
    games = [{"key": "m:1", "at": "2026-12-05T15:00:00", "home": "Bolton", "away": "Wigan", "lg": "League One",
              "hs": 10, "as": 20, "scout": "Joe Austin", "how": "Video", "watch": ["7"]},
             {"key": "m:2", "at": "2026-12-06T15:00:00", "home": "Hull", "away": "Leeds", "lg": "Championship",
              "hs": 30, "as": 40, "scout": "Cory Hall", "how": "Live", "watch": []},
             {"key": "m:3", "at": "2026-12-06T15:00:00", "home": "X", "away": "Y", "lg": "League Two",
              "hs": 50, "as": 60, "scout": None, "how": None, "watch": []}]
    P = {"7": {"n": "Jack Fletcher", "sq": 10, "pos": "Winger", "pri": True, "watch": None, "rep": [{"v": "Sign"}]},
         "8": {"n": "Hull Man", "sq": 30, "pos": "Centre Back", "pri": False, "watch": "Watching", "rep": []},
         "9": {"n": "Leeds Man", "sq": 40, "pos": "Winger", "pri": False, "watch": None, "rep": []}}
    u = home.upcoming(games, P)
    assert u["figures"] == {"assigned": 2, "live": 1, "video": 1}
    assert [g["key"] for g in u["games"]] == ["m:1", "m:2"]
    assert [p["n"] for p in u["games"][0]["p"]] == ["Jack Fletcher"]          # the ticked players
    assert [p["n"] for p in u["games"][1]["p"]] == ["Hull Man"]               # no ticks: watchlist, Sign / MP
    assert u["games"][0]["p"][0]["v"] == "Sign"


def test_position_groups():
    assert [home.group_of(p) for p in ("Goalkeeper", "Centre Back", "Full Back", "Defensive Mid", "Winger",
                                       "Centre Forward", "GK", "LCB", "RWB", "CAM", "ST", "", None)] == [
        "Goalkeepers", "Defenders", "Defenders", "Midfielders", "Forwards", "Forwards", "Goalkeepers", "Defenders",
        "Defenders", "Midfielders", "Forwards", "Other", "Other"]


def test_each_covered_game_is_linked_to_its_match_for_the_day_view():
    """Owner 2026-12-07 (7f, mockup_home_day_v1): a clicked day shows each covered game with its
    score, the players reported in it (Season + Game Overall) and anyone else in that game with a
    Top game who is off our radar. The scout sheet's club names differ from Impect's, so a game is
    linked to its match by date (a day either side) and both clubs."""
    fixtures = [{"key": "m:1", "d": "2026-11-29", "h": "Bolton Wanderers", "a": "Wigan Athletic", "hg": 2, "ag": 1},
                {"key": "m:2", "d": "2026-11-29", "h": "Leeds United", "a": "Hull City", "hg": 0, "ag": 0}]
    st = [{"pid": 5, "n": "Off Radar", "pos": "Winger", "lg": "League One", "pct": 91, "d": "2026-11-29",
           "h": "Bolton Wanderers", "a": "Wigan Athletic", "key": "m:1"},
          {"pid": 6, "n": "Elsewhere", "pos": "Centre Back", "lg": "League One", "pct": 85, "d": "2026-11-29",
           "h": "Leeds United", "a": "Hull City", "key": "m:2"},
          {"pid": 3, "n": "Old", "pos": "Winger", "lg": "League One", "pct": 99, "d": "2026-11-20",
           "h": "G", "a": "H", "key": "m:9"}]
    P = {"7": {"ov": 3.41, "pos": "Winger"}, "8": {"ov": 2.9, "pos": "Centre Back"}}
    b = home.previous(_reps(), P, {("m:1", 7): 88}, st, D(2026, 11, 27), D(2026, 12, 3), fixtures=fixtures)
    bw = [g for g in b["games"] if g["h"] == "Bolton"]
    assert {g["key"] for g in bw} == {"m:1"} and {g["sc"] for g in bw} == {"2 : 1"}
    hull = [g for g in b["games"] if g["h"] == "Hull"][0]
    assert hull["key"] is None and hull["sc"] is None        # Hull v Leeds is not Leeds v Hull
    joe = [g for g in bw if g["s"] == "Joe Austin"][0]
    assert joe["ps"][0] == {"n": "Jack Fletcher", "g": "B", "v": "Sign", "sid": "s1", "pos": "Winger",
                            "ov": 3.41, "gm": 88, "club": "Bolton"}
    assert [(s["n"], s["key"]) for s in b["day_stand"]] == [("Off Radar", "m:1"), ("Elsewhere", "m:2")]


def test_without_fixtures_games_carry_no_match():
    b = home.previous(_reps(), {}, {}, [], D(2026, 11, 27), D(2026, 12, 3))
    assert all(g["key"] is None and g["sc"] is None for g in b["games"]) and b["day_stand"] == []


def test_game_overall_is_found_through_the_match_even_when_the_report_date_is_a_day_off():
    """Owner 2026-12-07: St. Johnstone v St. Mirren was played on 2 Dec; the scout's reports say
    1 Dec. The game was linked (a day either side) but Game Overall looked for the report's exact
    date, so the whole game was blank. Game Overall now comes through the linked match."""
    reps = _reps()
    reps.loc[reps["submission_id"] == "s1", "fixture_date"] = D(2026, 11, 28)      # a day early
    fx = [{"key": "m:1", "d": "2026-11-29", "h": "Bolton Wanderers", "a": "Wigan Athletic", "hg": 2, "ag": 1}]
    b = home.previous(reps, {"7": {"ov": 3.41, "pos": "Winger"}}, {("m:1", 7): 88, ("m:1", 8): 40}, [],
                      D(2026, 11, 27), D(2026, 12, 3), fixtures=fx)
    joe = {(g["d"], g["s"]): g for g in b["games"] if g["h"] == "Bolton"}
    assert joe[("2026-11-28", "Joe Austin")]["key"] == "m:1"
    assert joe[("2026-11-28", "Joe Austin")]["ps"][0]["gm"] == 88                    # was None
    assert joe[("2026-11-29", "Joe Austin")]["ps"][0]["gm"] == 40
    # no match linked: no Game Overall (never a guess)
    assert all(p["gm"] is None for g in home.previous(reps, {}, {("m:1", 7): 88}, [], D(2026, 11, 27),
                                                      D(2026, 12, 3))["games"] for p in g["ps"])
