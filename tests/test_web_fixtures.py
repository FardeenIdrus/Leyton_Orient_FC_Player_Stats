"""Web front end: the Fixtures page (owner 2026-11-27, phase 5) -- page shell, who may assign
scouts and link reports (head of recruitment / admin), adding a game by hand, the Excel."""
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from lofc.store import fixtures as st
from lofc.store.models import Base
from lofc.web.api import fixtures as api
from web_fakes import FakeStore, login, make

H = {"X-LOFC-Request": "1"}


def _client(role="scout"):
    s = FakeStore()
    s.add(username="u", full_name="Ann Scout", role=role, password="correct-horse-1")
    c, *_ = make(s)
    login(c, "u", "correct-horse-1")
    return c


@pytest.fixture
def db(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    monkeypatch.setattr(api, "_engine", lambda: eng)
    return eng


def _data():
    p = {"n": "Form Man", "sq": 10, "lg": 4, "pos": "Winger", "age": 24, "f": [90, 90, 90], "t5": 3, "t10": 3,
         "f5": True, "f10": False, "rise": False, "rise_by": None, "rise_from": None, "rise_to": None,
         "br": {"on": False, "before": None, "after": None}, "ov": 3.4, "rk": 2, "of": 20,
         "rep": [{"v": "Sign", "d": "2026-11-12", "s": "Ann", "g": "Orient v Bolton"}], "pri": True, "dis": False,
         "seen": True, "ns": False, "watch": None}
    return {"games": [{"key": "m:1", "at": "2026-11-29T15:00:00", "lg": "League One", "home": "Leyton Orient",
                       "away": "Bolton", "hs": 10, "as": 20, "manual": False, "assigned": 1, "scout": "Ann Scout"}],
            "players": {"7": p}, "squads": {"10": {"name": "Leyton Orient"}}, "users": [{"id": 1, "name": "Ann Scout"}]}


def test_page_shell_and_nav():
    c = _client()
    r = c.get("/fixtures")
    assert r.status_code == 200 and 'id="fx-list"' in r.text and "js/fixtures.js" in r.text
    assert 'href="/fixtures"' in r.text


def test_a_scout_cannot_assign_or_link_the_head_of_recruitment_can(db):
    assert _client("scout").post("/api/fixtures/assign", json={"key": "m:1", "user_id": 1}, headers=H).status_code == 403
    assert _client("scout").post("/api/fixtures/link", json={"submission_id": "s", "player_id": 1}, headers=H).status_code == 403
    c = _client("head_of_recruitment")
    assert c.post("/api/fixtures/assign", json={"key": "m:1", "user_id": 4}, headers=H).json() == {"ok": True}
    assert st.assignments(db) == {"m:1": {"user_id": 4, "name": None, "how": "Live"}}
    # a scout with no account: any name (owner 2026-11-27)
    assert c.post("/api/fixtures/assign", json={"key": "m:2", "name": "John Smith"}, headers=H).json() == {"ok": True}
    assert st.assignments(db)["m:2"] == {"user_id": None, "name": "John Smith", "how": "Live"}
    assert c.post("/api/fixtures/assign", json={"key": "m:1", "user_id": None}, headers=H).json() == {"ok": True}
    assert list(st.assignments(db)) == ["m:2"]
    assert c.post("/api/fixtures/assign", json={"key": "bad", "user_id": 4}, headers=H).status_code == 400


def test_any_user_adds_a_game_in_uk_time_and_only_they_or_the_hor_remove_it(db):
    c = _client("scout")
    r = c.post("/api/fixtures/games", json={"date": "2026-12-02", "time": "19:45", "competition": "EFL Trophy",
                                            "home": {"name": "Cambridge United", "id": 10}, "away": {"name": "Brighton U21"}},
               headers=H)
    assert r.json()["ok"] is True
    row = pd.read_sql("SELECT * FROM manual_fixtures", db).iloc[0]
    assert str(row["scheduled_at"]).startswith("2026-12-02 19:45") and row["home_squad_id"] == 10   # December: UK = UTC
    assert pd.isna(row["away_squad_id"])
    assert c.post("/api/fixtures/games", json={"date": "", "home": {"name": "A"}, "away": {"name": "B"}}, headers=H).status_code == 400
    assert c.post("/api/fixtures/games", json={"date": "2026-12-02", "home": {"name": ""}, "away": {"name": "B"}}, headers=H).status_code == 400
    # added by user id 1 (the fake store's first user); another scout account is the same id here,
    # so check the HoR path and a missing game instead
    assert _client("head_of_recruitment").post(f"/api/fixtures/games/{int(row['id'])}/remove", json={}, headers=H).json() == {"ok": True}
    assert _client("head_of_recruitment").post("/api/fixtures/games/999/remove", json={}, headers=H).status_code == 404


def test_why_reads_the_same_as_the_page():
    p = _data()["players"]["7"]
    assert api.why(p) == ["Sign (12 Nov 2026)", "Top 20% in 3 of last 5 games"]
    p2 = {**p, "rep": [], "pri": False, "f5": False, "rise": True, "rise_by": 25, "rise_from": 40, "rise_to": 65,
          "br": {"on": True, "before": 37, "after": 343}}
    assert api.why(p2) == ["Rising: 40% → 65% (last 5 games vs 5 before)",
                           "U23, minutes 37 → 343 (last 5 club games vs 5 before)"]
    older = {**p2, "rise": False, "br": {"on": False, "up": True, "before": 37, "after": 343}}
    assert api.why(older) == ["Minutes up: 37 → 343 (last 5 club games vs 5 before)"]
    assert api.why({**older, "br": {"on": False, "up": False}, "ns": True}) == ["Never scouted, rated 3.5+"]


def test_workbook_by_region_one_row_per_player_and_only_the_filtered_players():
    """Owner 2026-11-27: the head of recruitment sends the Excel to scouts -- a Games sheet (with
    the filters used), then one sheet per region (where the game is played: the home club), each
    game a shaded row with one row per player under it; only the players the filters kept, plus
    scout priorities marked "outside your filters"."""
    from io import BytesIO
    from openpyxl import load_workbook
    d = _data()
    d["games"][0]["region"] = ["London & South East", "North"]
    other = {**d["players"]["7"], "n": "Other Man", "rep": [], "pri": False, "f5": False, "ns": True}
    key = {**d["players"]["7"], "n": "Key Man", "f5": False}
    d["players"].update({"8": other, "9": key})
    wb = load_workbook(BytesIO(api.workbook(d, ["m:1"], pids={"7"}, filters="In form; U23")))
    assert wb.sheetnames == ["Games", "London & South East"]
    g = [r for r in wb["Games"].values]
    assert g[0][0] == "Filters: In form; U23"
    assert ("Leyton Orient", "Bolton", "League One", "London & South East", "Ann Scout", 2) == tuple(g[3][2:8])
    rows = [r for r in wb["London & South East"].values]
    assert rows[1][0].startswith("Sun 29 Nov 15:00") and "Leyton Orient v Bolton" in rows[1][0]
    names = [r[0] for r in rows[2:] if r[0]]
    assert names == ["Form Man", "Key Man"]                       # Other Man was filtered out
    form = next(r for r in rows if r[0] == "Form Man")
    assert form[4] == "Sign (12 Nov 2026)\nTop 20% in 3 of last 5 games" and form[5] == "90% 90% 90%"
    assert form[8] == "Sign 12 Nov 2026 (Ann)"
    assert "outside your filters" in next(r for r in rows if r[0] == "Key Man")[4]


def test_page_script_states_what_each_signal_means_and_links_players():
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "Rising: ${p.rise_from}% → ${p.rise_to}% (last 5 games vs 5 before)" in js and 'data-tip="${esc(d)}"' in js
    assert "hidden by filters" in js and "Clear filters" in js
    assert "/player/${encodeURIComponent(p.id)}" in js and "back=" in js
    assert "Also in this game: scout priorities and watchlist" in js       # never filtered out of a game


def test_wording_says_what_top_and_matching_mean_and_excel_follows_filters():
    """Owner 2026-11-27: "Top in 3+ of 5" and "Matching players per game" were unclear; the
    Excel must cover only what the filters show."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    html = (root / "templates" / "fixtures.html").read_text()
    assert "Top 20% in 3+ of last 5" in html and "Top 20% in 6+ of last 10" in html
    assert "Games with at least" in html and "2 matching players" in html
    assert "Matching players per game" not in html and "Top in 3+ of last 5" not in html
    js = (root / "static" / "js" / "fixtures.js").read_text()
    assert "Top 20% in ${p.t5} of last 5 games" in js
    assert "&pids=" in js and "&f=" in js


def test_players_follow_a_stated_order_on_the_page_and_in_the_excel():
    """Owner 2026-11-27: no hidden points -- watchlist, Sign / Monitor Priority, scouts disagree,
    most reasons to watch, season Overall; said in one line above the players."""
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "weight(" not in js and "? 8 : 0" not in js
    assert "Order: watchlist, Sign / Monitor Priority, scouts disagree, most reasons to watch, season Overall" in js
    base = _data()["players"]["7"]
    a = {**base, "rep": [], "pri": False, "watch": "Watching", "f5": False}
    b = {**base, "dis": True}
    c = {**base, "rep": [], "pri": False, "rise": True, "rise_by": 25, "rise_from": 40, "rise_to": 65, "ov": 2.0}
    d = {**base, "rep": [], "pri": False, "ov": 3.9}
    assert sorted([d, c, b, a], key=api._order) == [a, b, c, d]


def test_leagues_and_regions_take_several_ticks():
    """Owner 2026-11-27: pick several leagues and several regions at once (none ticked = all)."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    html = (root / "templates" / "fixtures.html").read_text()
    assert 'id="fx-lg-list" data-ms="lg"' in html and 'id="fx-region-list" data-ms="region"' in html
    assert 'id="fx-lg"' not in html and 'id="fx-region"' not in html          # the one-choice menus are gone
    js = (root / "static" / "js" / "fixtures.js").read_text()
    assert "sel.lg.has(x.g.lg)" in js and "sel.region.has(" in js


def test_the_scout_list_is_the_scouts_in_the_scout_reports():
    """Owner 2026-12-04 (N51): the scouts to assign are the names on the scout reports, A-Z."""
    reps = pd.DataFrame({"scout": ["Joe Austin", "gary finley", "Joe Austin", None, " ", "Cory Hall ", "Steve Foster"]})
    assert api.report_scouts(reps) == ["Cory Hall", "gary finley", "Joe Austin", "Steve Foster"]
    assert api.report_scouts(pd.DataFrame({"scout": []})) == []


def test_the_scout_box_is_a_drop_down_with_assign_a_new_scout():
    """Owner 2026-12-04 (N51): a drop-down of the report scouts; the last option, "Assign a new
    scout…", opens a box to type a name (saved on Enter)."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    assert '<select class="ctl fx-assign"' in js and 'list="fx-scouts"' not in js
    assert "Assign a new scout…" in js and "Assign a scout" in js and "json: {key, name}" in js
    assert "D.report_scouts" in js
    assert 'id="fx-scouts"' not in (root / "templates" / "fixtures.html").read_text()


def test_labels_say_why_never_scouted_possible_report_and_minutes():
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "'Never scouted, rated 3.5+'" in js and "'Possible scout report, not linked'" in js
    assert "`U23, minutes ${p.br.before} → ${p.br.after}`" in js and "`Minutes up: ${p.br.before} → ${p.br.after}`" in js
    html = (Path(lofc.web.__file__).parent / "templates" / "fixtures.html").read_text()
    assert 'value="up"' in html and "Minutes up (any age)" in html


def test_days_filter_in_every_window():
    """Owner 2026-11-27: pick one or several days (Next 7 / 14 days, Past 3 weeks)."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    assert 'id="fx-day-list" data-ms="day"' in (root / "templates" / "fixtures.html").read_text()
    js = (root / "static" / "js" / "fixtures.js").read_text()
    assert "sel.day.has(dayKey(x.g))" in js and "sel.day.clear(); load();" in js


def test_one_choice_filters_can_be_cleared_and_scouts_filter_and_by_scout():
    """Owner 2026-11-27: "at least N matching players" (and Overall, Age) could not be
    unticked; filter by scout and see who watches what, when."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    html = (root / "templates" / "fixtures.html").read_text()
    assert 'type="radio"' not in html and html.count("data-one") == 3
    assert "Games with at least" in html and "1 matching player" not in html
    assert 'id="fx-scout-list" data-ms="scout"' in html and 'data-b="scout"' in html
    js = (root / "static" / "js" / "fixtures.js").read_text()
    assert "function drawScouts" in js and "Not assigned" in js


def test_past_games_show_who_covered_them_and_who_stood_out():
    """Owner 2026-11-27 (option A): a played game shows who covered it, its scout reports and the
    players with a Top game. Owner 2026-12-04: no "Missed"; a standout with no report says "Never scouted"."""
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "Covered by " in js and "Not covered" in js and "never scouted</span>" in js
    assert "<b>Standout</b> = a Top game here (better than 80% of games at his position)." in js
    assert 'id="fx-key"' in (Path(lofc.web.__file__).parent / "templates" / "fixtures.html").read_text()
    assert "Top game: ${p.gamePct}%" in js and "function pastBody" in js


def test_definitions_use_the_instant_tooltip_everywhere():
    """Owner 2026-11-27: the browser's own hover text took seconds to appear and was missed;
    every definition on Fixtures uses the site's instant tooltip (data-tip), filters included."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    html = (root / "templates" / "fixtures.html").read_text()
    assert 'title="' not in js and "title=" not in html
    assert "Any age: 200+ minutes in his club" in html and "Under 23: 200+ minutes in his club" in html


def test_filters_are_kept_when_leaving_and_coming_back():
    """Owner 2026-11-27: the filters were lost on moving to another page and back. They live in
    the address and are remembered (as on Players, Squads, Watchlist)."""
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "restoreState('fixtures');" in js and "rememberState('fixtures');" in js
    assert "applyState(readState());" in js and "saveState();" in js


# ---- scout plans (owner 2026-11-30, N33) ------------------------------------------------------
def _plan_data():
    d = _data()
    d["games"][0].update(scout="Ann Scout", watch=["7"])
    d["games"].append({"key": "m:2", "at": "2026-11-30T15:00:00", "lg": "League One", "home": "Bolton", "away": "Leyton Orient",
                       "hs": 20, "as": 10, "manual": False, "assigned": None, "scout": "J. Smith", "watch": ["7"]})
    return d


def test_visible_to_a_scout_only_his_own_games():
    from types import SimpleNamespace as NS
    games = [{"key": "m:1", "assigned": 5, "scout": "Ann Scout", "watch": [1]},
             {"key": "m:2", "assigned": None, "scout": "J. Smith", "watch": [2]},
             {"key": "m:3", "assigned": None, "scout": "ann scout", "watch": [3]}]
    out = api.scout_view(games, NS(id=5, full_name="Ann Scout"))
    assert [(g["scout"], g["watch"]) for g in out] == [("Ann Scout", [1]), (None, []), ("ann scout", [3])]


def test_one_file_per_scout_holds_only_his_games_and_watched_players():
    from io import BytesIO
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(api.plan_workbook(_plan_data(), ["Ann Scout"], for_scout=True)))
    assert wb.sheetnames == ["Ann Scout"]
    rows = [r for r in wb["Ann Scout"].values]
    assert "Leyton Orient v Bolton" in rows[1][0]
    assert rows[2][2] == "Form Man" and len([r for r in rows if r[0] and " v " in str(r[0])]) == 1   # not J. Smith's game


def test_the_file_for_a_scout_is_scout_club_player_position_age_overall():
    """Joe 2026-12-04 (N45): the file sent to a scout -- no reasons, form or past reports."""
    from io import BytesIO
    from openpyxl import load_workbook
    rows = list(load_workbook(BytesIO(api.plan_workbook(_plan_data(), ["Ann Scout"], for_scout=True)))["Ann Scout"].values)
    assert list(rows[0]) == ["Scout", "Club", "Player", "Position", "Age", "Season Overall"]
    assert rows[2][0] == "Ann Scout" and rows[2][2] == "Form Man" and len(rows[2]) == 6


def test_the_all_scouts_file_drops_why_watch_only():
    """Owner 2026-12-04 (N45): Last 5 games and Previous reports stay."""
    from io import BytesIO
    from openpyxl import load_workbook
    rows = list(load_workbook(BytesIO(api.plan_workbook(_plan_data(), ["Ann Scout", "J. Smith"])))["Ann Scout"].values)
    assert list(rows[0]) == ["Player", "Club", "Position", "Age", "Last 5 games", "Season Overall", "Previous reports"]


def test_the_overview_has_a_sheet_per_scout():
    from io import BytesIO
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(api.plan_workbook(_plan_data(), ["Ann Scout", "J. Smith"])))
    assert wb.sheetnames == ["Ann Scout", "J. Smith"]


def test_a_scout_cannot_change_watch_lists_and_only_downloads_his_own_plan(db):
    c = _client("scout")
    assert c.post("/api/fixtures/watch", json={"key": "m:1", "player_id": 7, "on": True}, headers=H).status_code == 403
    assert c.get("/api/fixtures/plans.xlsx").status_code == 403
    assert c.get("/api/fixtures/plan.xlsx?scout=Someone%20Else").status_code == 403
    h = _client("head_of_recruitment")
    assert h.post("/api/fixtures/watch", json={"key": "m:1", "player_id": 7, "on": True}, headers=H).json() == {"ok": True}
    assert st.watch_lists(db) == {"m:1": [7]}
    assert h.post("/api/fixtures/watch/set", json={"key": "m:1", "player_ids": [8, 9]}, headers=H).json() == {"ok": True}
    assert st.watch_lists(db) == {"m:1": [8, 9]}


def test_the_page_has_scout_plan_tab_watch_ticks_downloads_and_any_assigned():
    """Owner 2026-11-30 (N33): All games / Scout plan tabs; Watch ticks per game (priorities
    pre-ticked on assign); scout and players edited in the plan; a file per scout; Any assigned."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    html = (root / "templates" / "fixtures.html").read_text()
    assert 'data-t="all"' in html and 'data-t="plan"' in html and 'id="fx-planbar"' in html
    assert "Download all scouts" in html and 'class="fx-sec s-games"' in html and 'class="fx-sec s-views"' in html
    js = (root / "static" / "js" / "fixtures.js").read_text()
    assert "function drawPlan" in js and "data-pe=" in js and "Edit players" in js
    assert "/api/fixtures/watch'" in js and "/api/fixtures/watch/set'" in js and "filter(p => p.pri)" in js
    assert "/api/fixtures/plan.xlsx?win=" in js and "/api/fixtures/plans.xlsx?win=" in js and "Download my plan" in js
    assert "'Any assigned'" in js and "sel.scout.has(ANY)" in js
    assert "tab: tab === 'all' ? '' : tab" in js                        # the tab is remembered
    css = (root / "static" / "css" / "fixtures.css").read_text()
    assert "table-layout:fixed" in css and "font-size:17px" in css         # aligned columns; ~15% larger


def test_no_missed_term_never_scouted_instead_and_by_scout_shows_who_each_scout_reported():
    """Owner 2026-12-04: "Missed" is removed -- a standout with no scout report says "Never
    scouted" (found with the existing Never scouted filter). By scout (past) lists each scout's
    reports per game with verdicts, and the standouts not reported; every player is listed."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    html = (root / "templates" / "fixtures.html").read_text()
    for t in ("Missed", "isMissed", "on our radar"):
        assert t not in js and t not in html, t
    assert 'data-g="past"' not in html                                    # no extra filter
    assert "Standouts not reported" in js
    assert "' …'" not in js and "slice(0, 2)" not in js                    # no names cut off
    css = (root / "static" / "css" / "fixtures.css").read_text()
    assert ".fx-frow" in css and ".fx-grid" not in css                     # one aligned row per filter group


def test_each_window_is_kept_and_any_change_clears_them():
    """Owner 2026-12-04 (speed B): switching back to a window is instant; a change reloads."""
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "const kept = {}" in js and "KEEP_MS" in js
    assert "await api('/api/fixtures/" not in js and "await api(`/api/fixtures/" not in js   # every write clears


def test_by_scout_uses_the_by_game_rows_and_drop_downs():
    """Owner 2026-12-04: By scout listed every player in one cell (a wall of names). It now uses
    the By game rows -- one collapsed row per game under each scout, opened like By game. A past
    game opened under a scout shows his reports (Verdict, Overall, Game) and the standouts not
    reported; nothing is hidden."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    body = js.split("function drawScouts(rows) {")[1].split("\n}\n")[0]
    assert "gameRow(r, true)" in body and "pastRow(r, true, " in body           # same rows, with the day
    assert "His reports from this game" in js and "Standouts not reported" in js
    assert "<th>Season Overall</th><th>Game Overall</th>" in js                       # real table columns (N65 names)
    assert "Report not linked to a player yet" in js                            # a dash always says why
    for gone in ("fx-splist", "fx-mg", "toWatchCell"):
        assert gone not in js, gone
    css = (root / "static" / "css" / "fixtures.css").read_text()
    assert "fx-mg" not in css and "fx-splist" not in css
    api = (root / "api" / "fixtures.py").read_text()
    assert 'g["gp"]' in api and "fx.game_scores(" in api


def test_every_save_says_so_and_a_greyed_tick_says_why():
    """Owner 2026-12-04: a scout entered or a player ticked shows a short Saved message;
    a failed save says so; a tick with no scout says Assign a scout first (hover and click)."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    html = (root / "templates" / "fixtures.html").read_text()
    css = (root / "static" / "css" / "fixtures.css").read_text()
    assert 'id="fx-msg"' in html and 'aria-live="polite"' in html
    assert "function say(" in js
    assert "assigned to ${" in js and "unassigned`" in js
    assert "to watch ${" in js and "removed from ${" in js
    assert "Not saved. Try again." in js
    assert "NEED_SCOUT = 'Assign a scout first'" in js
    assert 'data-tip="${NEED_SCOUT}"' in js and "say(NEED_SCOUT" in js
    assert ".fx-msg" in css and ".fx-wc input:disabled{" in css and "pointer-events:none" in css


def test_unassign_button_remove_asks_first_and_every_write_says_what_happened():
    """Owner 2026-12-04 (N42, items 2-8): an Unassign button; Remove asks first; Added / Removed /
    Linked messages; a save keeps open games open; the scout stays saved when only the
    pre-ticks fail; the message says how many Sign / MP players were ticked."""
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert 'data-un="${' in js and ">Unassign</button>" in js and "closest('[data-un]')" in js
    assert "data-rmyes=" in js and "data-rmno" in js and "`Remove ${" in js and "`Removed: ${" in js
    assert "`Added: ${" in js and "Not in this view: change the window or clear filters" in js
    assert "`Linked: report to ${" in js
    assert "async function load(fresh = false, quiet = false)" in js and "const reload = () => load(true, true)" in js
    assert "await load();" not in js
    assert "Players not ticked: tick them below." in js
    assert "Sign / MP player" in js


def test_hand_added_games_carry_a_pill_and_one_leagues_option_lists_them_all():
    """Owner 2026-12-04 (option A): an "Added by hand" pill on the row (no more "(added by hand)"
    text); "Added by hand (n)" at the top of Leagues picks every hand-added game, whatever its
    competition, and only appears when there is one."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    assert "(added by hand)" not in js
    assert "const HAND = 'Added by hand'" in js
    assert '<span class="fx-pill hand">${HAND}</span>' in js
    assert "(sel.lg.has(HAND) && x.g.manual)" in js
    assert "${HAND} <span class=\"note\">(${nHand})</span>" in js
    assert ".fx-pill.hand" in (root / "static" / "css" / "fixtures.css").read_text()


def test_impect_form_is_shown_and_filtered_beside_the_club_form():
    """Owner 2026-12-04 (N46, option B): Last 5 games shows both sources, one labelled line each;
    a second Form row filters on Impect's IMPECT score with the same three rules."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    html = (root / "templates" / "fixtures.html").read_text()
    assert '<span class="fx-src">Overall</span>' in js and '<span class="fx-src">IMPECT</span>' in js and "dots(p.fi" in js
    assert 'data-g="iform"' in html and "Form (IMPECT per game)" in html
    for v in ("i5", "i10", "irise"):
        assert f'value="{v}"' in html
    assert "'iform'" in js and "p.im" in js


def test_live_or_video_is_chosen_per_assigned_game(db):
    """Owner 2026-12-04 (Home, N47): Live or Video is chosen when a scout is assigned. A new
    assignment starts Live; changing the scout keeps it; unassigning clears it."""
    c = _client("head_of_recruitment")
    c.post("/api/fixtures/assign", json={"key": "m:1", "name": "Joe Austin"}, headers=H)
    assert st.assignments(db)["m:1"]["how"] == "Live"
    assert c.post("/api/fixtures/how", json={"key": "m:1", "how": "Video"}, headers=H).json() == {"ok": True}
    c.post("/api/fixtures/assign", json={"key": "m:1", "name": "Cory Hall"}, headers=H)
    assert st.assignments(db)["m:1"] == {"user_id": None, "name": "Cory Hall", "how": "Video"}
    assert c.post("/api/fixtures/how", json={"key": "m:1", "how": "Radio"}, headers=H).status_code == 400
    assert c.post("/api/fixtures/how", json={"key": "m:9", "how": "Live"}, headers=H).status_code == 400   # not assigned
    assert _client("scout").post("/api/fixtures/how", json={"key": "m:1", "how": "Live"}, headers=H).status_code == 403
    c.post("/api/fixtures/assign", json={"key": "m:1", "name": ""}, headers=H)
    c.post("/api/fixtures/assign", json={"key": "m:1", "name": "Cory Hall"}, headers=H)
    assert st.assignments(db)["m:1"]["how"] == "Live"


def test_the_page_offers_live_or_video_once_a_scout_is_assigned():
    from pathlib import Path
    import lofc.web
    js = (Path(lofc.web.__file__).parent / "static" / "js" / "fixtures.js").read_text()
    assert "/api/fixtures/how" in js and "data-how" in js and "'Live'" in js and "'Video'" in js


def test_past_games_window_is_7_14_or_21_days():
    """Owner 2026-12-07 (N65): "Past 3 weeks" becomes "Past games" with 7 / 14 / 21 days."""
    now = pd.Timestamp("2026-12-07 12:00")
    for win, days in (("past7", 7), ("past14", 14), ("past", 21)):
        start, end = api.window(win, now)
        assert start == pd.Timestamp("2026-12-07") - pd.Timedelta(days=days) and end == now
        assert api.is_past(win)
    assert not api.is_past("7") and not api.is_past("14")


def test_past_excel_has_a_reports_sheet_with_the_scouts_full_comments():
    """Owner 2026-12-07 (N65): the Excel gains a "Reports" sheet -- one row per report at the
    games shown, with the scout's full comments."""
    from io import BytesIO
    from openpyxl import load_workbook
    d = _data()
    g = d["games"][0]
    g.update({"region": ["London & South East", None], "gp": {"7": 81},
              "reports": [{"p": "Form Man", "v": "Sign", "s": "Ann", "pid": 7, "sid": "s1", "grade": "A", "how": "Live"},
                          {"p": "Nobody", "v": "Monitor", "s": "Bob", "pid": None, "sid": "s2", "grade": "C", "how": "Video"}]})
    wb = load_workbook(BytesIO(api.workbook(d, ["m:1"], comments={"s1": "Dominant in the air.", "s2": "Faded late."})))
    assert "Reports" in wb.sheetnames
    rows = [r for r in wb["Reports"].values]
    assert rows[0] == ("Date", "Game", "Scout", "Live / Video", "Player", "Position", "Verdict", "Grade",
                       "Game Overall", "Scout's comments")
    assert rows[1] == ("Sun 29 Nov", "Leyton Orient v Bolton", "Ann", "Live", "Form Man", "Winger", "Sign", "A",
                       "81%", "Dominant in the air.")
    assert rows[2][4:] == ("Nobody", None, "Monitor", "C", None, "Faded late.")   # blank cells
    # coming games: no Reports sheet
    d2 = _data()
    assert "Reports" not in load_workbook(BytesIO(api.workbook(d2, ["m:1"]))).sheetnames


def test_past_games_page_has_days_covered_only_and_open_report():
    """Owner 2026-12-07 (N65, mockup approved): Past games with 7 / 14 / 21 days; a Covered only
    switch in By scout (off by default, owner 2026-12-07; on hides the not-covered games); his reports show
    Verdict, Grade, Season Overall, Game Overall and an Open report button."""
    from pathlib import Path
    import lofc.web
    root = Path(lofc.web.__file__).parent
    js = (root / "static" / "js" / "fixtures.js").read_text()
    html = (root / "templates" / "fixtures.html").read_text()
    assert ">Past games<" in html and "Past 3 weeks" not in html and "Past 3 weeks" not in js
    for w, l in (("past7", "7 days"), ("past14", "14 days"), ("past", "21 days")):
        assert f'data-d="{w}"' in html and l in html
    assert 'id="fx-cov"' in html and "Covered only" in html
    # owner 2026-12-07: OFF by default -- not-covered games are never hidden without asking
    assert '<button type="button" class="switch fx-cov" id="fx-cov" role="switch" aria-checked="false" hidden>' in html
    assert "covOnly = false" in js and "covOnly = st.cov === '1'" in js
    for t in ("<th>Grade</th>", "<th>Season Overall</th>", "<th>Game Overall</th>", "Open report",
              "/scout-reports?open="):
        assert t in js, t
