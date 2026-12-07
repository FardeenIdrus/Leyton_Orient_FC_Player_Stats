"""Player page ranks and Impect score rows on the REAL database (skipped without one).
Aaron Drinan, League Two Centre Forward 2026/27 -- figures checked by hand 2026-12-07."""
import pytest
from sqlalchemy import create_engine

from lofc.config import settings
from lofc.core import card as C

DRINAN, L2, SEASON = 47357, 5, 319


@pytest.fixture(scope="module")
def card():
    try:
        e = create_engine(settings.database_url)
        e.connect().close()
    except Exception:
        pytest.skip("no database")
    out = C.build_card(e, DRINAN, L2, SEASON)
    if out is None:
        pytest.skip("Drinan 2026/27 not in this database")
    return out


def test_performance_and_physical_carry_their_league_rank(card):
    R = card["rating"]
    assert R["overall"]["rank_text"].endswith("of 39 in this league")
    assert R["performance"]["rank_text"].endswith("of 39 in this league")
    assert R["physical"]["rank_text"].endswith("of 39 in this league")


def test_impect_rows_are_impect_offensive_defensive_with_rank_and_better_than(card):
    I = card["impect"]
    assert [t["label"] for t in I["tiles"]] == ["IMPECT", "Offensive IMPECT", "Defensive IMPECT"]
    for t in I["tiles"]:
        assert t["rank_text"].startswith("Rank ") and t["rank_text"].endswith(" of 39")
        assert t["better_text"].startswith("Better than ")
        assert 0 <= t["bar_pct"] <= 100
    assert I["pool_line"] == "vs League Two Centre Forwards, 450+ min (39 players)"
