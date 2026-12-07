"""`core/card.py` -- the player card's pure builders (TASKS 2.36). No database, no Streamlit
runtime: contract / loan chips, minutes split, rating wording, advisory, money, output tiles,
assessment wording, JSON hygiene."""
import datetime

import numpy as np
import pandas as pd

from lofc.core import card as C

TODAY = datetime.date(2026, 11, 8)


# --- clean(): blanks are null, never nan / None text ---------------------------------------
def test_clean_makes_everything_json_safe():
    out = C.clean({"a": np.int64(3), "b": np.float64("nan"), "c": float("inf"), "d": pd.NaT,
                   "e": pd.Timestamp("2026-06-30"), "f": (1, np.bool_(True)), "g": pd.NA,
                   "h": {1: np.float32(1.5)}})
    assert out == {"a": 3, "b": None, "c": None, "d": None, "e": "2026-06-30",
                   "f": [1, True], "g": None, "h": {"1": 1.5}}
    assert type(out["a"]) is int and type(out["h"]["1"]) is float


# --- header ---------------------------------------------------------------------------------
def test_register_cells_text_and_blanks():
    row = pd.Series({"age": 24.43, "foot": "right", "height_cm": 167.0, "nationality": None,
                     "minutes": 3066.7})
    assert C.register_cells(row) == [("Age", "24.4"), ("Foot", "Right"), ("Height", "167 cm"),
                                     ("Nationality", None), ("Minutes", "3,067")]
    assert [v for _, v in C.register_cells(pd.Series({}))] == [None] * 5


def test_contract_chip_wording_matches_the_streamlit_card():
    parts = lambda c: "".join(t for t, _ in c["parts"])
    assert parts(C.contract_chip(None, TODAY)) == "Contract not recorded"
    assert parts(C.contract_chip(pd.NaT, TODAY)) == "Contract not recorded"
    c = C.contract_chip(pd.Timestamp("2028-06-30"), TODAY)
    assert parts(c) == "Contract to Jun 2028 · 1y 7m left" and not c["expiring"]
    assert ("Jun 2028", True) in c["parts"]
    c = C.contract_chip(pd.Timestamp("2027-06-30"), TODAY)
    assert parts(c) == "Contract to Jun 2027 · 7m left" and c["expiring"]       # under 12 months
    assert parts(C.contract_chip(pd.Timestamp("2028-11-30"), TODAY)) == "Contract to Nov 2028 · 2y left"
    c = C.contract_chip(pd.Timestamp("2026-06-30"), TODAY)
    assert parts(c) == "Contract expired (Jun 2026)" and c["expiring"]


def test_loan_chip():
    assert C.loan_chip(None) is None
    loan = pd.Series({"parent_club": "Southampton FC", "loan_ends": pd.Timestamp("2027-06-30")})
    assert "".join(t for t, _ in C.loan_chip(loan)["parts"]) == \
        "On loan from Southampton FC · until Jun 2027"
    assert "".join(t for t, _ in C.loan_chip(pd.Series({"parent_club": None, "loan_ends": None}))["parts"]) == "On loan"


def _shares(rows):
    return pd.DataFrame(rows, columns=["position_group", "minutes", "share", "goals", "assists"])


def test_minutes_split_only_with_two_positions_and_marks_the_scored_one():
    assert C.minutes_split(None, "Winger") is None
    assert C.minutes_split(_shares([("Winger", 900, 1.0, 3, 1)]), "Winger") is None
    m = C.minutes_split(_shares([("Winger", 600, .6, 2, 0), ("Centre Forward", 400, .4, 0, 0)]), "Winger")
    assert [(s["position"], round(s["share_pct"]), s["assigned"]) for s in m["segments"]] == [
        ("Winger", 60, True), ("Centre Forward", 40, False)]
    assert m["segments"][0]["colour"] == "#C8102E" and m["segments"][1]["colour"] == "#6E747C"
    assert m["goals_line"] is None                       # his goals are in his biggest position


def test_minutes_split_goals_line_when_goals_come_from_elsewhere():
    m = C.minutes_split(_shares([("Winger", 600, .6, 0, 0), ("Centre Forward", 400, .4, 4, 0)]), "Winger")
    assert m["goals_line"] == "Goals: 4 as centre forward"


def test_scored_as_notice_only_when_largest_position_is_under_half():
    assert C.scored_as_notice(_shares([("Winger", 900, 1.0, 0, 0)])) is None
    assert C.scored_as_notice(_shares([("Winger", 600, .6, 0, 0), ("Full Back", 400, .4, 0, 0)])) is None
    n = C.scored_as_notice(_shares([("Winger", 450, .45, 0, 0), ("Full Back", 400, .40, 0, 0),
                                    ("Centre Back", 150, .15, 0, 0)]))
    assert n.startswith("Scored as **Winger** — his largest position, but only 45% of his minutes.")


def test_other_league_notes():
    others = pd.DataFrame({"competition_id": [4, 9], "minutes": [1234.4, 500.0],
                           "team_name": ["X FC", "Y FC"], "objective_composite": [3.456, np.nan]})
    got = C.other_league_notes(others, {4: "League One"}.get)
    assert got[0] == ("Also played 1,234 min for X FC in **League One** this season — rated "
                      "**3.46** there. Same player, scored separately because percentiles are "
                      "league-relative.")
    assert "competition 9" in got[1] and "rated" not in got[1]


# --- rating ---------------------------------------------------------------------------------
def test_rank_text():
    assert C.rank_text(None, 40) is None
    assert C.rank_text(3, 92) == "3rd of 92 in this league"
    assert C.rank_text(11, 45) == "11th of 45 in this league"
    assert C.rank_text(22, 45) == "22nd of 45 in this league"


def test_money_block_off_with_value_and_without():
    row = pd.Series({"competition_id": 5, "market_value_eur": 1_500_000.0, "fair_value_eur": np.nan,
                     "estimated_weekly_wage_gbp": 4200.0, "wage_ceiling_gbp": 6500.0})
    assert C.money_block(row, False) is None
    m = C.money_block(row, True)
    assert m["tiles"] == [{"label": "Market value", "value": "€1.5m"},
                          {"label": "Fair value", "value": "n/a"}]
    assert m["captions"] == ["Modelled weekly wage £4,200 vs the wage cap £6,500 for this player — "
                             "modelled estimate, not an actual salary."]
    nl = row.copy()
    nl["competition_id"], nl["fair_value_eur"] = 65, 2_000_000.0
    assert any(c.startswith("⚠️ Fair-value note") for c in C.money_block(nl, True)["captions"])
    none = row.copy()
    none["market_value_eur"] = np.nan
    assert C.money_block(none, True) == {"tiles": [], "captions": [
        "No market-value or wage data for this league (Scottish / PL2 aren't priced) — this is a quality view."]}


def test_veto_reasons_and_advisory_follow_the_affordability_switch():
    row = pd.Series({"veto": True, "performance_band": 3.0, "resale_band": 1.58,
                     "financial_band": 4.0, "below_min_composite": False,
                     "objective_composite": 3.4})
    assert C.advisory_flags(row, True) == ["Resale Potential 1.58 is below the club minimum of 2.00"]
    # modelling off: a flag that trips only on Resale says nothing (not the generic line)
    assert C.advisory_flags(row, False) == []
    generic = pd.Series({"veto": True, "below_min_composite": False})
    assert C.advisory_flags(generic, True) == [
        "below the club minimum (band < 2.0) on a dimension — detail unavailable on this view"]
    assert C.advisory_flags(generic, False) == []


def test_below_minimum_composite_flag_wording():
    row = pd.Series({"veto": False, "below_min_composite": True, "objective_composite": 2.5})
    assert C.advisory_flags(row, False) == ["Composite 2.50 is below the club's 3.00 minimum standard"]
    row["objective_composite"] = np.nan
    assert C.advisory_flags(row, False) == ["composite below the club's 3.00 minimum standard"]


def test_strengths_watchouts_needs_two_and_never_lists_a_metric_twice():
    """Owner 2026-11-13: strengths = the top ceil(n/2) (max 3), watch-outs = the rest, lowest
    first (max 3); the Physical page's Performance view uses the same rule (split_strong_weak)."""
    p = pd.Series({"a": 90.0, "b": 10.0, "c": 50.0, "d": 70.0, "e": 30.0, "f": np.nan})
    got = C.strengths_watchouts(p, list("abcdef"), str.upper)
    assert got["strengths"] == [{"metric": "A", "pct": 90}, {"metric": "D", "pct": 70},
                                {"metric": "C", "pct": 50}]
    assert got["watch_outs"] == [{"metric": "B", "pct": 10}, {"metric": "E", "pct": 30}]
    assert C.strengths_watchouts(pd.Series({"a": 1.0}), ["a"], str) is None
    assert C.strengths_watchouts(None, ["a"], str) is None


def test_strengths_watchouts_goalkeeper_with_tied_percentiles():
    """Nathan Baxter 2026/27 (five figures, two tied at 52): the card listed "Goals saved above
    average 52" in both lists. Ties keep the position's metric order."""
    p = pd.Series({"gsaa": 52.0, "catch": 59.0, "touch": 73.0, "pack": 2.0, "pxt": 5.0, "stop": 52.0})
    got = C.strengths_watchouts(p, ["gsaa", "catch", "touch", "pack", "pxt", "stop"], str)
    assert got["strengths"] == [{"metric": "touch", "pct": 73}, {"metric": "catch", "pct": 59},
                                {"metric": "gsaa", "pct": 52}]
    assert got["watch_outs"] == [{"metric": "pack", "pct": 2}, {"metric": "pxt", "pct": 5},
                                 {"metric": "stop", "pct": 52}]
    two = C.strengths_watchouts(pd.Series({"a": 52.0, "b": 52.0}), ["a", "b"], str)
    assert two == {"strengths": [{"metric": "a", "pct": 52}], "watch_outs": [{"metric": "b", "pct": 52}]}


def test_card_and_physical_performance_view_share_one_rule():
    from lofc.core import physical_page as pp
    rng = np.random.default_rng(7)
    for n in range(1, 10):
        ms = [f"m{i}" for i in range(n)]
        row = pd.Series({m: float(v) for m, v in zip(ms, rng.integers(0, 6, n) * 20)})
        card = C.strengths_watchouts(row, ms, str)
        view = pp.strong_weak(row, ms, str)
        if card is None:
            assert view == {"strong": [], "weak": []}
            continue
        assert [(x["metric"], x["pct"]) for x in card["strengths"]] == [(x["label"], x["pct"]) for x in view["strong"]]
        assert [(x["metric"], x["pct"]) for x in card["watch_outs"]] == [(x["label"], x["pct"]) for x in view["weak"]]


def test_underlying_rates_only_for_midfielders_and_attackers():
    """Text rule (2.36): the rates are tiles, the reason one short line."""
    row = pd.Series({"np_xg_p90": 0.213, "xa_p90": 0.158})
    r = C.underlying_rates("attacker", row)
    assert r["tiles"] == [{"label": "npxG/90", "value": "0.21"}, {"label": "xA/90", "value": "0.16"}]
    assert r["line"] == "These rates, steadier than raw goals and assists, drive the scores."
    assert C.underlying_rates("goalkeeper", row) is None
    assert C.underlying_rates("attacker", pd.Series({"np_xg_p90": np.nan, "xa_p90": 0.1})) is None
    # the live (Streamlit) card keeps its sentence
    assert C.underlying_rates_caption("attacker", row).startswith("Underlying rates: 0.21 non-pen xG per 90 · 0.16 xA per 90")
    assert C.underlying_rates_caption("goalkeeper", row) is None


def test_availability_short_lines_keep_every_fact():
    """Owner 2026-12-07: games missed over his club's games; no record = his minutes, not 100%."""
    from lofc.model.medical import AvailabilityStatus as S, ClubAvailability as A
    w = ("25/26", "26/27")
    assert C.availability_label(w) == "Available, 25/26 + 26/27"
    measured = A(S.MEASURED, 0.94, 4, 66, 900, 20)
    # owner 2026-12-07: say how the figure is worked out, so the reader can trust or overrule it
    assert C.availability_line(measured, w) == "Games missed injured ÷ his club's league games, 25/26 + 26/27"
    assert C.availability_line(measured) is None
    assert C.missed_tile(measured, has_record=True) == "4 of 66"
    assert C.missed_tile(A(S.MEASURED, None, 0, None, 900, None), has_record=True) == "—"
    assert C.missed_tile(A(S.UNKNOWN, None, 0, 66, 900, 1800), has_record=False) == "—"
    assert C.availability_line(A(S.MEASURED, None, 0, None, 900, None)) == \
        "Injury record present; his club's games are not known for this window."
    # minutes include stoppage time, so they are not set against games x 90 (it can exceed it)
    assert C.availability_line(A(S.CONFIRMED_BY_MINUTES, None, 0, 92, 2140, 46)) == \
        "No injury record · 2,140 min in his club's 46 games · no long absence"
    assert C.availability_line(A(S.UNKNOWN, None, 0, 66, 1240, 13)) == \
        "No injury record · 1,240 min in his club's 13 games · not known"
    assert C.availability_line(A(S.UNKNOWN, None, 0, None, 1240, None)) == \
        "No injury record · 1,240 min · not known"
    assert C.availability_line(A(S.UNKNOWN, None, 0, None, None, None)) == "No injury record · not known"
    # owner 2026-12-07: the league coverage line is gone -- the player's own line says it for him
    assert not hasattr(C, "coverage_line")


def test_has_rating_in_season():
    cards = pd.DataFrame({"player_id": [1, 2], "objective_composite": [3.0, np.nan]})
    assert C.has_rating_in_season(cards, 1) and not C.has_rating_in_season(cards, 2)
    assert not C.has_rating_in_season(None, 1) and not C.has_rating_in_season(cards.iloc[0:0], 1)


# --- season output (pure part needs the retired-column plan: patched) ------------------------
def test_season_output_tiles_attacker_goalkeeper_defender():
    row = pd.Series({"minutes": 1000.5, "goals": 7.0, "assists": np.nan})
    mv = pd.Series({"goals_p90": 0.5, "assists_p90": 0.31})
    mvs = pd.DataFrame({"save_pct": [np.nan], "gk_saves_p90": [np.nan], "tackles_p90": [np.nan],
                        "interceptions_p90": [np.nan]})
    out = C.season_output_tiles("attacker", row, mv, mvs)
    assert out["note"] is None
    assert [(t["slot"], t["label"], t["value"]) for t in out["tiles"]] == [
        (0, "Goals", "7"), (1, "Assists", "3"), (2, "Minutes", "1,001")]
    gk = C.season_output_tiles("goalkeeper", row, mv, mvs)
    assert [t["label"] for t in gk["tiles"]] == ["Minutes"] and "no longer published" in gk["note"]
    df = C.season_output_tiles("defender", row, mv, mvs)
    assert [t["label"] for t in df["tiles"]] == ["Minutes"] and "Tackles / Interceptions" in df["note"]
    # data returns: the tile comes back by itself
    mvs.loc[0, "tackles_p90"] = 2.0
    mv2 = pd.Series({"tackles_p90": 2.0})
    out = C.season_output_tiles("defender", row, mv2, mvs)
    assert [(t["slot"], t["label"], t["value"]) for t in out["tiles"]] == [
        (0, "Tackles", "22"), (2, "Minutes", "1,001")] and out["note"] is None


# --- trajectory view --------------------------------------------------------------------------
def test_trajectory_view_columns_by_role():
    rows = pd.DataFrame({
        "season_name": ["2025/2026"], "competition_name": ["League Two"], "team_name": ["Chesterfield"],
        "minutes": [3066.7], "Overall": [3.4149], "Performance": [3.8249], "Physical": [np.nan],
        "goals": [8.0], "assists": [np.nan], "np_xg_p90": [0.2149], "xa_p90": [0.1651],
        "save_pct": [0.7], "gk_saves_p90": [3.456], "tackles_p90": [1.234],
        "interceptions_p90": [0.987], "pass_completion_pct": [0.834]})
    v = C.trajectory_view(rows, "attacker")
    assert list(v.columns) == ["Season", "League", "Club", "Minutes", "Overall", "Performance",
                               "Physical", "Goals", "Assists", "npxG/90", "xA/90"]
    r = v.iloc[0]
    assert (r["Season"], r["Minutes"], r["Overall"], r["Goals"], r["Assists"]) == ("2025/26", 3067, 3.41, 8, 0)
    assert pd.isna(r["Physical"]) and r["npxG/90"] == 0.21
    assert list(C.trajectory_view(rows, "goalkeeper").columns)[-2:] == ["Save %", "Saves/90"]
    d = C.trajectory_view(rows, "defender")
    assert list(d.columns)[-3:] == ["Tackles/90", "Interceptions/90", "Pass %"]
    assert d.iloc[0]["Pass %"] == 83


# --- assessment wording ------------------------------------------------------------------------
def test_outstanding_warning_only_when_exactly_one_is_missing():
    assert C.outstanding_warning([]) is None
    assert C.outstanding_warning(["Psychological", "Medical"]) is None
    assert C.outstanding_warning(["Medical"]).startswith("**Medical is still outstanding**")


def test_dimension_caption_conflict_winner_and_single():
    assert C.dimension_caption("signed_off", 1, 1) is None
    assert C.dimension_caption("conflict", 2, 2).startswith("2 assessments disagree.")
    assert C.dimension_caption("signed_off", 3, 2) == (
        "3 assessments exist for this dimension. The signed-off one scores; the others stay on the "
        "record, attributed.")
    assert "The submitted one scores" in C.dimension_caption("submitted", 2, 2)
    assert "None of them currently scores" in C.dimension_caption(None, 2, 0)


def test_flag_lines():
    class E:
        def __init__(self, **kw):
            self.__dict__.update(dict(author_name="Pat", status="submitted", screening_failed=False,
                                      notes=None, rejection_reason=None,
                                      created_at=datetime.datetime(2026, 11, 2)), **kw)
    assert C.flag_lines([E()]) == []
    got = C.flag_lines([E(status="rejected", rejection_reason="too thin", notes="check")])
    assert got == ["**Pat**, 02 Nov 2026 — rejected — too thin; notes: check"]
    assert "rejected (no reason recorded)" in C.flag_lines([E(status="rejected")])[0]
    assert "a screening criterion was not met" in C.flag_lines([E(screening_failed=True)])[0]


def test_report_card_drops_absent_parts_and_keeps_text():
    r = pd.Series({"scout": "Lindon Lynch", "fixture_date": pd.Timestamp("2026-10-10"),
                   "observation": "Live", "grade": "C", "verdict": "Don't sign",
                   "home_team": "A", "away_team": "B", "positions_played": ["RW", "LW"],
                   "squad_role": np.nan, "comments": "He <b>runs</b>"})
    c = C.report_card(r)
    assert c["title"] == [("Lindon Lynch", True), ("10 Oct 2026", False), ("Live", False),
                          ("Grade C", False), ("Don't sign", False)]
    assert c["match"] == "A v B · played RW, LW" and c["squad_role"] is None
    assert c["comments"] == "He <b>runs</b>"             # text, escaped by the page
    bare = pd.Series({"scout": "S", "fixture_date": pd.NaT, "observation": np.nan, "grade": np.nan,
                      "verdict": np.nan, "home_team": np.nan, "away_team": np.nan,
                      "positions_played": None, "squad_role": np.nan, "comments": np.nan})
    c = C.report_card(bare)
    assert c["title"] == [("S", True)] and c["match"] is None and c["comments"] is None


def test_text_or_blank_never_lets_nan_through():
    # `x or DASH` keeps NaN (it is truthy); the card header must show the dash instead
    assert C.text_or(float("nan"), C.DASH) == C.DASH
    assert C.text_or(None, "") == "" and C.text_or(pd.NA, "") == ""
    assert C.text_or("", C.DASH) == C.DASH
    assert C.text_or("League Two", "") == "League Two"


def test_csv_disposition_survives_non_latin1_names():
    h = C.csv_disposition("Baran_Yıldız_318_metrics.csv")
    h.encode("latin-1")                                   # a header must be latin-1 safe
    assert 'filename="Baran_Yildiz_318_metrics.csv"' in h
    assert "filename*=UTF-8''Baran_Y%C4%B1ld%C4%B1z_318_metrics.csv" in h
    assert C.csv_disposition("Dilan_Markanday_318_metrics.csv") == (
        'attachment; filename="Dilan_Markanday_318_metrics.csv"; '
        "filename*=UTF-8''Dilan_Markanday_318_metrics.csv")


def test_season_output_totals_round_half_up():
    # owner 2026-11-09: half-up everywhere. 0.25 per 90 over 900 minutes = 2.5 tackles -> "3"
    # (Python's round() gave "2", half to even); goals / assists were already half-up.
    row = pd.Series({"minutes": 900.0, "goals": np.nan, "assists": np.nan})
    mv = pd.Series({"tackles_p90": 0.25, "interceptions_p90": 0.45})   # 4.5 -> "5"
    mvs = pd.DataFrame({"save_pct": [np.nan], "gk_saves_p90": [np.nan], "tackles_p90": [1.0],
                        "interceptions_p90": [1.0]})
    out = C.season_output_tiles("defender", row, mv, mvs)
    vals = {t["label"]: t["value"] for t in out["tiles"]}
    assert vals["Tackles"] == "3" and vals["Interceptions"] == "5"


# --- U15 "vs ours" and U13 weight groups (TASKS 2.36) ---------------------------------------
def test_vs_ours_column_is_the_raw_gap_in_the_metric_unit():
    his = {"xg_p90": 0.31, "turnovers_p90": 6.0, "npxg_p90": None}
    ours = {"xg_p90": 0.2, "turnovers_p90": 8.0, "npxg_p90": 0.1}
    assert C.vs_ours_column(["xg_p90", "turnovers_p90", "npxg_p90", "x", None], his, ours) == [
        {"text": "+0.11", "kind": "up"}, {"text": "\u22122.00", "kind": "up"}, None, None, None]


def test_vs_ours_help_names_the_median():
    # owner 2026-11-20: raw values, every one of ours at the position, any league
    assert C.vs_ours_help("Centre Forward", 4) == (
        "His value minus the median of our current Centre Forwards (4 players), "
        "raw values, each in his own league.")
    assert C.vs_ours_help("Winger", 1) == (
        "His value minus the median of our current Wingers (1 player), "
        "raw values, each in his own league.")
    assert C.vs_ours_help("Winger", 0) is None


def test_keys_by_label_maps_each_row_label_back_to_its_metric():
    names = {"a_p90": "A per 90", "b_pct": "B share"}
    assert C.keys_by_label(["B share", "Unknown", "A per 90"], names) == ["b_pct", None, "a_p90"]
    assert C.keys_by_label([], names) == []


def test_weight_tiers_follow_rating_metrics():
    from lofc.dashboard import compare_tables as ct
    from lofc.model import club_framework as cf
    pos, lens = "Winger", cf.DEFAULT_ARCHETYPE
    pairs = ct.rating_metrics(pos, lens)
    metrics = [m for m, _ in pairs]
    assert C.weight_tiers(metrics, pos, lens) == [t for _, t in pairs]
    assert C.weight_tiers(["not_a_metric"], pos, lens) == [None]


# --- N56: Impect scores as rows with rank and "better than" (owner 2026-12-07) -------------
def _score_pool():
    rows = []
    for pid, v, grp, rk in [(1, 0.9, "Centre Forward", True), (2, 0.7, "Centre Forward", True),
                            (3, 0.7, "Centre Forward", True), (4, 0.1, "Centre Forward", True),
                            (5, 2.0, "Centre Forward", False), (6, 5.0, "Winger", True)]:
        rows.append({"player_id": pid, "position_group": grp, "rankable": rk,
                     "metric": "score.impect", "value_p90": v, "total": None})
    return pd.DataFrame(rows)


def test_score_standing_ranks_within_position_among_rankable_players():
    pool = _score_pool()
    assert C.score_standing(pool, 1, "score.impect") == {"rank": 1, "n": 4, "below": 3}
    # ties share the higher rank, and neither counts the other as below
    assert C.score_standing(pool, 3, "score.impect") == {"rank": 2, "n": 4, "below": 1}
    assert C.score_standing(pool, 4, "score.impect") == {"rank": 4, "n": 4, "below": 0}
    # under the minutes (not rankable) or not in the pool: no standing
    assert C.score_standing(pool, 5, "score.impect") is None
    assert C.score_standing(pool, 99, "score.impect") is None


def test_better_than_is_players_below_over_the_others():
    assert C.better_than_text(27, 39) == "Better than 71%"
    assert C.better_than_text(0, 4) == "Better than 0%"
    assert C.better_than_text(3, 4) == "Better than 100%"
    assert C.better_than_text(0, 1) is None          # alone: nobody to be better than


def test_score_pool_line():
    assert (C.score_pool_line("League Two", "Centre Forward", 450, 39)
            == "vs League Two Centre Forwards, 450+ min (39 players)")


def test_rank_of_text():
    assert C.rank_of_text(12, 39) == "Rank 12 of 39"


# --- N56 by position (owner 2026-12-07): each position against players with minutes THERE ----
def _pos_pool(me_cf=1264, me_lw=52, me_rw=300, n_cf=12):
    rows = []
    def add(pid, pos, mins, imp, off, de):
        rows.extend([{"player_id": pid, "metric": f"score_pos.minutes.{pos}", "value_p90": mins},
                     {"player_id": pid, "metric": f"score_pos.impect.{pos}", "value_p90": imp},
                     {"player_id": pid, "metric": f"score_pos.offensive.{pos}", "value_p90": off},
                     {"player_id": pid, "metric": f"score_pos.defensive.{pos}", "value_p90": de}])
    add(1, "CENTER_FORWARD", me_cf, 0.69, 0.63, 0.08)
    add(1, "LEFT_WINGER", me_lw, 0.16, 0.14, 0.02)
    add(1, "RIGHT_WINGER", me_rw, 0.50, 0.40, 0.10)
    for i in range(n_cf - 1):                       # peers at CF: values 0.10 .. 1.10 step 0.1
        add(100 + i, "CENTER_FORWARD", 900, 0.1 * (i + 1), 0.1 * (i + 1), 0.01 * (i + 1))
    for i in range(10):                             # 10 ranked right wingers, values 0.1..1.0
        add(200 + i, "RIGHT_WINGER", 600, 0.1 * (i + 1), 0.1 * (i + 1), 0.01 * (i + 1))
    add(300, "CENTER_FORWARD", 200, 5.0, 5.0, 5.0)  # under 450 at CF: not in the CF pool
    return pd.DataFrame(rows)


def test_by_position_ranks_each_position_against_players_with_450_there():
    rows = C.position_standings(_pos_pool(), 1, rank_min=450)
    assert [r["position"] for r in rows] == ["Centre forward", "Right winger", "Left winger"]
    cf = rows[0]
    assert cf["minutes"] == 1264
    imp = cf["cells"][0]
    # CF pool: him + 11 peers (the 200-minute player is out). 0.69 beats 0.1..0.6 = 6.
    assert imp == {"value": "0.69", "better_text": "Better than 55%", "rank_text": "Rank 6 of 12",
                   "note": None}
    assert [c["value"] for c in cf["cells"]] == ["0.69", "0.63", "0.08"]


def test_by_position_180_to_449_gets_better_than_only():
    rw = C.position_standings(_pos_pool(), 1, rank_min=450)[1]
    imp = rw["cells"][0]
    # 0.50 vs the 10 ranked right wingers (0.1..1.0): 4 below, he is not one of them -> 4/10
    assert imp["better_text"] == "Better than 40%" and imp["rank_text"] is None
    assert imp["note"] == "Under 450 min here"


def test_by_position_under_180_is_the_value_only():
    lw = C.position_standings(_pos_pool(), 1, rank_min=450)[2]
    assert all(c["better_text"] is None and c["rank_text"] is None for c in lw["cells"])
    assert lw["cells"][0]["note"] == "Under 180 min here" and lw["cells"][0]["value"] == "0.16"


def test_by_position_pool_below_ten_is_not_ranked():
    rows = C.position_standings(_pos_pool(n_cf=6), 1, rank_min=450)
    cf = rows[0]["cells"][0]
    assert cf["better_text"] is None and cf["rank_text"] is None
    assert cf["note"] == "Fewer than 10 players here"


def test_by_position_pl2_uses_its_own_rank_minutes():
    rw = C.position_standings(_pos_pool(), 1, rank_min=270)[1]
    assert rw["cells"][0]["rank_text"] is not None      # 300 min ranks under PL2's 270


def test_by_position_without_per_position_impect_shows_a_dash():
    pool = _pos_pool()
    pool = pool[~pool["metric"].str.startswith("score_pos.impect.")]
    cf = C.position_standings(pool, 1, rank_min=450)[0]
    assert cf["cells"][0] == {"value": None, "better_text": None, "rank_text": None, "note": None}
