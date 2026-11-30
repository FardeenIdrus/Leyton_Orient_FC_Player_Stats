"""PL2 is ranked from 270 minutes, every other league from 450 (owner 2026-11-30, N32 item 3;
all PL2 seasons, D1). One rule, in the league registry; every message that names the
minutes uses the league's own number. The 10-player pool minimum is unchanged."""
import pandas as pd

from lofc import leagues


def test_one_rule_270_for_pl2_450_elsewhere():
    assert leagues.rank_minutes(903) == 270
    assert leagues.rank_minutes(4) == 450 and leagues.rank_minutes(10189) == 450
    assert leagues.rank_minutes(league="Premier League 2") == 270
    assert leagues.rank_minutes(league="League One") == 450
    assert leagues.rank_minutes() == 450                              # unknown: the general rule


def test_ranked_is_decided_by_the_league_rule():
    import inspect
    from lofc.ingest import impect_translate
    src = inspect.getsource(impect_translate)
    assert "rank_minutes(competition_id)" in src and "MINUTES_FLOOR" not in src.split("def ")[-1]


def test_players_minutes_filter_left_at_default_uses_each_leagues_rule():
    from lofc.core.players_pool import minutes_mask
    c = pd.DataFrame({"competition_id": [903, 903, 4, 4], "minutes": [300, 200, 300, 500]})
    assert minutes_mask(c, 450).tolist() == [True, False, False, True]   # the default: per league
    assert minutes_mask(c, 900).tolist() == [False, False, False, False]  # a chosen number: for all
    assert minutes_mask(c, 280).tolist() == [True, False, False, True]    # never under a league's rule


def test_messages_name_the_leagues_own_minutes():
    from lofc.core.card import not_rated_line, thin_pool_size
    from lofc.core.squad import unrated_text
    assert not_rated_line(6, "Winger", "Premier League 2") == \
        "Not rated: only 6 Wingers in Premier League 2 with 270+ minutes (needs 10)."
    assert not_rated_line(6, "Winger", "League One") == \
        "Not rated: only 6 Wingers in League One with 450+ minutes (needs 10)."
    assert unrated_text(300, 903) == "Not rated: too few peers in his league"
    assert unrated_text(200, 903) == "Not rated: under 270 minutes"
    assert unrated_text(300, 4) == "Not rated: under 450 minutes"
    # a 300-minute PL2 player in a pool of 6 is a thin pool, not "too few minutes"
    assert thin_pool_size("not_rated", 6, 300, competition_id=903) == 6
    assert thin_pool_size("not_rated", 6, 300, competition_id=4) is None


def test_players_page_accepts_minutes_from_270():
    from lofc.core.players_pool import minutes_bounds
    import inspect
    from lofc.web.api import players
    assert minutes_bounds()["min"] == 270 and minutes_bounds()["default"] == 450
    assert '_num(g("min_minutes"), 270,' in inspect.getsource(players)


def test_the_player_page_says_how_many_minutes_his_league_needs():
    from lofc.core.card import not_scored_line
    assert not_scored_line(4) == "Not enough minutes yet to be scored this season (450 needed)."
    assert not_scored_line(903) == "Not enough minutes yet to be scored this season (270 needed in Premier League 2)."
    assert not_scored_line(None) == "Not enough minutes yet to be scored this season (450 needed)."
