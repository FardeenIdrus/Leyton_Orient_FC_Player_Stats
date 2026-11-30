"""SkillCorner -> our players (owner 2026-11-30, N32 item 1, option A).

1. The exact-name-within-league rescue took its names from the legacy table (four English
   leagues, 2024/25-2025/26 only), so for 2026/27 and every other league it never ran -- e.g.
   Ethan Pye (Stockport): SkillCorner DOB 2003-01-27, ours 2003-11-27, no physical data. The
   SkillCorner name index now also holds every league season's squad players.
2. A manual list (data/reference/skillcorner_links.csv, kept out of git) for the cases no rule can safely make,
   keyed by SkillCorner's own player id. Every row is checked by a person.
"""
import pandas as pd
import sqlalchemy as sa
from sqlalchemy.pool import StaticPool

from lofc.model import skillcorner_check as sc


def _ours():
    return pd.DataFrame({"player_id": [2000108491, 7], "player_name": ["Ethan Pye", "Harald Tangen"],
                         "birth_date": ["2003-11-27", "2001-01-03"]})


def _phys():
    return pd.DataFrame({"player_id": [660300, 54603], "player_name": ["Ethan Pye", "Harald Nilsen Tangen"],
                         "player_birthdate": ["2003-01-27", "2001-01-02"]})


def test_the_name_rule_matches_when_the_league_index_holds_the_name():
    no_list = pd.DataFrame(columns=["skillcorner_player_id", "player_id"])
    m = sc.match_to_ours(_phys(), _ours(), league_name_index={"ethan pye": 2000108491}, links=no_list)
    assert m.loc[0, "player_id_ours"] == 2000108491
    assert pd.isna(m.loc[1, "player_id_ours"])                         # not the same name: no rule


def test_a_manual_link_matches_by_skillcorner_id_and_keeps_that_id():
    links = pd.DataFrame({"skillcorner_player_id": [54603], "player_id": [7]})
    m = sc.match_to_ours(_phys(), _ours(), links=links)
    assert m.loc[1, "player_id_ours"] == 7 and m.loc[1, "sc_player_id"] == 54603
    assert pd.isna(m.loc[0, "player_id_ours"])                         # no name index given


def test_the_skillcorner_name_index_holds_this_seasons_squads_in_every_league():
    from lofc.model.build_neutral import skillcorner_name_index
    from lofc.store.models import Base
    e = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    pd.DataFrame({"player_id": [2000108491, 5, 6], "player_name": ["Ethan Pye", "Al Twin", "Al Twin"]}).to_sql(
        "players", e, if_exists="append", index=False)
    pd.DataFrame({"player_id": [2000108491, 5, 6], "competition_id": 4, "season_id": 319, "minutes": 900.0,
                  "impect_squad_id": 906, "team_name": "Stockport County"}).to_sql(
        "impect_squad_minutes", e, if_exists="append", index=False)
    idx = skillcorner_name_index(e, 4, 319)
    assert idx == {"ethan pye": 2000108491}                            # "Al Twin" twice: left out


def test_the_link_list_file_has_its_columns():
    links = sc.load_links()
    assert {"skillcorner_player_id", "player_id"} <= set(links.columns)


def test_the_link_list_has_one_row_per_skillcorner_player():
    links = sc.load_links()
    assert links["skillcorner_player_id"].is_unique


def test_the_link_list_lives_beside_the_impect_list_out_of_git():
    from pathlib import Path
    from lofc.config import settings
    assert sc.LINKS_PATH == Path(settings.reference_data_dir) / "skillcorner_links.csv"
    assert "data/reference/skillcorner_links.csv" in Path(".gitignore").read_text()
