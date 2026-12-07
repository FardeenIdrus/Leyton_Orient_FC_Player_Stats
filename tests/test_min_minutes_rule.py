"""Owner 2026-12-04 (N38, option B): a game of 20+ minutes counts everywhere -- player page,
Watchlist, Fixtures form / rising / standouts, Home -- one rule, one constant."""
import pandas as pd

from lofc.core import fixtures as fx
from lofc.core import game_performances as gp
from lofc.ingest import impect_matches as im
from lofc.model import game_scoring as gs


def test_one_rule_of_20_minutes():
    assert im.MIN_MINUTES == 20
    assert gp.MIN_MINUTES is im.MIN_MINUTES and gs.MIN_MINUTES is im.MIN_MINUTES and fx.MIN_MINUTES is im.MIN_MINUTES


def test_a_25_minute_game_counts_and_a_15_minute_one_does_not():
    club = pd.DataFrame({"match_id": [1, 1, 1], "player_id": [7.0, 8.0, 9.0],
                         "minutes": [25, 15, 90], "overall_pct": [91.0, 99.0, 50.0]})
    assert fx.game_scores(club) == {(1, 7): 91, (1, 9): 50}
    assert fx.standouts(club) == {1: [{"pid": 7, "pct": 91}]}
    games = pd.DataFrame({"minutes": [25, 15], "scheduled_at": pd.to_datetime(["2026-11-01", "2026-11-08"]),
                          "impect_pct": [85.0, 99.0]})
    assert gp.last_five(games) == [85]


def test_the_web_caches_follow_the_per_game_tables():
    """A rebuild of the per-game scores alone (N38) must reach Fixtures and Home: the web
    caches are keyed on these tables' writes too."""
    from lofc.dashboard import loaders as L
    assert {"player_match_scores", "player_match_club"} <= set(L._WEB_TABLES)
