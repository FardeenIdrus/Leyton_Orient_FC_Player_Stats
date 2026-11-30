"""Players page form filters (owner 2026-11-30, N32 item 4): the Fixtures rules (top 20% in 3+
of last 5 / 6+ of last 10, Rising, Breaking through U23, More minutes any age), ticks are
alternatives; this season and the UK & Irish leagues only (game data). Ranked players keep
their SEASON rank (D1); a Form column says why (D2); a second list "In form, not ranked yet"
holds 180+ minute players under the ranking minutes, by strong games then score (D3)."""
import pandas as pd

from lofc.core import players_pool as pp


def _sig():
    base = {"f5": False, "f10": False, "rise": False, "br": {"on": False, "up": False}, "t5": 0, "t10": 0,
            "rise_by": None, "rise_from": None, "rise_to": None}
    return {
        1: {**base, "lg": 4, "f5": True, "t5": 4, "n": "A One", "sq": 10, "pos": "Winger"},
        2: {**base, "lg": 4, "n": "B Two", "sq": 10, "pos": "Winger"},
        3: {**base, "lg": 4, "rise": True, "rise_by": 30, "rise_from": 40, "rise_to": 70, "n": "C Three", "sq": 11, "pos": "Winger"},
        4: {**base, "lg": 4, "f5": True, "t5": 3, "n": "D Four", "sq": 11, "pos": "Winger", "ovu": 3.2, "ovu_min": 300},
        5: {**base, "lg": 4, "f5": True, "t5": 5, "n": "E Five", "sq": 10, "pos": "Winger", "ovu": 2.9, "ovu_min": 250},
        6: {**base, "lg": 4, "f5": True, "t5": 5, "n": "F Six", "sq": 10, "pos": "Centre Back", "ovu": 3.0, "ovu_min": 400},
        7: {**base, "lg": 4, "br": {"on": False, "up": True, "before": 40, "after": 300}, "n": "G Seven", "sq": 10, "pos": "Winger"},
    }


def test_form_ticks_are_alternatives():
    s = _sig()
    assert pp.form_matches(s[1], ("f5",)) and not pp.form_matches(s[2], ("f5",))
    assert pp.form_matches(s[3], ("f5", "rise"))
    assert pp.form_matches(s[7], ("up",)) and not pp.form_matches(s[7], ("br",))


def test_ranked_players_keep_their_season_rank_within_their_league():
    pool = pd.DataFrame({"player_id": [2, 1, 3, 9], "competition_id": [4, 4, 4, 5], "league": ["L1", "L1", "L1", "L2"]})
    out = pp.apply_form(pool, _sig(), ("f5", "rise"))
    assert out["player_id"].tolist() == [1, 3]
    assert out["_season_rank"].tolist() == [2, 3]          # their places before the form filter
    assert out["_form"].tolist() == ["Top 20% in 4 of last 5 games", "Rising: 40% → 70% (last 5 games vs 5 before)"]


def test_in_form_not_ranked_yet_by_strong_games_then_score():
    rows = pp.form_unranked(_sig(), ("f5",), position="Winger", competition_id=4, clubs={10: "Orient", 11: "Bolton"})
    assert [r["name"] for r in rows] == ["E Five", "D Four"]   # 5 strong games, then 3; no centre back
    assert rows[0] == {"player_id": 5, "competition_id": 4, "name": "E Five", "club": "Orient", "minutes": 250,
                       "score": 2.9, "form": "Top 20% in 5 of last 5 games"}


def test_the_players_page_offers_the_form_ticks_and_the_second_list():
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    html = (root / "templates" / "players.html").read_text()
    assert 'id="form-ticks"' in html and "In form, not ranked yet" in html
    assert "3+ of last 5 games in the top 20%" in html and "More minutes, any age" in html
    js = (root / "static" / "js" / "players.js").read_text()
    assert "q.append('form', k)" in js and "'form']" in js
