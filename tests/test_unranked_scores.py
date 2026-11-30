"""Scores for players under the ranking minutes (owner 2026-11-30, N32 item 2): 180+ minutes up
to the ranking minutes (450; PL2 270). Each metric is placed AGAINST the ranked players at his
position in his league (midfield fallback as usual) WITHOUT joining them, so no ranked player's
percentile or rating moves; then the same bands, weights and Overall. A ranked pool under 10
gives no score (the honesty rule). Never a rank; never read by any ranking."""
import pandas as pd
import pytest

from lofc.model import club_framework as cf
from lofc.model import scorecard as sc


def _neutral(extra=None):
    rows = [{"player_id": i, "competition_id": 4, "season_id": 319, "position_group": "Winger",
             "minutes": 900.0, "rankable": True, "goals_p90": float(i), "turnovers_p90": float(i)}
            for i in range(1, 11)]
    rows += extra or []
    return pd.DataFrame(rows)


def _young(pid=99, minutes=272.0, goals=7.5, comp=4):
    return {"player_id": pid, "competition_id": comp, "season_id": 319, "position_group": "Winger",
            "minutes": minutes, "rankable": False, "goals_p90": goals, "turnovers_p90": goals}


def test_his_metric_sits_among_the_ranked_players_without_joining_them():
    n = _neutral([_young()])
    u = sc.unranked_percentiles(n)
    # 7.5 is above 7 of the 10 ranked values: mid-rank 7.5 among 11 -> (7.5 - 0.5) / 11
    assert u.loc[(99, 4, 319, "Winger"), "goals_p90"] == pytest.approx(7 / 11 * 100)
    # lower is better (turnovers): inverted, as for the ranked players
    assert u.loc[(99, 4, 319, "Winger"), "turnovers_p90"] == pytest.approx(100 - 7 / 11 * 100)
    # the ranked players' own percentiles are exactly what they were without him
    pd.testing.assert_frame_equal(sc.metric_percentiles(n), sc.metric_percentiles(_neutral()))


def test_under_180_minutes_or_a_thin_ranked_pool_gets_no_score():
    n = _neutral([_young(pid=98, minutes=150.0)])
    assert sc.unranked_percentiles(n).empty
    thin = pd.concat([_neutral().head(6), pd.DataFrame([_young()])], ignore_index=True)
    assert sc.unranked_percentiles(thin).empty                       # 6 ranked wingers < 10


def test_unranked_scorecards_use_the_club_formula():
    out = sc.unranked_scorecards(_neutral([_young()]))
    r = out.set_index("player_id").loc[99]
    assert r["minutes"] == 272.0 and pd.notna(r["objective_composite"])
    assert r["performance_band"] == r["objective_composite"]          # no physical data here
    assert 99 not in set(sc.build_scorecards(_neutral([_young()]))["player_id"])   # never ranked


def test_the_player_page_lines():
    from lofc.core.card import too_few_line, unranked_line
    assert unranked_line(272.4, 4) == "Based on 272 minutes. Not ranked (450+ needed)."
    assert unranked_line(200, 903) == "Based on 200 minutes. Not ranked (270+ needed in Premier League 2)."
    assert too_few_line() == "Too few minutes to score (180 needed)."


def test_the_searched_player_line_uses_his_leagues_minutes():
    from lofc.dashboard.search_target import search_caption
    assert search_caption("not_rated", True, 200, competition_id=903) == "Not rated: under 270 minutes"
    assert search_caption("not_rated", True, 300, competition_id=903) == \
        "Not rated: too few peers in his league and position"
    assert search_caption("not_rated", True, 300) == "Not rated: under 450 minutes"


def test_fixtures_shows_an_unranked_score_with_its_minutes_and_never_filters_on_it():
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "${p.ovu_min} min, not ranked" in js
    ok = js[js.index("function playerOk"):js.index("// a player's reasons")]
    assert "ovu" not in ok                                 # filters use the ranked score only (D2)
