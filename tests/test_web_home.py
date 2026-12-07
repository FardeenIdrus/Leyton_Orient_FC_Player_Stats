"""Home = the weekly briefing (owner 2026-12-04): the page, its API and who sees what."""
import datetime as dt

import pandas as pd

from lofc.web.api import fixtures as fxa
from lofc.web.api import home as api
from web_fakes import FakeStore, login, make


def _client(role="head_of_recruitment", name="Ann Scout"):
    s = FakeStore()
    s.add(username="u", full_name=name, role=role, password="correct-horse-1")
    c, *_ = make(s)
    login(c, "u", "correct-horse-1")
    return c


def _fake_build(calls):
    def build(win, user, now=None, full=False):
        calls.append((win, full))
        P = {"7": {"n": "Jack Fletcher", "sq": 10, "pos": "Winger", "ov": 3.4, "pri": True, "watch": None,
                   "seen": True, "rep": [{"v": "Sign"}], "lg": 4},
             "8": {"n": "Quiet Star", "sq": 20, "pos": "Centre Back", "ov": 3.1, "pri": False, "watch": None,
                   "seen": False, "rep": [], "lg": 4, "age": 21}}
        g = {"key": "m:1", "at": "2026-12-02T15:00:00", "home": "Bolton", "away": "Wigan", "lg": "League One",
             "hs": 10, "as": 20, "scout": "Joe Austin", "how": "Video", "watch": [], "gp": {"7": 88},
             "stand": [{"pid": 8, "pct": 93}]}
        return {"games": [g], "players": P, "squads": {"20": {"name": "Wigan"}}, "season": 319,
                "now": "2026-12-04T12:00:00"}
    return build


def test_root_is_the_briefing_and_loads_its_script():
    r = _client().get("/")
    assert r.status_code == 200 and 'id="v-home"' in r.text and "js/home.js" in r.text and 'data-scout="0"' in r.text
    assert 'data-scout="1"' in _client("scout").get("/").text


def test_a_scout_gets_only_the_coming_games(monkeypatch):
    calls = []
    monkeypatch.setattr(fxa, "build", _fake_build(calls))
    c = _client("scout", name="Joe Austin")
    assert c.get("/api/home?view=prev").status_code == 403
    r = c.get("/api/home?view=next").json()
    assert calls == [("7", False)] and r["scout"] is True and r["figures"]["assigned"] == 1
    assert c.get("/api/home?view=next&weeks=3").status_code == 400


def test_staff_get_the_previous_week_and_every_assigned_game(monkeypatch):
    calls = []
    monkeypatch.setattr(fxa, "build", _fake_build(calls))
    reps = pd.DataFrame({"submission_id": ["s1"], "scout": ["Joe Austin"], "observation": ["Live"],
                         "player_name": ["Jack Fletcher"], "player_id": [7.0], "club_name": ["Bolton"],
                         "home_team": ["Bolton"], "away_team": ["Wigan"], "fixture_date": [dt.date(2026, 12, 2)],
                         "submitted_at": [dt.date(2026, 12, 3)], "verdict": ["Sign"], "grade": ["A"],
                         "positions_played": [["RW"]]})
    monkeypatch.setattr(api, "_reports", lambda a, b: reps)
    monkeypatch.setattr(api, "_today", lambda: dt.date(2026, 12, 4))
    c = _client("medical")                                   # not a scout: the staff view
    r = c.get("/api/home?view=prev").json()
    assert calls == [("past", True)]
    assert r["figures"] == {"live": 1, "video": 0, "reports": 1, "sign": 1}
    h = r["highlighted"][0]
    assert (h["n"], h["ov"], h["gm"], h["g"]) == ("Jack Fletcher", 3.4, 88, "A")
    assert [(s["n"], s["best"], s["club"]) for s in r["standouts"]] == [("Quiet Star", 93, "Wigan")]
    n = c.get("/api/home?view=next&weeks=2").json()
    assert calls[-1] == ("14", True) and n["games"][0]["how"] == "Video"


def test_home_is_in_the_nav_and_login_lands_there():
    r = _client().get("/players")
    assert '<a href="/"' in r.text and ">Home</a>" in r.text


# ---- N54 redesign + N57 sidebar (owner 2026-12-07; artifacts "Home redesign mockup") -------------
def _static(rel):
    from pathlib import Path
    import lofc.web
    return (Path(lofc.web.__file__).parent / "static" / rel).read_text()


def test_home_draws_the_week_strip_and_filters_games_by_day():
    js = _static("js/home.js")
    assert "hm-week" in js and "data-day" in js and "Show the whole week" in js
    assert "hm-shirt" in js                     # Highlighted players: the grade worn like a number


def test_home_uses_the_club_colours_and_condensed_display_type():
    css = _static("css/home.css")
    assert "--hm-wine" in css and "Barlow Condensed" in css


def test_every_page_can_hide_and_bring_back_the_menu():
    """N57: shown by default; Hide in the menu, Menu brings it back; the choice is remembered in
    the browser and applied before the page is drawn (a script in <head>, no inline script)."""
    t = _client().get("/").text
    assert 'id="nav-hide"' in t and 'id="nav-menu"' in t
    head = t.split("</head>")[0]
    assert "js/navpref.js" in head and "<script>" not in head
    pref = _static("js/navpref.js")
    assert "lofc.nav" in pref and "nonav" in pref
    shell = _static("js/shell.js")
    assert "nav-hide" in shell and "nav-menu" in shell and "lofc.nav" in shell
    css = _static("css/app.css")
    assert "html.nonav nav" in css and "html.nonav .app" in css


def test_home_heading_has_room_and_the_counts_stay_spread_across_the_top():
    """Owner 2026-12-07: on "2 weeks" the heading and dates were cramped. The counts stay spread
    across the top (pushing them right was tried and rejected); a wider gap, a slightly smaller
    heading and larger dates give the heading room."""
    import re
    from pathlib import Path
    import lofc.web
    css = (Path(lofc.web.__file__).parent / "static" / "css" / "home.css").read_text()
    head = re.search(r"\.hm-head\{([^}]*)\}", css).group(1)
    assert "grid-template-columns:auto minmax(0,1fr)" in head and "gap:18px 60px" in head
    assert "700 64px" in re.search(r"\.hm-mast h1\{([^}]*)\}", css).group(1)
    assert "500 24px" in re.search(r"\.hm-dates\{([^}]*)\}", css).group(1)


def test_barlow_condensed_is_served_from_our_own_server():
    """Owner 2026-12-07: the display font is self-hosted (OFL), so every computer shows the same
    lettering; no call to Google at page load."""
    import re
    from pathlib import Path
    import lofc.web
    base = Path(lofc.web.__file__).parent
    css = (base / "static" / "css" / "fonts.css").read_text()
    for w in ("500", "600", "700"):
        for sub in ("latin", "latin-ext"):
            f = base / "static" / "fonts" / "barlow-condensed" / f"bc-{w}-{sub}.woff2"
            assert f.exists() and f.read_bytes()[:4] == b"wOF2", f
            assert f"bc-{w}-{sub}.woff2" in css
    assert css.count("font-display:swap") == 6 and "googleapis" not in css
    assert (base / "static" / "fonts" / "barlow-condensed" / "OFL.txt").exists()
    page = (base / "templates" / "base.html").read_text()
    assert "css/fonts.css" in page and "fonts.googleapis" not in page


def test_font_files_are_served_as_fonts():
    """A woff2 sent as application/octet-stream may be refused by a strict browser."""
    r = _client().get("/static/fonts/barlow-condensed/bc-700-latin.woff2")
    assert r.status_code == 200 and r.headers["content-type"] == "font/woff2"
