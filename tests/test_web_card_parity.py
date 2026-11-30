"""The web card's numbers are the Streamlit card's, on the REAL database (skipped without one).

The Streamlit side is exercised the way the live page does it: the row the card receives is the
Players pool's row (`core.players_pool.build_pool`, the lifted `app.py` pool), the header text
is `player_header`'s own HTML, the rank is `scorecard.rank_in_pool`, the season table is
checked against `player_scorecards` read straight from SQL (not through the card's own code),
and the squad section is checked for internal consistency (its rank, its median line)."""
import html
import re

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine

from lofc.config import settings

# (label, player_id, competition_id, season_id)
CASES = [
    ("winger", 39154, 5, 318),
    ("centre forward", 47357, 5, 318),
    ("goalkeeper", 44875, 3, 318),
    ("2024/25, no physical data", 39154, 5, 317),
    ("2026/27", 47357, 5, 319),
    ("Leyton Orient player", 24835, 4, 318),
    ("loanee at Orient", 391964, 903, 318),
    ("scout reports", 52132, 3, 318),
    ("injuries, two leagues", 3581, 3, 318),
]
IDS = [c[0] for c in CASES]


@pytest.fixture(scope="module")
def engine():
    try:
        e = create_engine(settings.database_url)
        e.connect().close()
    except Exception:
        pytest.skip("no database")
    return e


@pytest.fixture(scope="module")
def cards(engine):
    from lofc.core import card
    out = {}
    for label, p, c, s in CASES:
        out[label] = card.build_card(engine, p, c, s)
    return out


def _plain(markup: str) -> str:
    markup = re.sub(r"<style>.*?</style>", "", markup, flags=re.S)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))).strip()


def _same(a, b):
    if a is None or (isinstance(a, float) and np.isnan(a)):
        return b is None or (isinstance(b, float) and np.isnan(b))
    if isinstance(a, (float, np.floating)) and not isinstance(b, (str, bool)):
        return b is not None and abs(float(a) - float(b)) < 1e-9
    return a == b


@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_card_exists_and_has_every_section(cards, label, p, s, c):
    d = cards[label]
    assert d is not None
    assert set(d) >= {"meta", "header", "rating", "season_by_season", "current_form", "style",
                      "season_output", "impect", "performance", "packing_zones", "receptions",
                      "physical", "scout_reports", "availability"}
    assert "scout_assessment" not in d and "assess_url" not in d["header"]
    assert d["meta"]["player_id"] == p and d["meta"]["season_id"] == s


def test_unknown_player_season_is_none(engine):
    from lofc.core import card
    assert card.build_card(engine, 1, 1, 318) is None


def _no_leaked_blank(x, path="$"):
    """Blanks are null in the JSON: never the text None / nan / NaN / undefined."""
    if isinstance(x, dict):
        for k, v in x.items():
            _no_leaked_blank(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            _no_leaked_blank(v, f"{path}[{i}]")
    elif isinstance(x, str):
        assert not re.fullmatch(r"\s*(None|nan|NaN|undefined|null)\s*", x), path
    elif isinstance(x, float):
        assert np.isfinite(x), path


@pytest.mark.parametrize("label", IDS)
def test_json_has_no_leaked_blanks_and_serialises(cards, label):
    import json
    json.dumps(cards[label], allow_nan=False)
    _no_leaked_blank(cards[label])


# --- the card's input row = the Players pool's row ----------------------------------------------
@pytest.mark.parametrize("label,p,c,s", [x for x in CASES if x[0] in
                                         ("winger", "centre forward", "goalkeeper", "scout reports",
                                          "Leyton Orient player", "2024/25, no physical data")],
                         ids=lambda v: v if isinstance(v, str) else None)
def test_row_equals_the_players_pool_row(label, p, c, s):
    from lofc.core import card
    from lofc.core.players_pool import PoolFilters, build_pool
    row, lens, reason = card.card_row(p, c, s)
    pos = row["position_group"]
    pool = build_pool(PoolFilters(season_id=s, position=pos)).pool
    hit = pool[(pool["player_id"] == p) & (pool["competition_id"] == c)]
    if hit.empty:
        pytest.skip("not in the ranked pool (not rated)")
    srow = hit.iloc[0]
    assert reason == "ok"
    for col in ["objective_composite", "performance_band", "physical_band", "financial_band",
                "resale_band", "psychological_band", "medical_band", "veto", "below_min_composite",
                "peer_count", "market_value_eur", "fair_value_eur", "estimated_weekly_wage_gbp",
                "wage_ceiling_gbp", "style_label", "age", "foot", "height_cm", "nationality",
                "minutes", "team_name", "league", "contract_until", "tm_player_id"]:
        if col in srow.index:
            assert _same(row.get(col), srow[col]) or (pd.isna(row.get(col)) and pd.isna(srow[col])), col
    for col in [x for x in srow.index if x.startswith("fit.")]:
        assert _same(row.get(col), srow[col]) or (pd.isna(row.get(col)) and pd.isna(srow[col])), col


# --- rating tiles + rank ---------------------------------------------------------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_rating_tiles_and_rank_match_the_scorecard(cards, label, p, c, s):
    from lofc.dashboard import loaders as L
    from lofc.model import scorecard as sc
    from lofc.model.score import POSITION_ROLE  # noqa: F401
    d = cards[label]
    stored = L._stored_scorecards(s)
    mine = stored[(stored["player_id"] == p) & (stored["competition_id"] == c)
                  & (stored["archetype"] == "All Metrics")]
    pos = d["meta"]["position"]
    pool = stored[(stored["archetype"] == "All Metrics") & (stored["competition_id"] == c)
                  & (stored["position_group"] == pos)]
    rated = (not mine.empty and pd.notna(mine.iloc[0]["objective_composite"])
             and not sc.pool_is_thin(len(pool)))
    R = d["rating"]
    if not rated:
        assert R["overall"]["value"] is None and R["overall"]["rank_text"] is None
        assert R["not_rated"]
        return
    r = mine.iloc[0]
    assert R["overall"]["value"] == pytest.approx(float(r["objective_composite"]))
    assert R["performance"]["value"] == pytest.approx(float(r["performance_band"]))
    assert (R["physical"]["value"] is None) == pd.isna(r["physical_band"])
    # "Nth of M": rank among the same league, season, position (ties share the better place)
    ranked = pool[pool["objective_composite"].notna()]
    rank = int((ranked["objective_composite"] > r["objective_composite"]).sum()) + 1
    assert R["overall"]["rank_text"].startswith(f"{rank}") and f"of {len(ranked)} in this league" in R["overall"]["rank_text"]
    assert R["not_rated"] is None


# --- header: the Streamlit header's own HTML says the same -------------------------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_header_matches_player_header_html(cards, label, p, c, s):
    from lofc.core import card
    from lofc.dashboard import loaders as L
    from lofc.dashboard import player_header
    d = cards[label]["header"]
    row, _, _ = card.card_row(p, c, s)
    shares = L.load_position_shares(p, c, s)
    loan = L.load_loan_for_player(p)
    hrow = player_header.with_current_club(row, L.load_current_clubs())
    page = player_header.build(hrow, shares, loan)
    text = _plain(page)
    assert d["name"] in text
    assert player_header.club_text(row.get("team_name") or "", hrow.get("current_club")) == d["club_text"]
    for cell in d["register"]:
        assert f"{cell['label']} {cell['value'] or 'not recorded'}" in text, cell
    strip = _plain(player_header.status_strip(row, loan))
    chips = ["".join(t for t, _ in d["contract"]["parts"])] + (
        ["".join(t for t, _ in d["loan"]["parts"])] if d["loan"] else [])
    assert strip == " ".join(chips)
    m = d["minutes_by_position"]
    bar = _plain(player_header.minutes_bar(shares, d["position"]))
    if m is None:
        assert bar == ""
    else:
        assert " · ".join(f"{x['position']} {x['share_pct']:.0f}%" for x in m["segments"]) in bar
        assert (m["goals_line"] or "") in bar


# --- season by season: against player_scorecards read straight from SQL --------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_season_by_season_matches_sql(engine, cards, label, p, c, s):
    from lofc.dashboard import loaders as L
    from lofc.dashboard.tabs.players import whole_minutes
    sbs = cards[label]["season_by_season"]
    traj = L.load_trajectory()
    traj = traj[traj["player_id"] == p]
    if len(traj) < 2:
        assert sbs["table"] is None and sbs["empty"]
        return
    t = sbs["table"]
    col = {name: i for i, name in enumerate(t["columns"])}
    assert len(t["rows"]) == len(traj)
    sc = pd.read_sql("SELECT player_id, competition_id, season_id, objective_composite, "
                     "performance_band, physical_band FROM player_scorecards "
                     "WHERE archetype = 'All Metrics'", engine)
    # a season in which NOBODY has a physical band: its Overall is blank (the owner's rule)
    rated = sc[sc["objective_composite"].notna()].groupby("season_id").size()
    phys = sc[sc["physical_band"].notna()].groupby("season_id").size()
    no_phys = {int(x) for x in rated.index if int(phys.get(x, 0)) == 0}
    for (_, tr), row in zip(traj.iterrows(), t["rows"]):
        assert row[col["Minutes"]] == whole_minutes(tr["minutes"])
        hit = sc[(sc["player_id"] == p) & (sc["competition_id"] == tr["competition_id"])
                 & (sc["season_id"] == tr["season_id"])]
        for name, src in (("Overall", "objective_composite"), ("Performance", "performance_band"),
                          ("Physical", "physical_band")):
            want = None if hit.empty or pd.isna(hit.iloc[0][src]) else round(float(hit.iloc[0][src]), 2)
            if name == "Overall" and int(tr["season_id"]) in no_phys:
                want = None
            got = row[col[name]]
            assert (got is None and want is None) or got == pytest.approx(want), (tr["season_name"], name)
    assert "no comparison possible" in sbs["note"]
    if no_phys & {int(x) for x in traj["season_id"]}:
        assert "no physical data" in sbs["note"]


def test_2024_25_card_has_no_physical_and_says_so(cards):
    d = cards["2024/25, no physical data"]
    assert d["rating"]["physical"]["value"] is None
    assert "2024/25" in d["season_by_season"]["note"] and "no physical data" in d["season_by_season"]["note"]
    assert d["physical"]["in_rating"] is None and d["physical"]["gap"]


# --- current form: SQL ---------------------------------------------------------------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_current_form_matches_sql(engine, cards, label, p, c, s):
    cf_ = cards[label]["current_form"]
    live = settings.live_season_id
    rows = pd.read_sql("SELECT minutes, goals_p90, assists_p90 FROM player_metrics_neutral "
                       "WHERE player_id = %(p)s AND season_id = %(s)s", engine, params={"p": p, "s": live})
    if rows.empty:
        assert cf_["tiles"] is None and cf_["empty"].startswith("No 2026/27 appearances")
        return
    half = lambda v: int(float(v) + 0.5)
    mins = half(rows["minutes"].fillna(0).sum())
    goals = half((rows["goals_p90"].fillna(0) * rows["minutes"].fillna(0) / 90).sum())
    assists = half((rows["assists_p90"].fillna(0) * rows["minutes"].fillna(0) / 90).sum())
    assert [t["value"] for t in cf_["tiles"]] == [f"{mins:,}", str(goals), str(assists)]


# --- percentiles ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_percentiles_are_the_scorecard_percentiles(cards, label, p, c, s):
    from lofc.dashboard import loaders as L
    d = cards[label]["performance"]
    pf = L.load_scorecard_percentiles(s)
    mine = pf[(pf["player_id"] == p) & (pf["competition_id"] == c) & (pf["season_id"] == s)]
    t = d["table"]
    if t is None:
        return
    assert not mine.empty
    r = mine.iloc[0]
    from lofc.dashboard.labels import LABELS
    by_label = {LABELS[m]: m for m in pf.columns if m in LABELS}
    ci = {n: i for i, n in enumerate(t["columns"])}
    for row in t["rows"]:
        pct = row[ci["Percentile"]]
        m = by_label.get(row[ci["Metric"]])
        if pct is None:
            continue
        if m is not None:
            assert pct == round(float(r[m]))
    prof = d["profile"]
    if prof:
        for m, v in zip(prof["metrics"], prof["player"]):
            assert v == pytest.approx(float(r[m]))


# --- playing style ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_style_fits_are_the_rows_fits(cards, label, p, c, s):
    from lofc.core import card
    from lofc.model.styles import style_pills
    row, _, _ = card.card_row(p, c, s)
    st = cards[label]["style"]
    pills = style_pills(row)
    shown = st["pills"]["strong"] + [f"{x} (leans)" for x in st["pills"]["leans"]]
    if shown:
        assert shown == pills
    if st["fit"]:
        for g in st["fit"]["groups"]:
            for x in g["styles"]:
                assert x["fit"] == pytest.approx(float(row[f"fit.{x['style']}"]))


# --- scouting ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_scout_reports_match_sql(engine, cards, label, p, c, s):
    n = int(pd.read_sql("SELECT COUNT(*) n FROM scout_reports WHERE player_id = %(p)s "
                        "AND missing_since IS NULL", engine, params={"p": p})["n"][0])
    S = cards[label]["scout_reports"]
    assert len(S["reports"]) == n
    assert sum(v["count"] for v in S["verdicts"]) <= n
    assert (S["empty"] is not None) == (n == 0)
    if n:
        assert S["heading"] == f"Scout reports ({n})" and S["open_single"] == (n == 1)


def test_player_with_reports_has_them_attributed(cards):
    S = cards["scout reports"]["scout_reports"]
    assert len(S["reports"]) >= 2 and all(r["title"][0][1] for r in S["reports"])   # scout in bold


# --- availability -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("label,p,c,s", CASES, ids=IDS)
def test_availability_matches_the_evidence_module(engine, cards, label, p, c, s):
    from lofc.dashboard import evidence
    from lofc.model.medical import AVAILABILITY_SEASONS, availability_with_evidence, games_missed_in_window
    A = cards[label]["availability"]
    inj = evidence.load_for_player(engine, p)
    assert A["n_spells"] == len(inj)
    window = evidence.resolve_window(s)
    assert A["window"] == (list(window) if window else None)
    if window:
        row = pd.read_sql("SELECT minutes FROM player_metrics_neutral WHERE player_id=%(p)s AND "
                          "competition_id=%(c)s AND season_id=%(s)s", engine, params={"p": p, "c": c, "s": s})
        minutes = int(row["minutes"][0]) if len(row) and pd.notna(row["minutes"][0]) else None
        missed = games_missed_in_window(inj, s)
        ev = availability_with_evidence(inj, missed, c, minutes, seasons=AVAILABILITY_SEASONS, minutes_seasons=1)
        # Text rule (2.36): the same facts in short form -- the window in the figure's label,
        # the status line only when the figure needs one, the league coverage in one line.
        from lofc.core import card as C
        from lofc.store.injuries import COVERAGE
        assert A["caption"] == C.availability_line(ev)
        assert A["tiles"][0]["label"] == C.availability_label(window)
        assert A["tiles"][0]["value"] == ("—" if ev.value is None else f"{ev.value:.0%}")
        assert A["coverage"] == C.coverage_line(COVERAGE.get(c))
    if len(inj):
        if window:
            spells = evidence.spell_rows(inj, window)
            assert A["in_window"]["heading"].endswith(f"{int(spells['in_window'].sum())} spell"
                                                       + ("" if int(spells["in_window"].sum()) == 1 else "s"))
    else:
        assert A["empty"]


# --- physical / zones / impect, against the stored values --------------------------------------------------
def test_physical_distance_is_the_stored_value(engine, cards):
    d = cards["winger"]["physical"]
    row = pd.read_sql("SELECT distance_p90 FROM player_metrics_neutral WHERE player_id=39154 AND "
                      "competition_id=5 AND season_id=318", engine)
    v = float(row["distance_p90"][0])
    names = [r[0] for r in d["in_rating"]["rows"] + (d["other"]["rows"] if d["other"] else [])]
    first = next(r for r in d["in_rating"]["rows"] + d["other"]["rows"] if r[0].startswith("Distance"))
    assert first[1] == f"{v:.1f}" and names


def test_goalkeeper_has_no_physical_gap_line_and_no_output_tiles_for_goals(cards):
    d = cards["goalkeeper"]
    assert d["physical"]["gap"] is None
    labels = [t["label"] for t in d["season_output"]["tiles"]]
    assert "Goals" not in labels and "Minutes" in labels


def test_zone_values_follow_the_unit_rules(engine, cards):
    z = cards["winger"]["packing_zones"]
    assert z and [m["label"] for m in z["value_modes"]] == ["Per match", "Per 90", "Season total"]
    raw = pd.read_sql("SELECT metric, value_p90, total FROM player_detail_metrics WHERE player_id=39154 "
                      "AND competition_id=5 AND season_id=318 AND (metric='zone.total_touches.AM' "
                      "OR metric LIKE 'meta.%%')", engine)
    am = raw[raw["metric"] == "zone.total_touches.AM"].iloc[0]
    cell = z["measures"]["total_touches"]["cells"]["AM"]
    assert cell["per_90"] == f"{float(am['value_p90']):.1f}" and cell["season_total"] == f"{float(am['total']):.0f}"
    matches = float(raw[raw["metric"].str.startswith("meta.")].iloc[0]["total"])
    assert cell["per_match"] == f"{float(am['total']) / matches:.1f}"


# --- Against our <position>s: internal consistency ----------------------------------------------------------------
def _squad(engine, p, c, s, season=None):
    from lofc.core import card, squad
    row, lens, _ = card.card_row(p, c, s)
    return card.clean(squad.section(p, str(row["player_name"]), row["position_group"],
                                    season or s, lens, row.get("birth_date"), row.get("contract_until")))


@pytest.mark.parametrize("label,p,c,s", [x for x in CASES if x[0] != "goalkeeper"], ids=lambda v: v if isinstance(v, str) else None)
def test_squad_rank_is_counted_from_its_own_table(engine, label, p, c, s):
    S = _squad(engine, p, c, s)
    if S["empty"] or S["not_compared"]:
        return
    rows = S["table"]
    assert rows[0]["is_target"] and not any(r["is_target"] for r in rows[1:])
    # only ours in HIS league are ranked (owner decision 2B); the rest are tagged
    ours = [r["overall"] for r in rows[1:] if r["overall"] is not None and not r["elsewhere"]]
    for r in rows[1:]:
        if r["overall"] is not None and r["league"] != rows[0]["league"]:
            assert r["elsewhere"] == f"Rated in {r['league']}"
    if rows[0]["overall"] is None:
        assert S["verdict"]["rank_text"] == "—"
    else:
        rank = 1 + sum(1 for x in ours if x > rows[0]["overall"])
        assert S["verdict"]["rank"] == rank and S["verdict"]["of"] == len(ours) + 1
    assert S["verdict"]["our_best"] == (max(ours) if ours else None)
    # unrated rows say why, in words; rated rows have all three chips
    for r in rows:
        assert (r["unrated"] is None) == (r["overall"] is not None)


def test_orient_player_is_compared_with_the_others_not_himself(engine):
    S = _squad(engine, 24835, 4, 318)           # Aaron Connolly, a current Orient centre forward
    assert S["target_is_ours"] and S["title"].startswith("Against our other ")
    assert "Connolly" not in " ".join(r["name"] for r in S["table"][1:])
    assert S["table"][0]["name"] == "Aaron Connolly"


def _raw_at(engine, pid, sid, position, cols):
    """A player's raw values that season on his most-minutes row AT `position` (straight from
    player_metrics_neutral), or None when he has no row there."""
    r = pd.read_sql(f"SELECT competition_id, {', '.join(cols)} FROM player_metrics_neutral "
                    "WHERE player_id=%(p)s AND season_id=%(s)s AND position_group=%(g)s "
                    "ORDER BY minutes DESC NULLS LAST LIMIT 1", engine,
                    params={"p": int(pid), "s": int(sid), "g": position})
    return None if r.empty else r.iloc[0]


def test_matrix_is_each_players_raw_value_at_the_position(engine):
    """Every cell of "Every metric, player by player" is that player's stored raw value on his
    row at the card's position, formatted in the metric's unit (owner 2026-11-20)."""
    from lofc.core import squad
    from lofc.dashboard import compare_tables as ct
    r = pd.read_sql("SELECT s.player_id FROM player_scorecards s JOIN player_metrics_neutral n "
                    "USING (player_id, competition_id, season_id, position_group) WHERE "
                    "s.season_id=319 AND s.competition_id=4 AND s.position_group='Centre Forward' "
                    "AND s.archetype='All Metrics' AND n.team_name <> 'Leyton Orient' "
                    "ORDER BY n.minutes DESC LIMIT 1", engine)
    pid = int(r.iloc[0, 0])
    S = _squad(engine, pid, 4, 319)
    M = S["metrics"]
    assert M and M["note"] == "Raw values, each in his own league"
    ids = {r_["name"]: None for r_ in S["table"]}
    ours = squad.ours_at(squad.squad(), "Centre Forward")
    id_of = dict(zip(ours["player_name"], ours["player_id"])) | {S["table"][0]["name"]: pid}
    key_of = {ct.row_label(m): m for m in squad.cf.PHYSICAL_METRICS["Centre Forward"]}
    from lofc.dashboard import compare_tables as ct2
    for m, _t in ct2.rating_metrics("Centre Forward", "All Metrics"):
        key_of[ct.row_label(m)] = m
    checked = 0
    for sec in M["sections"]:
        for row in sec["rows"]:
            m = key_of[row["label"]]
            for pl, cell in zip(M["players"], row["cells"]):
                got = _raw_at(engine, id_of[pl["name"]], 319, "Centre Forward", [m])
                want = None if got is None or pd.isna(got[m]) else ct.format_value(m, got[m])
                assert cell["value"] == want, (pl["name"], m)
                checked += 1
    assert checked > 20 and len(M["players"]) >= 2 and ids


def test_orient_is_matched_by_squad_id_not_by_substring(engine):
    from lofc.core import squad
    q = squad.squad()
    names = pd.read_sql("SELECT player_id, club_name, impect_squad_id FROM player_current_club "
                        "WHERE player_id = ANY(%(i)s)", engine,
                        params={"i": [int(x) for x in q["player_id"]]})
    assert all(squad.is_orient_club(n, sid) for n, sid in zip(names["club_name"], names["impect_squad_id"]))
    assert not names["club_name"].str.contains("Lorient", case=False).any()


def test_loanee_is_labelled_as_a_loan_in_our_squad_table(engine):
    S = _squad(engine, 24835, 4, 318)
    notes = [r["note"] for r in S["table"][1:] if r["note"]]
    assert any(n.startswith("On loan from ") for n in notes) or any(n.startswith("Joined from") for n in notes)


# --- "Rank as" lens: the same rows the Players page ranks from --------------------------------------
def test_rank_as_lens_equals_the_players_lens_ranking(engine):
    from lofc.core import card
    from lofc.dashboard import loaders as L
    lens = "Direct & 1v1 Specialist"
    d = card.build_card(engine, 39154, 5, 318, rank_as=lens)
    assert d["meta"]["rank_as"] == lens and d["rating"]["overall"]["label"] == f"Composite ({lens})"
    ranking = L.load_scorecards_archetype("Winger", lens, 318)
    r = ranking[(ranking["player_id"] == 39154) & (ranking["competition_id"] == 5)].iloc[0]
    assert d["rating"]["overall"]["value"] == pytest.approx(float(r["objective_composite"]))
    assert d["rating"]["performance"]["value"] == pytest.approx(float(r["performance_band"]))
    pool = ranking[(ranking["competition_id"] == 5) & (ranking["position_group"] == "Winger")
                   & ranking["objective_composite"].notna()]
    rank = int((pool["objective_composite"] > r["objective_composite"]).sum()) + 1
    assert d["rating"]["overall"]["rank_text"] == f"{rank}{'th' if 10 < rank % 100 < 14 else {1:'st',2:'nd',3:'rd'}.get(rank % 10, 'th')} of {len(pool)} in this league"


def test_a_lens_that_is_not_his_positions_is_ignored(engine):
    from lofc.core import card
    d = card.build_card(engine, 44875, 3, 318, rank_as="Direct & 1v1 Specialist")   # a goalkeeper
    assert d["meta"]["rank_as"] == "All Metrics" and d["meta"]["rank_as_options"] == ["All Metrics"]


def test_a_player_under_450_minutes_opens_with_a_score_but_no_rank(engine):
    """Owner 2026-11-30 (N32 item 2): his page used to be missing (no stored score). It now opens
    with a score for the minutes he has played, against the ranked players, and no rank."""
    from lofc.core import card
    d = card.build_card(engine, 24835, 4, 319)                    # 337 minutes in League One
    r = d["rating"]
    assert r["overall"]["rank_text"] in (None, "")
    assert r["not_rated"].startswith("Based on 337 minutes. Not ranked (450+ needed)")
    assert r["unranked"] is True and r["overall"]["value"] is not None


# --- thin peer pool (owner-approved 2026-11-09): no rating, percentiles say how many peers -----
def test_thin_pool_card_names_the_pool_size(engine):
    from lofc.core import card
    from lofc.model.scorecard import MIN_PEERS_FOR_RANKING
    # Harry Gathercole, a Winger in a thin pool (8 on 2026-11-16, grows in-season). Wingers have
    # no fallback pool; midfielders do (Benjamin Nygren, used here before, is now rated against
    # all Scottish Premiership midfielders -- test_midfield_pool_real.py).
    d = card.build_card(engine, 2000159726, 903, 319)
    n = d["meta"]["thin_pool"]
    if n is None:
        pytest.skip("the pool has reached the floor")
    assert 0 < n < MIN_PEERS_FOR_RANKING
    r = d["rating"]
    assert r["overall"]["value"] is None and r["performance"]["value"] is None
    assert r["physical"]["value"] is None and r["overall"]["rank_text"] is None
    league = d["meta"]["league"]
    mins = 270 if league == "Premier League 2" else 450          # PL2's own rule (owner 2026-11-30)
    assert r["not_rated"] == (f"Not rated: only {n} Wingers in {league} with {mins}+ minutes "
                              f"(needs {MIN_PEERS_FOR_RANKING}).")
    assert r["pool_tag"] is None and r["strengths"] is None
    assert d["performance"]["sub"] == f"Percentile vs {n} {league} Wingers · band 1–5"
    assert d["physical"]["sub"] == f"Percentile vs {n} {league} Wingers · rated physical metrics"
    assert d["physical"]["table_sub"] == f"SkillCorner · per 90 · percentile vs {n} {league} Wingers"
    # no percentile or band shown as if real (owner 2026-11-16)
    t = d["performance"]["table"]
    for col in ("Percentile", "Band"):
        i = t["columns"].index(col)
        assert all(row[i] is None for row in t["rows"])
    assert d["performance"]["profile"] is None and d["physical"]["radar"] is None


def test_a_rated_card_keeps_its_headings(engine):
    from lofc.core import card
    d = card.build_card(engine, 39154, 5, 318)
    league = d["meta"]["league"]
    assert d["meta"]["thin_pool"] is None and d["rating"]["not_rated"] is None
    assert d["performance"]["sub"] == f"Percentile vs {league} Wingers · band 1–5"
    assert d["performance"]["profile"]["sub"] == f"Percentile vs {league} Wingers"
    assert d["physical"]["sub"] == f"Percentile vs {league} Wingers · rated physical metrics"
    assert d["physical"]["table_sub"] == f"SkillCorner · per 90 · percentile vs {league} Wingers"


# --- "vs ours" in the two extra tables (All tracked metrics, Other physical metrics) ----------
def _expected_vs(engine, p, c, s, labels, names):
    """His raw value at his position minus the median raw value of our current players at the
    position, each on his own row there that season (any league), computed from the table."""
    import numpy as np
    from lofc.core import card as C, squad
    row, _, _ = C.card_row(p, c, s)
    pos = row["position_group"]
    keys = C.keys_by_label(labels, names)
    assert None not in keys
    his = pd.read_sql(f"SELECT {', '.join(keys)} FROM player_metrics_neutral WHERE "
                      "player_id=%(p)s AND competition_id=%(c)s AND season_id=%(s)s AND "
                      "position_group=%(g)s", engine,
                      params={"p": p, "c": c, "s": s, "g": pos}).iloc[0]
    ours = [int(i) for i in squad.ours_at(squad.squad(), pos, p)["player_id"]]
    vals = [v for v in (_raw_at(engine, i, s, pos, keys) for i in ours) if v is not None
            and v[keys].notna().any()]
    want = []
    for k in keys:
        xs = [float(v[k]) for v in vals if pd.notna(v[k])]
        want.append(squad.signed_gap(k, his[k], float(np.median(xs)) if xs else None))
    return want, C.vs_ours_help(pos, len(vals))


def _phys_names():
    from lofc.dashboard import detail_section as ds
    return {**{m: lbl for m, lbl in ds.PHASE_METRICS}, **{m: lbl for m, lbl, _ in ds.SPEED_METRICS}}


def test_all_tracked_has_raw_vs_ours(engine, cards):
    from lofc.dashboard.labels import LABELS
    A = cards["winger"]["performance"]["all_tracked"]
    want, help_ = _expected_vs(engine, 39154, 5, 318, [r[0] for r in A["rows"]], LABELS)
    assert A["vs_ours"] == want and any(v is not None for v in want)
    assert A["vs_ours_help"] == help_ == cards["winger"]["performance"]["vs_ours_help"]
    assert A["columns"] == ["Metric", "Source", "Season total", "Per 90 / rate", "Percentile"]
    assert "metrics" not in A


def test_other_physical_has_raw_vs_ours(engine, cards):
    O = cards["winger"]["physical"]["other"]
    want, help_ = _expected_vs(engine, 39154, 5, 318, [r[0] for r in O["rows"]], _phys_names())
    assert O["vs_ours"] == want and any(v is not None for v in want)
    assert O["vs_ours_help"] == help_ == cards["winger"]["physical"]["in_rating"]["vs_ours_help"]
    assert "metrics" not in O


def test_extra_tables_have_no_vs_ours_without_orient_values(engine, monkeypatch):
    from lofc.core import card, squad
    monkeypatch.setattr(squad, "orient_raw_median", lambda *a, **k: ({}, 0))
    d = card.build_card(engine, 39154, 5, 318)
    for t in (d["performance"]["all_tracked"], d["physical"]["other"]):
        assert t["rows"] and t["vs_ours"] is None and t["vs_ours_help"] is None


def test_extra_tables_keep_raw_vs_ours_for_a_thin_pool(engine, monkeypatch):
    """Raw values do not depend on the peer pool: a thin pool still gets "vs ours"."""
    from lofc.core import card
    monkeypatch.setattr(card, "thin_pool_size", lambda *a, **k: 8)
    d = card.build_card(engine, 39154, 5, 318)
    for t in (d["performance"]["all_tracked"], d["physical"]["other"]):
        assert t["rows"] and any(v is not None for v in t["vs_ours"])


def test_all_metrics_csv_is_unchanged_by_vs_ours(engine):
    from lofc.core import card
    from lofc.dashboard import loaders as L
    from lofc.dashboard.tabs import players as P
    name, text = card.scorecard_csv(engine, 39154, 5, 318, "metrics")
    row, _, _ = card.card_row(39154, 5, 318)
    want = P._full_stats_table(row, L.load_scorecard_percentiles(318), L.load_metric_values(318))
    assert text == want.to_csv(index=False)
    assert text.splitlines()[0] == "Metric,Source,Season total,Per 90 / rate,Percentile"


# --- owner decision 2B (2026-11-20): ratings compared only within his league ------------------
def _league_of(engine, pid, sid):
    """The league of a player's most-minutes row that season (the row the section uses)."""
    r = pd.read_sql("SELECT competition_id FROM player_metrics_neutral WHERE player_id=%(p)s "
                    "AND season_id=%(s)s ORDER BY minutes DESC NULLS LAST LIMIT 1", engine,
                    params={"p": int(pid), "s": int(sid)})
    return None if r.empty else int(r.iloc[0, 0])


def test_card_orient_median_is_only_ours_in_his_league(engine):
    """League Two winger (Dobra's 2025/26 league): the median is over our League Two wingers."""
    from lofc.core import squad
    ours = squad.ours_at(squad.squad(), "Winger")
    same = [int(i) for i in ours["player_id"] if _league_of(engine, i, 318) == 5]
    _, n = squad.orient_median("Winger", 318, exclude_player_id=39154, competition_id=5)
    assert 0 < n <= len(same) < len(ours)


def test_section_ranks_only_ours_in_his_league_on_real_data(engine):
    S = _squad(engine, 39154, 5, 318)                         # League Two winger
    assert S["not_compared"] is None
    league = S["table"][0]["league"]
    for r in S["table"][1:]:
        if r["overall"] is not None:
            assert (r["elsewhere"] is None) == (r["league"] == league)
    # the raw-value matrix lists ours from any league, in the table's order
    names = [r["name"] for r in S["table"]]
    shown = [p["name"] for p in S["metrics"]["players"]]
    assert shown == [n for n in names if n in shown] and shown[0] == names[0]


def _national_league_winger(engine):
    from lofc.core import squad
    ours = {int(i) for i in squad.ours_at(squad.squad(), "Winger")["player_id"]}
    if any(_league_of(engine, i, 318) == 65 for i in ours):
        pytest.skip("one of our wingers played in the National League")
    r = pd.read_sql("SELECT s.player_id, s.competition_id FROM player_scorecards s "
                    "JOIN player_metrics_neutral n USING (player_id, competition_id, season_id, "
                    "position_group) WHERE s.season_id=318 AND s.competition_id=65 AND "
                    "s.position_group='Winger' AND s.archetype='All Metrics' AND "
                    "n.top5_psv99_kmh IS NOT NULL ORDER BY n.minutes DESC LIMIT 1", engine)
    if r.empty:
        pytest.skip("no rated National League winger with SkillCorner data")
    return int(r.iloc[0, 0])


def test_national_league_target_is_not_ranked_and_gets_the_raw_matrix(engine):
    from lofc.dashboard import compare_tables as ct
    pid = _national_league_winger(engine)
    S = _squad(engine, pid, 65, 318)
    assert S["verdict"] is None and S["radar"] is None
    assert S["better"] is None and S["worse"] is None
    assert S["not_compared"] == ("None of our wingers was rated in National League in 2025/26, "
                                 "so ratings are not compared.")
    M = S["metrics"]
    assert M and M["players"][0]["is_target"] and M["players"][0]["league"] == "National League"
    assert len(M["players"]) >= 2
    raw = _raw_at(engine, pid, 318, "Winger", ["distance_p90"])["distance_p90"]
    cells = {r["label"]: r["cells"] for sec in M["sections"] for r in sec["rows"]}
    assert cells[ct.row_label("distance_p90")][0]["value"] == ct.format_value("distance_p90", raw)


def test_card_vs_ours_is_raw_for_a_national_league_target(engine):
    from lofc.core import card
    pid = _national_league_winger(engine)
    d = card.build_card(engine, pid, 65, 318)
    P = d["performance"]
    assert P["vs_ours"] and any(v is not None for v in P["vs_ours"])
    assert P["vs_ours_help"].startswith("His value minus the median of our current Wingers (")
    # the percentile lines on the charts stay within his league (2B): none here
    assert P["profile"] is None or P["profile"]["orient_label"] is None
    assert d["physical"]["radar"] is None or d["physical"]["radar"]["orient_label"] is None
