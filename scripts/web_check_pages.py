"""Per-page definitions for scripts/web_check.py.

PAGES maps a page name (the `--pages` value) to:
  path       URL path of the page
  exercise   True (default): the generic exerciser clicks every discovered control
  scenarios  functions scenario(s, width) that script a multi-step journey

A page builder adds an entry here when a page ships (paths are best guesses from
docs/frontend.md; a path that 404s is reported as "not implemented", not as a failure).
A scenario that cannot find a control records a SKIPPED note rather than failing, so a
renamed label shows up in the summary instead of silently passing -- fix the label here.

Scenarios use `s.step(desc, fn)` (one timed, fully-checked action), `s.control(label)` to find
a select/input by its label, `s.snapshot()` (all control values + query string), and
`s.note(desc, failure)` for assertions.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urlencode, urlparse


def _radar_scroll(s, label):
    from web_check import radar_scroll_check     # lazy: web_check imports this module
    radar_scroll_check(s, label)


def _first_row(s):
    """First clickable result row / player link in the main ranking, or None."""
    for sel in ("main tr[data-href]", "main [data-href]", "main table tbody tr",
                "main a[href*='player']"):
        loc = s.page.locator(sel)
        if loc.count():
            return loc.first
    return None


def _pick_other(s, sel, desc):
    """Change a select to its first option that differs from the current one."""
    cur = sel.input_value()
    opts = sel.evaluate("e => [...e.options].filter(o => !o.disabled).map(o => o.value)")
    other = next((o for o in opts if o != cur), None)
    if other is None:
        s.note(desc, skipped="only one option")
        return False
    s.step(desc, lambda p: sel.select_option(value=other, timeout=3000))
    return True


def _need(s, label, kind="select"):
    c = s.control(label, kind)
    if c is None:
        s.note(f"find control '{label}'", skipped=f"no {kind} labelled {label!r} (update web_check_pages.py?)")
    return c


# -- Players ----------------------------------------------------------------------------

def _fold(s, name):
    """Open a filter fold-out ('more filters' / 'metric filters') if it is closed."""
    b = s.page.get_by_role("button", name=re.compile(name, re.I)).first
    if b.count() and b.get_attribute("aria-expanded") != "true":
        s.step(f"players: open {name}", lambda p: b.click(timeout=3000))


def _go_card(s, desc, click):
    """Click something that opens the player card and wait for it. The card is another page
    (checked by its own entry); here only the hand-off is asserted: it opens, with a way back."""
    s.rec.drain()
    t0 = time.perf_counter()
    try:
        click()
        s.page.wait_for_url(re.compile(r"/player/\d+/\d+/\d+"), timeout=6000)
    except Exception as e:
        return s.note(desc, f"did not reach the card: {str(e).splitlines()[0][:120]}")
    secs = s.settle(t0)
    s.rec.drain()
    s.note(desc, None if re.search(r"back=", s.page.url) else f"no back link in {s.page.url}")
    return secs


def _rows(s):
    return s.page.locator("#pl-body tr[data-href]").count()


def players_exercise_controls(s, w):
    """The generic exerciser over every filter control. Table rows are excluded from its
    sampling (there are ~1,000 of them and each click leaves the page for the card); rows are
    covered by the open/back scenarios below."""
    g = s.exercise.__globals__
    orig = g["sample_controls"]
    g["sample_controls"] = lambda cs, **kw: orig([c for c in cs if c["kind"] != "row"], **kw)
    try:
        s.exercise("/players?season=318&position=Winger")
    finally:
        g["sample_controls"] = orig


def players_first_view(s, w):
    """The ranking is visible without scrolling at 1440x900: the first rows sit inside the
    viewport, and the page opens on the live season like Streamlit."""
    s.goto("/players?position=Winger", check=False)
    first = s.page.locator("#pl-body tr[data-href]").first
    box = first.bounding_box() if first.count() else None
    if box is None:
        return s.note("players: ranking visible without scrolling", skipped="no ranking row")
    s.note("players: first ranked row inside the 1440x900 viewport",
           None if box["y"] + box["height"] <= 900 else
           f"first row ends at y={box['y'] + box['height']:.0f}px (viewport 900)")
    third = s.page.locator("#pl-body tr[data-href]").nth(4)
    if third.count() and w == 1440:
        b5 = third.bounding_box()
        s.note("players: at least five rows visible without scrolling",
               None if b5 and b5["y"] + b5["height"] <= 900 else f"5th row at y={b5 and b5['y']}")


def players_layout_widths(s, w):
    """Nothing overflows with both fold-outs open (and affordability on) at every width."""
    for width in s.widths:
        s.page.set_viewport_size({"width": width, "height": 900})
        s.goto("/players?season=318&position=Winger&money=1", check=True, desc=f"players: layout, money on @{width}")
        for name in ("more filters", "metric filters"):
            _fold(s, name)
        s.step(f"players: folds open @{width}", lambda p: p.wait_for_timeout(200))
        s.shot("filters_open", width)
    s.page.set_viewport_size({"width": w, "height": 900})


def players_more_reset(s, w):
    """Owner 2026-11-20: "Reset filters" clears every More-filters control (minutes, foot, ...)
    and keeps position and the metric filters; the fields sit on one grid (same tops)."""
    s.goto("/players?season=318&position=Winger&min_minutes=900&foot=Left&loan=On+loan&pct_ball_wins=40",
           check=False)
    _fold(s, "more filters")
    tops = s.page.evaluate("""() => [...document.querySelectorAll('#more .fl:first-child > .f')]
        .filter(f => f.offsetParent).map(f => Math.round(f.getBoundingClientRect().top))""")
    rows = sorted(set(tops))
    s.note("players: More filters fields line up in rows of four",
           None if tops and len(rows) <= 2 and all(tops.count(r) <= 4 for r in rows) else f"tops {tops}")
    s.step("players: Reset filters", lambda p: p.locator("#more-reset").click(timeout=3000))
    s.page.wait_for_timeout(300)
    u = s.page.url
    s.note("players: Reset filters clears minutes, foot and loan only",
           None if "min_minutes" not in u and "foot=" not in u and "loan=" not in u
           and "position=Winger" in u and "pct_ball_wins=40" in u else u)


def players_fits_card(s, w):
    """The old Scouts column is gone (owner 2026-11-16): the default list fits its card with no
    sideways scroll at 1280 and 1440; the scroll stays only for money on / Rank as < 1380."""
    for width in (1280, 1440):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.goto("/players?season=318&position=Centre%20Forward", check=False)
        _wait_js(s, "() => document.querySelectorAll('#pl-body tr[data-href]').length > 0")
        g = s.page.evaluate("""() => { const t = document.querySelector('#tw');
            return {scroll: t.hasAttribute('data-scroll-x'), over: t.scrollWidth - t.clientWidth,
                    heads: [...document.querySelectorAll('#pl-head th')].map(h => h.innerText.trim())}; }""")
        s.note(f"players: no Scouts column @{width}", None if not any(h.startswith("Scouts") for h in g["heads"]) else str(g["heads"]))
        s.note(f"players: no sideways scroll @{width}", None if not g["scroll"] else "data-scroll-x on")
        s.note(f"players: list fits its card @{width}", None if g["over"] <= 1 else f"{g['over']}px wider")
        s.shot("fits_card", width)
        s.goto("/players?season=318&position=Centre%20Forward&money=1", check=False)
        _wait_js(s, "() => document.querySelector('#tw')?.hasAttribute('data-scroll-x')")
        s.note(f"players: money on scrolls sideways @{width}",
               None if s.page.evaluate("() => document.querySelector('#tw').hasAttribute('data-scroll-x')") else "no scroll")
    s.page.set_viewport_size({"width": w, "height": 900})


def players_position_season_open_back(s, w):
    """change position -> season -> open a player -> browser back keeps both choices."""
    pos, sea = _need(s, "position"), _need(s, "season")
    if pos is None or sea is None:
        return
    _pick_other(s, pos, "players: change position")
    _pick_other(s, sea, "players: change season")
    snap = s.snapshot()
    row = _first_row(s)
    if row is None:
        return s.note("players: open a player", skipped="no ranking row found")
    _go_card(s, "players: row opens the player card with a way back", lambda: row.click(timeout=3000))
    s.shot("card_open", w)
    s.step("players: browser back", lambda p: p.go_back(), expect_nav=True)
    snap2 = s.snapshot()
    s.note("players: back restores filters",
           None if snap2 == snap else f"before {snap} / after {snap2}")


def players_filter_open_back(s, w):
    """a More-filters choice, then open a player, then back: the filter is still applied."""
    s.goto("/players?season=318&position=Winger", check=False)
    _fold(s, "more filters")
    ct = s.control("contract")
    if ct is None:
        return s.note("players: filter -> open -> back", skipped="no Contract expiry select")
    _pick_other(s, ct, "players: change contract expiry")
    snap = s.snapshot()
    row = _first_row(s)
    if row is None:
        return s.note("players: filter -> open -> back", skipped="no ranking row")
    _go_card(s, "players: open from the filtered list", lambda: row.click(timeout=3000))
    s.step("players: back from card", lambda p: p.go_back(), expect_nav=True)
    s.note("players: filter kept after back", None if s.snapshot() == snap
           else f"before {snap} / after {s.snapshot()}")


def players_leagues(s, w):
    """Leagues pop-over: untick a league -> chip + URL + shorter or equal list; 'All leagues' resets."""
    s.goto("/players?season=318&position=Winger", check=False)
    btn = s.page.get_by_role("button", name=re.compile(r"^(All leagues|.+ leagues?)\b.*"), exact=False)
    btn = s.page.locator("#leagues-btn")
    before = _rows(s)
    s.step("players: open Leagues", lambda p: btn.click(timeout=3000))
    boxes = s.page.locator("#leagues-list input[type=checkbox]")
    if boxes.count() < 2:
        return s.note("players: leagues", skipped="fewer than two leagues")
    target = s.page.locator("#leagues-list input[value='League Two']")
    target = target if target.count() else boxes.nth(1)
    s.step("players: untick all leagues", lambda p: p.locator("#leagues-none").click(timeout=3000))
    s.step("players: tick one league", lambda p: target.check(timeout=3000))
    s.note("players: leagues in the URL", None if "leagues=" in s.page.url else f"url {s.page.url}")
    s.note("players: list narrowed to the league", None if 0 < _rows(s) <= before else f"{before} -> {_rows(s)}")
    chips = s.page.inner_text("#active")
    s.note("players: active-filter chip names the league", None if target.get_attribute("value") in chips else chips)
    s.step("players: All leagues resets", lambda p: p.locator("#leagues-all").click(timeout=3000))
    s.note("players: reset restores the list", None if _rows(s) == before else f"{before} -> {_rows(s)}")


def players_chip_remove(s, w):
    """A removable chip undoes its filter without a reload."""
    s.goto("/players?season=318&position=Winger&max_age=22", check=False)
    chip = s.page.locator("#active [data-remove='max_age']")
    if not chip.count():
        return s.note("players: remove a chip", skipped="no Max age chip")
    n = _rows(s)
    s.step("players: remove the Max age chip", lambda p: chip.click(timeout=3000))
    s.note("players: URL no longer has max_age", None if "max_age" not in s.page.url else s.page.url)
    s.note("players: list grows when the cap is removed", None if _rows(s) > n else f"{n} -> {_rows(s)}")


def players_search_other_position(s, w):
    """search finds a player from another position's pool; picking him opens his card with
    the Position switched in the way back."""
    s.goto("/players?season=318&position=Winger", check=False)
    box = s.control("search", "text")
    if box is None:
        return s.note("players: search another position", skipped="no search box")
    s.step("players: search a defender", lambda p: box.fill("Mendez", timeout=3000))
    res = s.page.locator("#search-results [data-action=pick]")
    try:
        res.first.wait_for(timeout=4000)
    except Exception:
        pass
    if not res.count():
        return s.note("players: search another position", skipped="no result for 'Mendez'")
    positions = {t.split("·")[-2].strip() for t in res.all_inner_texts() if t.count("·") >= 2}
    s.note("players: results span more than one position", None if len(positions) >= 2 else f"only {positions}")
    other = next((r for r in res.all() if "Winger" not in r.inner_text()), res.first)
    _go_card(s, "players: picking a result opens his card", lambda: other.click(timeout=3000))
    s.note("players: back link returns to /players",
           None if re.search(r"back=%2Fplayers", s.page.url) else s.page.url)
    s.step("players: back to the list", lambda p: p.go_back(), expect_nav=True)


def players_clear_search(s, w):
    s.goto("/players", check=False)
    box = s.control("search", "text")
    clear = s.page.locator("#search-clear")
    if box is None:
        return s.note("players: clear search", skipped="no search box")
    s.note("players: Clear is disabled when the box is empty", None if clear.is_disabled() else "enabled")
    s.step("players: type", lambda p: box.fill("ab", timeout=3000))
    s.step("players: Clear", lambda p: clear.click(timeout=3000))
    s.note("players: Clear empties the box", None if box.input_value() == "" else box.input_value())


def players_sort(s, w):
    """Header click sorts (asc, desc, then back to the ranking) via the API, no reload."""
    s.goto("/players?season=318&position=Winger", check=False)
    head = s.page.locator("#pl-head [data-sort='Age']")
    if not head.count():
        return s.note("players: sort", skipped="no Age header")
    s.step("players: sort by Age (asc)", lambda p: head.click(timeout=3000))
    ages = [t for t in s.page.locator("#pl-body tr td:nth-child(6)").all_inner_texts()[:40] if t != "—"]
    vals = [float(a) for a in ages]
    s.note("players: Age ascending", None if vals == sorted(vals) else f"{vals[:8]}")
    s.step("players: sort by Age (desc)", lambda p: head.click(timeout=3000))
    s.step("players: sort off", lambda p: head.click(timeout=3000))
    s.note("players: sort off clears the URL", None if "sort=" not in s.page.url else s.page.url)


def players_money(s, w):
    """Affordability on: money columns, budget/wage controls (wage slider and GBP box stay in
    step), signable switch, info-bar count; off removes them again."""
    s.goto("/players?season=318&position=Winger", check=False)
    _fold(s, "more filters")
    sw = s.page.get_by_label("Show affordability (modelled)")
    s.step("players: affordability on", lambda p: sw.check(timeout=3000))
    head = s.page.inner_text("#pl-head")
    s.note("players: money columns appear", None if all(k in head for k in (
        "Market value", "Est. wage", "Below fair value", "Fee in budget", "Wages in budget")) else head)
    s.note("players: count line has the budget breakdown",
           None if "affordable on both" in s.page.inner_text("#count-cap") else s.page.inner_text("#count-cap"))
    s.note("players: info bar gains 'affordable now'",
           None if "affordable now" in s.page.inner_text("#infobar") else "missing")
    wage_before = s.page.locator("#f-wage").input_value()
    s.step("players: wage slider to 3x", lambda p: p.locator("#f-wagex").evaluate(
        "(e) => { e.value = 3; e.dispatchEvent(new Event('input', {bubbles: true})); "
        "e.dispatchEvent(new Event('change', {bubbles: true})); }"))
    s.page.wait_for_timeout(400)
    wage_after = s.page.locator("#f-wage").input_value()
    s.note("players: GBP box follows the wage slider",
           None if wage_after and wage_after != wage_before and int(wage_after) == 3 * int(wage_before) else f"{wage_before} -> {wage_after}")
    s.step("players: budget to 20", lambda p: (p.locator("#f-budget-num").fill("20"), p.locator("#f-budget-num").press("Enter")))
    s.note("players: budget slider follows the number box",
           None if s.page.locator("#f-budget").input_value() == "20" else s.page.locator("#f-budget").input_value())
    sig = s.page.get_by_label("Only signable players")
    s.step("players: signable off", lambda p: sig.uncheck(timeout=3000))
    s.step("players: affordability off", lambda p: sw.uncheck(timeout=3000))
    s.note("players: money columns gone", None if "Market value" not in s.page.inner_text("#pl-head") else "still there")


def players_metric_filters(s, w):
    """Metric filters: a Performance slider narrows the list, a physical one can hide players
    with no value (and says so), Reset restores."""
    s.goto("/players?season=318&position=Winger", check=False)
    _fold(s, "metric filters")
    n = _rows(s)
    first = s.page.locator("#pf-sliders input[type=range]").first
    if not first.count():
        return s.note("players: metric filters", skipped="no Performance sliders")
    s.step("players: Performance slider to 70", lambda p: first.evaluate(
        "(e) => { e.value = 70; e.dispatchEvent(new Event('input', {bubbles: true})); "
        "e.dispatchEvent(new Event('change', {bubbles: true})); }"))
    s.note("players: list narrowed", None if 0 < _rows(s) < n else f"{n} -> {_rows(s)}")
    s.note("players: button counts active filters",
           None if "1 active" in s.page.inner_text("#mf-btn") else s.page.inner_text("#mf-btn"))
    tab = s.page.locator("#ph-tabs button", has_text="Speed")
    if tab.count():
        s.step("players: Speed tab", lambda p: tab.first.click(timeout=3000))
        sl = s.page.locator("#ph-sliders [data-group]:not([hidden]) input[type=range]").first
        s.step("players: Top speed minimum to max", lambda p: sl.evaluate(
            "(e) => { e.value = e.max; e.dispatchEvent(new Event('input', {bubbles: true})); "
            "e.dispatchEvent(new Event('change', {bubbles: true})); }"))
        s.note("players: hidden-for-no-data notice is large and plain or absent",
               None if not s.page.locator("#pl-hidden .notice").count()
               or re.search(r"^\d+ hidden: no data for an active metric filter\.$",
                            s.page.inner_text("#pl-hidden .notice").strip()) else s.page.inner_text("#pl-hidden"))
    s.step("players: Reset metric filters", lambda p: p.locator("#mf-reset").click(timeout=3000))
    s.note("players: reset restores the list", None if _rows(s) == n else f"{n} -> {_rows(s)}")


def players_scout_verdicts(s, w):
    """Scout verdicts column (owner 2026-11-16): count pills with each scout's latest verdict on
    hover; the "Scout verdict" filter narrows the list, sits in the URL and is remembered."""
    s.goto("/players?season=319&position=Centre%20Forward", check=False)
    if not _wait_js(s, "() => document.querySelectorAll('#pl-body tr[data-href]').length > 0"):
        return s.note("players: scout verdicts", skipped="no ranking rows")
    s.note("players: Scout verdicts column", None if "Scout verdicts" in s.page.inner_text("#pl-head")
           else s.page.inner_text("#pl-head"))
    with_pills = s.page.locator("#pl-body td.vd:has(.pill)")
    s.note("players: a player with reports shows pills",
           None if with_pills.count() else "no verdict pills on 2026/27 centre forwards")
    if with_pills.count():
        tip = with_pills.first.get_attribute("title") or ""
        pill = with_pills.first.locator(".pill").first.inner_text()
        s.note("players: verdict pill reads '<n> <verdict>'",
               None if re.fullmatch(r"\d+ .+", pill.strip()) else repr(pill))
        s.note("players: tooltip lists each scout's latest verdict and date",
               None if tip and all(re.fullmatch(r".+: .+ · (\d{1,2} \w{3} \d{4}|—)", ln)
                                   for ln in tip.splitlines()) else repr(tip))
        with_pills.first.scroll_into_view_if_needed()
        s.shot("scout_verdicts", w)
    n = _rows(s)
    _fold(s, "more filters")
    sel = s.page.locator("#f-scout")
    opts = sel.evaluate("e => [...e.options].map(o => o.value)")
    s.note("players: Scout verdict choices",
           None if opts == ["Any", "Has a scout report", "Sign", "Monitor Priority", "Monitor", "Don't sign"]
           else str(opts))
    s.step("players: Scout verdict = Has a scout report",
           lambda p: sel.select_option(value="Has a scout report", timeout=3000))
    has = _rows(s)
    s.note("players: filter narrows the list", None if 0 < has < n else f"{n} -> {has}")
    s.note("players: every row has a scout report",
           None if s.page.locator("#pl-body td.vd:not(:has(.pill))").count() == 0 else "a row without pills")
    s.note("players: filter in the URL", None if "scout=Has" in s.page.url else s.page.url)
    s.step("players: Scout verdict = Sign", lambda p: sel.select_option(value="Sign", timeout=3000))
    tips = s.page.eval_on_selector_all("#pl-body td.vd", "es => es.map(e => e.title)")
    s.note("players: Sign = some scout's latest verdict is Sign",
           None if all(re.search(r": Sign · ", t) for t in tips) else f"{len(tips)} rows, e.g. {tips[:2]}")
    s.note("players: Sign in the URL", None if "scout=Sign" in s.page.url else s.page.url)
    s.shot("scout_verdict_filter", w)
    url = s.page.url
    s.goto(urlparse(url).path + "?" + urlparse(url).query, check=False)
    s.note("players: filter reopens from the URL",
           None if _wait_js(s, _VALUE_IS, ["#f-scout", "Sign"]) else s.page.locator("#f-scout").input_value())
    _nav_round_trip(s, "players", "/players")
    s.note("players: Scout verdict remembered",
           None if _wait_js(s, _VALUE_IS, ["#f-scout", "Sign"]) and "scout=Sign" in s.page.url
           else f"{s.page.url} / {s.page.locator('#f-scout').input_value()}")
    _fold(s, "more filters")
    s.step("players: Scout verdict = Any", lambda p: p.locator("#f-scout").select_option(value="Any", timeout=3000))
    s.note("players: Any leaves the URL", None if "scout=" not in s.page.url else s.page.url)


def nav_no_assess(s, w):
    """Assess and Sign-off retired (owner 2026-11-16): not in the nav or on Home; old links
    land on Players."""
    links = s.page.eval_on_selector_all("nav a", "es => es.map(e => e.textContent.trim())")
    s.note("nav: no Assess / Sign-off", None if not {"Assess", "Sign-off"} & set(links) else str(links))
    s.note("home: no Assess / Sign-off link",
           None if not s.page.locator("#v-home a[href^='/assess'], #v-home a[href^='/sign-off']").count()
           else "link shown")
    for old in ("/assess", "/sign-off", "/signoff", "/assess?player=39154&competition=5&season=318"):
        s.step(f"open {old}", lambda p, o=old: p.goto(s.base + o), expect_nav=True)
        s.note(f"{old} redirects to Players", None if urlparse(s.page.url).path == "/players" else s.page.url)


def players_download(s, w):
    s.goto("/players?season=318&position=Winger", check=False)
    link = s.page.locator("#csv")
    href = link.get_attribute("href") or ""
    s.note("players: CSV link carries the filters", None if "position=Winger" in href and "season=318" in href else href)
    got = s.page.evaluate("(h) => fetch(h).then(r => r.text().then(t => [r.status, t.split('\\n')[0]]))", href)
    s.note("players: CSV downloads with today's header", None if got[0] == 200 and got[1].startswith("League,Rank in league,Player,Club") else str(got))


def players_history_and_url(s, w):
    """two changes, back x2, forward x2 restore state; the final URL reopens identically."""
    s.goto("/players", check=False)
    pos, sea = s.control("position"), s.control("season")
    if pos is None or sea is None:
        return s.note("players: history", skipped="position / season selects not found")
    states = [s.snapshot()]
    for sel, d in ((pos, "position"), (sea, "season")):
        if _pick_other(s, sel, f"players: history change {d}"):
            states.append(s.snapshot())
    if len(states) < 3:
        return
    for i in (1, 0):
        s.step(f"players: back to state {i}", lambda p: p.go_back())
        s.note(f"players: back restores state {i}", None if s.snapshot() == states[i]
               else f"expected {states[i]}, got {s.snapshot()}")
    for i in (1, 2):
        s.step(f"players: forward to state {i}", lambda p: p.go_forward())
        s.note(f"players: forward restores state {i}", None if s.snapshot() == states[i]
               else f"expected {states[i]}, got {s.snapshot()}")
    url = s.page.url
    other = s.page.context.new_page()
    try:
        from web_check import open_fresh
        got = open_fresh(other, url)
    finally:
        other.close()
    s.note("players: URL is shareable", None if got == states[2]
           else f"{url} reopened as {got}, expected {states[2]}")


# -- Login (not authenticated) ----------------------------------------------------------

def login_scenarios(s):
    """A wrong password is rejected with a visible message and no console errors; the 401 is
    deliberate. Uses a random non-existent username, so no real account is ever locked."""
    s.rec.allow_status = {401, 403, 429}
    s.goto("/login", check=False)
    user = s.page.locator('input[name="username"], input[type="text"]').first
    pw = s.page.locator('input[type="password"]').first

    def bad_login(p):
        user.fill("webcheck_nobody")
        pw.fill("not-the-password-" + str(time.time_ns()))
        p.locator('button[type="submit"], input[type="submit"], form button').first.click()
    s.step("login: wrong password", bad_login, expect_nav=True)
    s.note("login: still on /login after wrong password",
           None if "/login" in urlparse(s.page.url).path else f"ended on {s.page.url}")
    s.note("login: an error message is shown",
           None if re.search(r"invalid|incorrect|wrong|failed|try again", s.page.inner_text("body"), re.I)
           else "no visible error text after a failed login")
    s.rec.allow_status = set()


# -- Player card ---------------------------------------------------------------------------
# One URL per case the card must survive (real local database): a centre forward, a goalkeeper
# (no output tiles, no physical), a 2024/25 row (no physical data), a 2026/27 row, a Leyton
# Orient player (the squad section says "other"), a loanee at Orient, a player with scout
# reports, and one with a long injury record who played in two leagues.
CARD_PLAYERS = [
    ("centre forward", "/player/47357/5/318"),
    ("goalkeeper", "/player/44875/3/318"),
    ("2024/25, no physical data", "/player/39154/5/317"),
    ("2026/27", "/player/47357/5/319"),
    ("Leyton Orient player", "/player/24835/4/318"),
    ("loanee at Orient", "/player/391964/903/318"),
    ("scout reports", "/player/52132/3/318"),
    ("injury record, two leagues", "/player/3581/3/318"),
]


def card_game_performances(s, w):
    """Owner 2026-11-23 (phase 4 + N21): "Game performances" -- Overall / Performance / Physical
    / Impect tabs (Impect: IMPECT / Offensive / Defensive), a % on every rated dot, Top /
    Average / Low counts, the right note per tab; click a dot -> that game's tables; Excel."""
    path = "/player/18630/901/319"            # a Scottish Premiership winger with 14 games (local data)
    s.goto(path, check=False)
    box = s.page.locator("#c-games")
    try:
        box.wait_for(state="visible", timeout=8000)
    except Exception:
        return s.note("card: game performances", skipped="no match data for this player here")
    # owner 2026-11-23: on first open the chart was drawn while the page was hidden (tiny)
    s.page.wait_for_timeout(400)
    fit = s.page.evaluate("() => { const b = document.querySelector('#gp'), v = b.querySelector('svg');"
                          " return v ? [Math.round(v.getBoundingClientRect().width), b.clientWidth] : [0, b.clientWidth]; }")
    s.note("card: game chart opens at the card's full width", None if fit[0] and abs(fit[0] - max(520, fit[1])) <= 2 else str(fit))
    rated = "#gp svg circle.gp-t, #gp svg circle.gp-a, #gp svg circle.gp-l"
    tabs = s.page.inner_text("#gp-tabs")
    s.note("card: Overall / Performance / Physical / Impect tabs",
           None if all(k in tabs for k in ("Overall", "Performance", "Physical", "Impect")) else tabs)
    dots, pcts = s.page.locator(rated).count(), s.page.locator("#gp svg .gp-pct").count()
    s.note("card: a % above every rated dot", None if dots and pcts >= dots else f"{dots} dots, {pcts} %")
    s.note("card: Top / Average / Low counts", None if all(k in s.page.inner_text("#gp-counts") for k in ("Top", "Average", "Low"))
           else s.page.inner_text("#gp-counts"))
    # owner 2026-11-27 (N26, option A): one line names the pool; a game's scores are one table
    s.note("card: one line names the pool of games", None if s.page.inner_text("#gp-sub").startswith("Each game vs every")
           else s.page.inner_text("#gp-sub"))
    s.note("card: no paragraph under the chart on the club tabs", None if s.page.locator("#gp-note").is_hidden() else "shown")
    heads = s.page.locator("#gd table.gd-score thead").inner_text() if s.page.locator("#gd table.gd-score").count() else ""
    rows = s.page.locator("#gd table.gd-score tbody tr").count()
    s.note("card: game scores: Score / Band (1 to 5) / Better than",
           None if "Band (1 to 5)" in heads and "Better than (% of games)" in heads and rows == 4 else f"{heads!r} {rows} rows")
    s.note("card: Impect row says no band", None if "no band" in s.page.locator("#gd table.gd-score tbody tr").last.inner_text() else "missing")
    cut = s.page.evaluate("() => [...document.querySelectorAll('#gp svg .gp-opp')].some(t => t.textContent.includes('…'))")
    rows2 = s.page.evaluate("() => { const t = [...document.querySelectorAll('#gp svg .gp-opp')]; return t.length > 1 && t[0].getAttribute('y') !== t[1].getAttribute('y'); }")
    s.note("card: club names not cut when there is room", None if rows2 or not cut else "a name ends in …")
    # owner 2026-11-23: the metric tables are closed until asked for
    s.note("card: game metric tables closed on open",
           None if s.page.locator("#gd .gd-tbl").count() == 0 and s.page.locator("#gd-more").count() == 1
           else "tables shown or no button")
    try:
        box.screenshot(path=str(s.out / f"card_game_performances_closed_{w}.png"))
    except Exception:                                   # noqa: BLE001 -- screenshot only
        pass
    s.step("card: Show all metrics", lambda p: p.locator("#gd-more").click(timeout=3000))
    try:
        s.page.locator("#gd .gd-tbl tbody tr").first.wait_for(timeout=6000)
        n = s.page.locator("#gd .gd-tbl").count()
        s.note("card: the open game shows Performance and Physical tables", None if n == 2 else f"{n} tables")
    except Exception as e:                              # noqa: BLE001
        s.note("card: the open game shows Performance and Physical tables", str(e).splitlines()[0][:120])
    pct_text = "() => [...document.querySelectorAll('#gp svg .gp-pct')].map(t => t.textContent)"
    # owner 2026-11-24: drawn at real size -- the same height at every width (and zoomed out),
    # no overlapping labels, and a hover tip on every dot
    for width in (1280, 1920, 2560):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.page.wait_for_timeout(350)
        h = s.page.evaluate("() => document.querySelector('#gp svg')?.getBoundingClientRect().height || 0")
        s.note(f"card: game chart a fixed height @{width}", None if 0 < h <= 300 else f"{h:.0f}px")
        clash = s.page.evaluate("""() => { const t = [...document.querySelectorAll('#gp svg .gp-opp')].map(e => e.getBoundingClientRect());
            for (let i = 0; i < t.length; i++) for (let j = i + 1; j < t.length; j++) { const a = t[i], b = t[j];
              if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) return [i, j]; }
            return null; }""")
        s.note(f"card: game chart labels do not overlap @{width}", None if not clash else str(clash))
        over = s.page.evaluate("() => { const c = document.querySelector('#c-games'); return c.scrollWidth - c.clientWidth; }")
        s.note(f"card: game panel fits its card @{width}", None if over <= 1 else f"{over}px wider")
    s.page.set_viewport_size({"width": w, "height": 900})
    s.page.wait_for_timeout(350)
    hits = s.page.locator("#gp svg .gp-hit")
    hit = hits.first
    hit.scroll_into_view_if_needed()
    s.page.wait_for_timeout(200)
    bb = hit.bounding_box()
    s.page.mouse.move(bb["x"] + bb["width"] / 2 - 3, bb["y"] + bb["height"] / 2)
    s.page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    s.page.wait_for_timeout(150)
    tip = s.page.evaluate("() => { const t = document.querySelector('.tip'); return t && !t.hidden ? t.textContent : ''; }")
    s.note("card: hovering a dot names the game", None if "min" in tip and ("better than" in tip or "no rating" in tip) else repr(tip))
    # clicking the first game opens it
    first_head = s.page.inner_text("#gd .gd-h")
    s.step("card: click the first game", lambda p: hit.click(timeout=3000))
    s.page.wait_for_timeout(400)
    s.note("card: clicking a dot opens that game", None if s.page.inner_text("#gd .gd-h") != first_head else "same game")
    try:
        s.page.locator("#gd .gd-tbl tbody tr").first.wait_for(timeout=6000)
        s.note("card: metrics stay open on another game", None)
    except Exception as e:                              # noqa: BLE001
        s.note("card: metrics stay open on another game", str(e).splitlines()[0][:120])
    before = s.page.evaluate(pct_text)
    s.step("card: Impect tab", lambda p: p.locator('#gp-tabs [data-gp="impect"]').click(timeout=3000))
    s.note("card: Impect note says match totals", None if s.page.inner_text("#gp-note").startswith("Match totals (not scaled to 90). Impect's site groups positions differently, so its % can differ.")
           else s.page.inner_text("#gp-note"))
    s.step("card: Offensive", lambda p: p.locator('#gp-imp [data-gpi="offensive"]').click(timeout=3000))
    after = s.page.evaluate(pct_text)
    s.note("card: switch redraws the dots", None if before != after else "same")
    href = s.page.evaluate("() => document.querySelector('#gp-xl')?.href || ''")   # absolute
    r = s.page.request.get(href) if href else None
    s.note("card: Excel downloads a workbook",
           None if r is not None and r.status == 200 and r.body()[:2] == b"PK" else f"{href} -> {r.status if r else 'no link'}")
    s.step("card: Overall tab", lambda p: p.locator('#gp-tabs [data-gp="overall"]').click(timeout=3000))
    box.scroll_into_view_if_needed()
    try:
        box.screenshot(path=str(s.out / f"card_game_performances_{w}.png"))
    except Exception:                                   # noqa: BLE001 -- screenshot only
        pass


def card_game_performances_empty(s, w):
    """Owner 2026-11-27 (N26): a player with no game data keeps the section, with one line."""
    s.goto("/player/47357/5/319", check=False)        # English league: no game data on the Mac
    box = s.page.locator("#c-games")
    try:
        box.wait_for(state="visible", timeout=8000)
    except Exception:                                   # noqa: BLE001
        return s.note("card: no game data shows one line", "section hidden")
    sub = s.page.inner_text("#gp-sub")
    if sub.startswith("Each game vs"):
        return s.note("card: no game data shows one line", skipped="this player has game data here")
    s.note("card: no game data shows one line",
           None if sub == "No game data for him this season." and s.page.locator("#gp-tabs").is_hidden() else repr(sub))
    try:
        box.screenshot(path=str(s.out / f"card_game_performances_empty_{w}.png"))
    except Exception:                                   # noqa: BLE001 -- screenshot only
        pass


def card_unranked_player(s, w):
    """Owner 2026-11-30 (N32 item 2): a player under the ranking minutes (337 min, League One)
    opens with a score for the minutes he has played and no rank."""
    s.goto("/player/24835/4/319", check=True, desc="card: unranked player (337 min)")
    try:
        s.page.locator("#r-tiles .score").first.wait_for(timeout=8000)
    except Exception:                                   # noqa: BLE001
        return s.note("card: unranked player opens", "no rating tiles")
    note = s.page.inner_text("#r-notrated")
    s.note("card: unranked player says it is not ranked", None if note.startswith("Based on 337 minutes. Not ranked") else repr(note))
    vals = s.page.locator("#r-tiles .score .v").all_inner_texts()
    s.note("card: unranked player has scores", None if vals and any(v.strip() not in ("", "—") for v in vals) else str(vals))


def card_generate_report(s, w):
    """Owner 2026-12-04 (N49): Generate report on the card opens his report, already generated."""
    s.goto("/player/39154/5/318", check=False)
    b = s.page.locator("#h-report")
    s.note("card: Generate report button", None if b.count() and b.is_visible() else "missing")
    if not b.count():
        return
    s.step("card: Generate report", lambda p: b.click(timeout=3000), expect_nav=True)
    ok = "/report" in s.page.url and "player=39154" in s.page.url
    try:
        s.page.wait_for_function("() => (document.querySelector('#v-body')?.textContent || '').trim().length > 0", timeout=15000)
        loaded = True
    except Exception:
        loaded = False
    s.note("card: report opens for this player", None if ok and loaded else f"{s.page.url} loaded={loaded}")
    s.shot("card_generate_report", w)
    # owner 2026-12-07: the report has a way back to the player page it was opened from
    back = s.page.locator("#back")
    label = back.inner_text() if back.count() and back.is_visible() else ""
    s.note("report: back link names the player", None if label.startswith("← Back to ") and label != "← Back" else repr(label))
    if label:
        s.step("report: back to the player", lambda p: back.click(timeout=3000), expect_nav=True)
        s.note("report: back returns to his page", None if "/player/39154/5/318" in s.page.url else s.page.url)


def card_other_players(s, w):
    """Every case above loads clean: no console error, no None/nan, nothing past its card."""
    for label, path in CARD_PLAYERS:
        s.goto(path, check=True, desc=f"card: {label} ({path})")
        s.shot("case_" + re.sub(r"\W+", "_", label), w, full=True)
        body = s.page.inner_text("main")
        s.note(f"card: {label} shows its sections",
               None if all(t in body for t in ("Season by season", "Playing style", "Packing zones",
                                               "Availability and injury record"))
               else "a section heading is missing")


def card_redesign(s, w):
    """Owner 2026-12-07 (N58 + N56): Drinan, League Two 2026/27. Wine plate; three ratings each
    with its league rank; Impect rows IMPECT, Offensive, Defensive with Better than and Rank."""
    s.goto("/player/47357/5/319", check=True, desc="card: redesign (Drinan)")
    try:
        s.page.locator("#im li").first.wait_for(timeout=8000)
    except Exception:                                   # noqa: BLE001
        return s.note("card: Impect rows", "none drawn")
    bg = s.page.evaluate("() => getComputedStyle(document.querySelector('.phead.plate')).backgroundColor")
    s.note("card: wine plate", None if bg == "rgb(94, 11, 22)" else bg)
    ranks = s.page.locator("#r-tiles .score .x").all_inner_texts()
    s.note("card: three ratings ranked in the league",
           None if len(ranks) == 3 and all(r.endswith("of 39 in this league") for r in ranks) else str(ranks))
    names = s.page.locator("#im .nm").all_inner_texts()
    s.note("card: Impect rows in order", None if names == ["IMPECT", "Offensive IMPECT", "Defensive IMPECT"] else str(names))
    t = s.page.locator("#im .t").all_inner_texts()
    s.note("card: Better than and Rank on every row",
           None if len(t) == 3 and all("Better than" in x and "Rank" in x for x in t) else str(t))
    s.note("card: Impect pool line", None if s.page.inner_text("#im-pool").startswith("vs League Two Centre Forwards")
           else s.page.inner_text("#im-pool"))
    s.note("card: no 1-5 ruler", None if not s.page.locator(".ruler").count() else "ruler shown")
    # N56 by position: Centre forward ranked (450+ there), Left winger (52 min) value only
    bp = s.page.locator("#im-pos table.im-bp tbody tr")
    cells = bp.first.locator("td.c").all_inner_texts() if bp.count() else []
    s.note("card: by position, Centre forward ranked",
           None if bp.count() >= 2 and any("Rank" in c for c in cells) else f"{bp.count()} rows {cells}")
    lw = bp.nth(1).inner_text() if bp.count() >= 2 else ""
    s.note("card: by position, Left winger under 180 min", None if "Under 180 min here" in lw else repr(lw))
    s.shot("card_redesign", w)
    # N60 (option A): the pitch is square (fills the section, grows taller when wider), menu shown or hidden
    for hidden in (False, True):
        s.page.evaluate(f"() => document.documentElement.classList.toggle('nonav', {str(hidden).lower()})")
        hw = s.page.evaluate("() => { const b = document.querySelector('#pz').getBoundingClientRect(); return [b.height, b.width]; }")
        ok = abs(hw[0] / hw[1] - 1) < 0.03 or (abs(hw[0] - 560) < 2 and hw[1] > 560)   # square, capped at 560
        s.note(f"card: pitch shape{' (menu hidden)' if hidden else ''}", None if ok else f"{hw[0]:.0f}x{hw[1]:.0f}")
    # the whole row (pitch + Receptions), menu hidden then shown
    row = s.page.locator("#c-zones").locator("xpath=..")
    for tag in ("menu_hidden", "menu_shown"):
        if tag == "menu_shown":
            s.page.evaluate("() => document.documentElement.classList.remove('nonav')")
        row.scroll_into_view_if_needed()
        path = s.out / f"card_pitch_row_{tag}_{w}.png"
        row.screenshot(path=str(path))
        s.shots.append(str(path))
    s.page.locator("#c-output").scroll_into_view_if_needed()
    path = s.out / f"card_redesign_output_{w}.png"
    s.page.locator("#c-output").screenshot(path=str(path))
    s.shots.append(str(path))


def card_strengths_no_overlap(s, w):
    """Owner 2026-11-13: a metric is never in both Strengths and Watch-outs (seen on goalkeeper
    Nathan Baxter, "Goals saved above average (52)" in both); the Physical page's Performance view
    uses the same rule."""
    s.goto("/player/9300/4/319", check=True, desc="card: Baxter strengths / watch-outs")
    sw = s.page.locator("#r-sw")
    try:
        sw.locator(".sw-col").first.wait_for(timeout=8000)
    except Exception:
        return s.note("card: strengths / watch-outs", skipped="no strengths on this card")
    # Two lists since N58 (owner 2026-12-07): each item is the metric then its percentile.
    lists = s.page.evaluate("""() => [...document.querySelectorAll('#r-sw .sw-col')].map(d =>
        [...d.querySelectorAll('li > span')].map(x => x.textContent.trim()))""")
    both = set(lists[0]) & set(lists[1]) if len(lists) == 2 else {"lists missing"}
    s.note("card: no metric in both Strengths and Watch-outs", None if not both else str(both))
    sw.scroll_into_view_if_needed()
    path = s.out / "card_baxter_strengths.png"
    sw.screenshot(path=str(path))
    s.shots.append(str(path))


def card_no_assess(s, w):
    """Assess retired (owner 2026-11-16): no Assess button, no Scout assessment block; the
    Scout reports section stays."""
    s.note("card: no Assess button", None if not s.page.locator("#h-assess").count() else "shown")
    s.note("card: no Scout assessment block",
           None if "Scout assessment" not in s.page.inner_text("#c-scout") else "shown")
    s.note("card: Scout reports kept", None if s.page.locator("#sr-h").inner_text().startswith("Scout reports")
           else s.page.locator("#sr-h").inner_text())


def card_back_link(s, w):
    """The Players page links with ?back=<its URL>: the card's back link returns there, and only
    to a path on this site."""
    base = "/player/39154/5/318"
    s.goto(base + "?back=%2Fplayers%3Fposition%3DWinger%26season%3D318", check=True,
           desc="card: open with ?back=")
    href = s.page.locator("#back").get_attribute("href")
    s.note("card: back link keeps the Players URL",
           None if href == "/players?position=Winger&season=318" else f"href was {href!r}")
    s.note("card: back label names the position",
           None if "Wingers" in s.page.locator("#back").inner_text() else "label has no position")
    s.goto(base + "?back=https%3A%2F%2Fevil.example%2F", check=True, desc="card: off-site ?back=")
    href = s.page.locator("#back").get_attribute("href")
    s.note("card: an off-site ?back= is ignored", None if href == "/players" else f"href was {href!r}")
    s.goto(base + "?back=%2Fclub-vs-league%3Fcontract%3DOut%26strong%3D1%23cv-rec", check=True,
           desc="card: open from Club vs League One")
    s.note("card: back to Club vs League One keeps its filters",
           None if s.page.locator("#back").get_attribute("href") == "/club-vs-league?contract=Out&strong=1#cv-rec"
           and s.page.locator("#back").inner_text().strip() == "← Back to Club vs League One"
           else f"{s.page.locator('#back').get_attribute('href')!r} {s.page.locator('#back').inner_text()!r}")


def card_similar(s, w):
    """Find similar players (owner-approved 2026-11-16): "Find similar" scrolls to the section,
    which loads on its own; Same league / All leagues and Max age change the list without a
    reload; rows open the player with ?back= to this card; nothing runs past the card."""
    s.goto("/player/52123/4/319", check=True, desc="card: Wellens (similar players)")
    btn = s.page.locator("#h-similar")
    try:
        btn.wait_for(state="visible", timeout=8000)
    except Exception:
        return s.note("card: Find similar button", "not shown")
    s.step("card: Find similar", lambda p: btn.click(timeout=3000))
    rows = s.page.locator("#sim table.sim tbody tr")
    try:
        rows.first.wait_for(timeout=10000)
    except Exception as e:
        return s.note("card: similar players load", f"no rows: {str(e).splitlines()[0][:120]}")
    s.page.wait_for_timeout(700)                       # the smooth scroll
    s.note("card: similar players list 10", None if rows.count() == 10 else f"{rows.count()} rows")
    in_view = s.page.evaluate("""() => { const r = document.getElementById('c-similar').getBoundingClientRect();
        return r.top < innerHeight && r.bottom > 0; }""")
    s.note("card: Find similar brings the section into view", None if in_view else "not in view")
    href = rows.first.locator("a").first.get_attribute("href") or ""
    s.note("card: similar rows link with back= to this card",
           None if re.match(r"^/player/\d+/\d+/\d+\?back=%2Fplayer%2F52123%2F4%2F319", href) else href)
    s.note("card: same league has no League column and no all-leagues line",
           None if not s.page.locator("#sim th.col-league").count()
           and "own league" not in s.page.inner_text("#sim-notes") else "shown")
    for name in ("league", "all"):
        if name == "all":
            s.step("card: similar, All leagues",
                   lambda p: p.locator('#sim-scope button[data-scope="all"]').click(timeout=3000))
            try:
                s.page.locator("#sim th.col-league").wait_for(timeout=8000)
            except Exception:
                s.note("card: All leagues adds the League column", "no League column")
            s.note("card: All leagues says measures are within each own league",
                   None if "Measures are compared within each player's own league." in s.page.inner_text("#sim-notes")
                   else "line missing")
            s.note("card: scope is in the URL", None if "sim_scope=all" in s.page.url else s.page.url)
        size = s.page.viewport_size
        for width in (1280, 1440):                    # owner: nothing overflowing at 1280 / 1440
            s.page.set_viewport_size({"width": width, "height": size["height"]})
            s.page.wait_for_timeout(300)
            fit = s.page.evaluate("""() => { const c = document.getElementById('c-similar'), t = c.querySelector('table.sim'),
                wrap = c.querySelector('#sim'); return {card: c.scrollWidth - c.clientWidth,
                table: t ? t.getBoundingClientRect().width - wrap.clientWidth : 0}; }""")
            s.note(f"card: similar ({name}) fits its card @{width}",
                   None if fit["card"] <= 1 and fit["table"] <= 1 else str(fit))
            sec = s.page.locator("#c-similar")
            sec.scroll_into_view_if_needed()
            path = s.out / f"card_similar_{name}_{width}.png"
            sec.screenshot(path=str(path))
            s.shots.append(str(path))
        s.page.set_viewport_size(size)
    s.step("card: similar, Max age 23", lambda p: p.select_option("#sim-age", "23"))
    s.page.wait_for_timeout(500)
    ages = s.page.evaluate("""() => [...document.querySelectorAll('#sim table.sim tbody tr')].map(tr =>
        parseFloat(tr.children[3].textContent))""")
    s.note("card: Max age 23 lists only players 23 or under",
           None if ages and all(a <= 23.999 for a in ages) else str(ages))
    s.step("card: similar, browser back undoes Max age", lambda p: p.go_back())
    s.page.wait_for_timeout(500)
    s.note("card: browser back restores Any age",
           None if s.page.locator("#sim-age").input_value() == "" and "sim_age" not in s.page.url
           else f"{s.page.locator('#sim-age').input_value()!r} {s.page.url}")
    s.step("card: similar, back to Same league",
           lambda p: p.locator('#sim-scope button[data-scope="league"]').click(timeout=3000))


def card_money_switch(s, w):
    """Affordability on shows market / fair value tiles without a reload; off hides them; the
    choice is in the URL."""
    sw = s.page.locator("#money-sw")
    if not sw.count():
        return s.note("card: affordability switch", skipped="no switch")
    s.step("card: affordability on", lambda p: sw.click(timeout=3000))
    s.note("card: money tiles appear", None if "Market value" in s.page.inner_text("#c-rating")
           or "quality view" in s.page.inner_text("#c-rating") else "no money tiles or note")
    s.note("card: money is in the URL", None if "money=1" in s.page.url else s.page.url)
    s.step("card: affordability off", lambda p: sw.click(timeout=3000))
    s.note("card: money tiles gone", None if "Market value" not in s.page.inner_text("#c-rating")
           else "tiles still shown")


def card_rank_as(s, w):
    sel = s.page.locator("#h-rank")
    if not sel.count() or not sel.is_visible():
        return s.note("card: Rank as", skipped="no Rank as select for this player")
    _pick_other(s, sel, "card: Rank as another lens")
    s.note("card: rank_as is in the URL", None if "rank_as=" in s.page.url else s.page.url)
    s.note("card: lens named in the rating tile",
           None if "Composite (" in s.page.inner_text("#r-tiles") else "tile does not name the lens")


def card_zones(s, w):
    """Packing zones: every metric and every unit redraws the pitch without a request."""
    m = s.page.locator("#pz-m")
    if not m.count() or not m.is_visible():
        return s.note("card: packing zones", skipped="no zone data for this player")
    opts = m.evaluate("e => [...e.options].map(o => o.value)")
    for v in opts[1:4]:
        s.step(f"card: zone metric {v}", lambda p, v=v: m.select_option(value=v, timeout=3000))
    for mode in s.page.locator("#pz-mode button").all():
        label = mode.inner_text()
        s.step(f"card: zone values {label!r}", lambda p, b=mode: b.click(timeout=3000))
    s.note("card: pitch has 11 zones", None if s.page.locator("#pz .zone:not(.gk)").count() == 11
           else "wrong number of zones")


def card_squad_season(s, w):
    """Against our <position>s: both seasons draw, the switch keeps the page, the URL records it."""
    seg = s.page.locator("#sq-seg button")
    if seg.count() < 2:
        return s.note("card: squad season switch", skipped="fewer than two seasons")
    s.step("card: squad season 2", lambda p: seg.nth(1).click(timeout=3000))
    s.note("card: squad season in the URL", None if "sq_season=" in s.page.url else s.page.url)
    s.note("card: squad section drawn", None if "Where he would sit by rating" in s.page.inner_text("#c-squad")
           or "so ratings are not compared" in s.page.inner_text("#c-squad")       # owner 2B 2026-11-20
           or "to compare with" in s.page.inner_text("#c-squad")
           or "enough minutes" in s.page.inner_text("#c-squad") else "section empty")
    s.step("card: squad season 1", lambda p: s.page.locator("#sq-seg button").nth(0).click(timeout=3000))
    # owner 2026-11-20: every metric as RAW values, green best / red worst, for every target
    d = s.page.locator("#c-squad details.sq-matrix")
    if not d.count():
        return s.note("card: raw-value matrix", skipped="no matrix for this player")
    s.page.evaluate("() => { const d = document.querySelector('#c-squad details.sq-matrix'); if (d) d.open = true; }")
    s.page.wait_for_timeout(150)
    txt = d.inner_text()
    vals = s.page.locator("#c-squad .sq-matrix tbody td.n").all_inner_texts()
    s.note("card: matrix says raw values, has green and red, no percentile colours",
           None if "Raw values, each in his own league" in txt
           and s.page.locator("#c-squad .sq-matrix td.best").count()
           and s.page.locator("#c-squad .sq-matrix td.worst").count()
           and not s.page.locator("#c-squad .sq-matrix td b[style]").count()
           else f"note/colours missing: {txt[:80]!r}")
    s.note("card: matrix cells are values or a dash", None if vals and all(v.strip() for v in vals) else "empty cells")
    ph = s.page.locator('#c-squad .sq-phase button[data-phase="In possession"]')
    if ph.count():
        s.step("card: matrix phase = In possession", lambda p: ph.click(timeout=3000))
        vis = s.page.evaluate("""() => [...document.querySelectorAll('#sq-mx tr[data-ph]')]
            .filter(t => !t.hidden).map(t => t.dataset.ph)""")
        s.note("card: phase switch shows only In possession rows",
               None if vis and set(vis) == {"In possession"} else str(sorted(set(vis))))
        try:
            d.screenshot(path=str(s.out / f"card_squad_matrix_inposs_{w}.png"))
        except Exception:                                   # noqa: BLE001 -- screenshot only
            pass
        s.step("card: matrix phase = All phases",
               lambda p: s.page.locator('#c-squad .sq-phase button[data-phase="All phases"]').click(timeout=3000))
    try:
        d.screenshot(path=str(s.out / f"card_squad_matrix_{w}.png"))
    except Exception as e:                                  # noqa: BLE001 -- screenshot only
        s.note("card: matrix screenshot", f"failed: {e}")


def card_watchlist(s, w):
    """Add then remove (writes the LOCAL database: only with --allow-writes)."""
    if not s.allow_writes:
        return s.note("card: watchlist add / remove", skipped="write control (use --allow-writes)")
    b = s.page.locator("#h-watch")
    s.step("card: add to watchlist", lambda p: b.click(timeout=3000))
    s.note("card: watchlist shows on", None if "On watchlist" in b.inner_text() else b.inner_text())
    s.step("card: remove from watchlist", lambda p: b.click(timeout=3000))
    s.note("card: watchlist shows off", None if "Add to watchlist" in b.inner_text() else b.inner_text())


_PHYS_COLS = ["metric", "all-phases", "in-possession", "out-of-possession", "percentile", "vs-ours"]
_VS_TEXT = re.compile(r"[+\u2212]?[\d,]+(\.\d+)?%?|\u2014")   # raw gap, number only


def card_extra_tables(s, w):
    """'vs ours' in All tracked metrics (#at) and Other physical metrics (#po); the two physical
    tables share one column grid; the Out of possession figure keeps clear of the percentile bar;
    nothing overflows. Element screenshots at 1280 and 1440."""
    for width in (1280, 1440):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.page.wait_for_timeout(250)
        s.page.evaluate("() => ['po-d', 'at-d'].forEach(i => { const d = document.getElementById(i); if (d) d.open = true; })")
        s.page.wait_for_timeout(150)
        for sel, name in (("#at", "All tracked metrics"), ("#po", "Other physical metrics")):
            th = s.page.locator(f"{sel} th.col-vs-ours")
            cells = s.page.evaluate(f"""() => {{
                const t = document.querySelector('{sel} table'); if (!t) return null;
                const i = [...t.tHead.rows[0].cells].findIndex(c => c.classList.contains('col-vs-ours'));
                if (i < 0) return null;
                const pi = [...t.tHead.rows[0].cells].findIndex(c => c.classList.contains('col-percentile'));
                return {{after: i === pi + 1, v: [...t.tBodies[0].rows].map(r => r.cells[i].textContent.trim())}};
            }}""")
            ok = (th.count() and "median" in (th.get_attribute("data-tip") or "") and cells
                  and cells["after"] and cells["v"] and all(_VS_TEXT.fullmatch(x) for x in cells["v"])
                  and any(x != "—" for x in cells["v"]))
            s.note(f"card: {name} has 'vs ours' after Percentile, raw gaps @{width}",
                   None if ok else f"column {th.count()} cells {cells and cells['v'][:6]}")
        geo = s.page.evaluate("""cols => {
            const left = sel => { const t = document.querySelector(sel + ' table'); if (!t) return null;
              const h = t.tHead.rows[0].cells, o = {};
              cols.forEach(c => { const x = [...h].find(e => e.classList.contains('col-' + c)); o[c] = x ? x.getBoundingClientRect().left : null; });
              return o; };
            const gaps = sel => [...document.querySelectorAll(sel + ' tbody tr')].map(r => {
              const h = [...r.closest('table').tHead.rows[0].cells];
              const oi = h.findIndex(e => e.classList.contains('col-out-of-possession'));
              const pi = h.findIndex(e => e.classList.contains('col-percentile'));
              if (oi < 0 || pi < 0 || !r.cells[oi]) return null;
              const rg = document.createRange(); rg.selectNodeContents(r.cells[oi]);
              const txt = rg.getBoundingClientRect();
              const pb = r.cells[pi].querySelector('.pb .t');
              const tgt = pb && pb.getBoundingClientRect().width > 0 ? pb : r.cells[pi].querySelector('.pctn, .pb b, .note') || r.cells[pi];
              return Math.round(tgt.getBoundingClientRect().left - txt.right);
            }).filter(v => v != null);
            const over = sel => { const e = document.querySelector(sel); if (!e) return null;
              const card = e.closest('.card').getBoundingClientRect(), t = e.querySelector('table');
              return {scroll: e.scrollWidth - e.clientWidth, past: t ? Math.round(t.getBoundingClientRect().right - card.right) : 0,
                      clipped: [...e.querySelectorAll('td, th')].filter(c => c.scrollWidth > c.clientWidth + 1).map(c => `${c.textContent.trim()} ${c.scrollWidth}>${c.clientWidth}`)}; };
            // owner 2026-11-10: no bars in the physical tables (coloured numbers); in the half-width card the
            // two longest names need 3 lines (7 columns leave ~120px for Metric at 1440)
            const lines = sel => [...document.querySelectorAll(sel + ' tbody td:first-child')].map(td => {
              const rg = document.createRange(); rg.selectNodeContents(td);
              const tops = new Set([...rg.getClientRects()].map(r => Math.round(r.top)));
              return [td.textContent.trim(), tops.size]; }).filter(x => x[1] > 3);
            const pcts = sel => [...document.querySelectorAll(sel + ' tbody td.c-percentile, ' + sel + ' tbody td')].length
              ? {bars: document.querySelectorAll(sel + ' .pb').length, nums: document.querySelectorAll(sel + ' .pctn').length} : null;
            return {ph: left('#ph'), po: left('#po'), gph: gaps('#ph'), gpo: gaps('#po'),
                    lines: [...lines('#ph'), ...lines('#po')], pct: {ph: pcts('#ph'), po: pcts('#po')},
                    o: {ph: over('#ph'), po: over('#po'), at: over('#at')}};
        }""", _PHYS_COLS)
        bad = [c for c in _PHYS_COLS if geo["ph"] is None or geo["po"] is None or geo["ph"][c] is None
               or geo["po"][c] is None or abs(geo["ph"][c] - geo["po"][c]) > 1]
        s.note(f"card: physical tables' columns line up @{width}",
               None if not bad else f"misaligned {bad}: rated {geo['ph']} other {geo['po']}")
        g = (geo["gph"] or []) + (geo["gpo"] or [])
        s.note(f"card: Out of possession keeps >= 16px from the percentile @{width}",
               None if g and min(g) >= 16 else f"gaps {sorted(g)[:5]}")
        s.note(f"card: physical percentiles are coloured numbers, no bars @{width}",
               None if all(v and v["bars"] == 0 and v["nums"] > 0 for v in geo["pct"].values()) else f"{geo['pct']}")
        s.note(f"card: physical metric names take at most 3 lines @{width}",
               None if not geo["lines"] else f"{geo['lines'][:4]}")
        bad = {k: v for k, v in geo["o"].items() if v is None or v["scroll"] > 1 or v["past"] > 1 or v["clipped"]}
        s.note(f"card: physical and all-tracked tables fit their card @{width}",
               None if not bad else f"overflow {bad}")
        s.out.mkdir(parents=True, exist_ok=True)
        for el, name in (("#c-phys", "physical"), ("#c-perf", "all_tracked")):
            if name == "all_tracked" and width != 1440:
                continue
            p = s.out / f"card_{name}_open_{width}.png"
            try:                         # the fixed bar at the foot would cover part of the card
                s.page.evaluate("() => { const b = document.getElementById('infobar'); if (b) b.style.visibility = 'hidden'; }")
                s.page.locator(el).screenshot(path=str(p))
                s.page.evaluate("() => { const b = document.getElementById('infobar'); if (b) b.style.visibility = ''; }")
                s.shots.append(str(p))
            except Exception as e:
                s.note(f"screenshot {p.name}", f"screenshot failed: {e}")
    s.page.set_viewport_size({"width": w, "height": 900})


def radar_behaviour(s, where: str, fig_sel: str):
    """TASKS 2.36 U10, any radar: legend click hides/shows its line; hovering a point shows
    'Metric · value · P72'; zoom in / drag / double-click reset; the chart fills its column."""
    fig = s.page.locator(fig_sel).first
    if not fig.count():
        return s.note(f"{where}: radar", skipped="no radar here")
    fig.scroll_into_view_if_needed(timeout=3000)
    s.page.wait_for_timeout(150)
    key = fig.locator(".rdr-key").first
    line = fig.locator('.rdr-s[data-s="0"]')
    s.step(f"{where}: legend hides the first line", lambda p: key.click(timeout=3000))
    s.note(f"{where}: line hidden after legend click",
           None if line.evaluate("g => getComputedStyle(g).display") == "none"
           and key.get_attribute("aria-pressed") == "false" else "line still drawn")
    s.step(f"{where}: legend shows it again", lambda p: key.click(timeout=3000))
    s.note(f"{where}: line back", None if line.evaluate("g => getComputedStyle(g).display") != "none"
           else "line still hidden")
    sw = fig.locator(".rdr-key svg line").evaluate_all("ls => ls.map(l => l.getAttribute('stroke-dasharray') || '')")
    s.note(f"{where}: legend swatches show solid and dashed styles",
           None if "" in sw and any(sw) else f"swatch dashes {sw}")
    hit = fig.locator(".rdr-hit").first
    hit.hover(timeout=3000, force=True)
    s.page.wait_for_timeout(80)
    tip = s.page.locator(".tip")
    txt = tip.inner_text() if tip.count() and tip.is_visible() else ""
    s.note(f"{where}: hover shows the value", None if re.search(r"· P\d+", txt) else f"tooltip {txt!r}")
    svg = fig.locator(".rdr-svg")
    s.step(f"{where}: zoom in", lambda p: fig.locator('[data-z="in"]').click(timeout=3000, force=True))
    s.page.wait_for_timeout(250)
    zoomed = lambda: svg.evaluate("e => e.getAttribute('viewBox') !== e.dataset.vb")
    s.note(f"{where}: zoomed", None if zoomed() else "viewBox unchanged")
    box = svg.bounding_box()
    if box:
        s.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        s.page.mouse.down(); s.page.mouse.move(box["x"] + box["width"] / 2 + 60, box["y"] + box["height"] / 2 + 30, steps=4)
        s.page.mouse.up()
    s.step(f"{where}: double-click resets", lambda p: fig.locator(".rdr-stage").dblclick(timeout=3000))
    s.page.wait_for_timeout(250)
    s.note(f"{where}: zoom reset", None if not zoomed() else "still zoomed")
    fw, cw = fig.evaluate("f => [f.getBoundingClientRect().width, f.querySelector('.rdr-svg').getBoundingClientRect().width]")
    s.note(f"{where}: radar fills its column", None if cw >= fw * 0.85 else f"chart {cw:.0f}px of {fw:.0f}px")


def card_radars(s, w):
    radar_behaviour(s, "card performance radar", "#pp .rdr")
    radar_behaviour(s, "card physical radar", "#prad .rdr")
    _radar_scroll(s, "card")


def card_rated_tables(s, w):
    """U13 weight groups and U15 'vs ours' in the rated tables; U1 zone hover percentile."""
    heads = s.page.locator("#pr tr.sec.wt").all_inner_texts()
    s.note("card: performance rows grouped by weight",
           None if heads and all(h.strip().upper().endswith("WEIGHT") for h in heads) else f"headings {heads}")
    th = s.page.locator('#pr th.col-vs-ours')
    s.note("card: 'vs ours' column with its median in the tooltip",
           None if th.count() and "median" in (th.get_attribute("data-tip") or "") else "no vs ours column")
    s.note("card: no browser title tooltips on headings",
           None if s.page.locator("main th[title]").count() == 0 else "a heading still uses title")
    cells = s.page.locator("#pr .vs").all_inner_texts()
    s.note("card: 'vs ours' cells are raw gaps in the metric's unit",
           None if cells and all(_VS_TEXT.fullmatch(c.strip()) for c in cells) else f"cells {cells[:5]}")
    z = s.page.locator("#pz .zone[data-tip]").first
    if z.count():
        z.scroll_into_view_if_needed(timeout=3000)
        s.page.wait_for_timeout(150)
        z.hover(timeout=3000)
        s.page.wait_for_timeout(80)
        tip = s.page.locator(".tip")
        txt = tip.inner_text() if tip.count() and tip.is_visible() else ""
        s.note("card: packing zone hover shows the percentile",
               None if "percentile" in txt else f"tooltip {txt!r}")


COMPARE_CROSS = "/compare?season=318&position=Winger&a=39154-5&b=24835-4"


def compare_radars(s, w):
    s.goto("/compare?season=318&position=Winger&a=39154-5&b=150216-5&c=47739-5", check=True,
           desc="compare: three players for the radar")
    radar_behaviour(s, "compare performance radar", "#prad .rdr")
    _radar_scroll(s, "compare, three players")
    s.goto(COMPARE_CROSS, check=True, desc="compare: players from different leagues")
    _radar_scroll(s, "compare, different leagues")
    s.shot("radar_notes", w)


def report_radar(s, w):
    s.goto(REPORT_BASE, check=True, desc="report: radar")
    radar_behaviour(s, "report physical radar", "#p-radar .rdr")
    _radar_scroll(s, "report")


def home_first_view(s, w):
    """Owner 2026-12-04 (N35 / N47 / N48): Home = the weekly briefing. Previous week first
    (figures, highlighted, games covered, players by position, standouts with Position and
    League filters); 2 weeks; the upcoming week's assigned games."""
    s.page.wait_for_selector("#hm-view .hm-mast", timeout=20000)
    s.note("home: previous week first", None if s.page.locator("#hm-view h1").inner_text() == "Previous week" else s.page.locator("#hm-view h1").inner_text())
    heads = s.page.locator("#hm-view .hm-sh h2").all_inner_texts()
    want = ["Highlighted players", "Games covered", "Players reported", "Standouts not on our radar"]
    s.note("home: the four sections", None if heads == want else str(heads))
    s.note("home: Position and League filters", None if s.page.locator("#hm-pos").count() and s.page.locator("#hm-lg").count() else "missing")
    s.shot("first_view", w)
    s.shot("briefing_full", w, full=True)
    # N54: one column per day. 7f (owner 2026-12-07, mockup_home_day_v1): a clicked day shows the
    # day view -- the day on the board, its games one by one, Top games elsewhere; again = the week
    cols = s.page.locator("#hm-view .hm-dcol")
    s.note("home: one column per day", None if cols.count() == 7 else f"{cols.count()} columns")
    day = s.page.locator("#hm-view .hm-dcol:not([disabled])").first
    if day.count():
        s.step("home: click a day", lambda p: (day.click(timeout=3000), p.wait_for_timeout(200)))
        heads = s.page.locator("#hm-view .hm-sh h2").all_inner_texts()
        title = s.page.locator("#hm-view h1").inner_text()
        ok = (len(heads) == 2 and heads[0] == f"{title}, game by game" and heads[1] == f"Top games elsewhere on {title}"
              and s.page.locator("#hm-view .hm-gb").count() > 0
              and s.page.locator('#hm-view .hm-dcol[aria-pressed="true"]').count() == 1)
        s.note("home: day view (board, game by game, elsewhere)", None if ok else f"{title}: {heads}")
        s.shot("day_view", w, full=True)
        # owner 2026-12-07: the columns line up from game to game
        xs = s.page.evaluate("() => [...document.querySelectorAll('#hm-view .hm-gb .hm-tab thead th:nth-child(3)')].map(t => Math.round(t.getBoundingClientRect().left))")
        s.note("home: day view columns line up", None if len(set(xs)) <= 1 else f"Verdict at {xs}")
        s.step("home: Show the whole week", lambda p: (p.locator("#hm-view .hm-dayback [data-clear]").click(timeout=3000), p.wait_for_timeout(200)))
        s.note("home: the week again", None if s.page.locator("#hm-view h1").inner_text() == "Previous week" else "still one day")
    # N57: hide the menu, remembered on the next page; Menu brings it back
    clash = s.page.evaluate("""() => { const a = document.querySelector('#nav-hide').getBoundingClientRect();
        const b = document.querySelector('.brand b').getBoundingClientRect();
        return !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top); }""")
    s.note("menu: Hide button clear of the brand name", "overlaps" if clash else None)
    s.step("menu: Hide", lambda p: (p.locator("#nav-hide").click(timeout=3000), p.wait_for_timeout(200)))
    s.note("menu: hidden, Menu button shown", None if s.page.locator("nav").is_hidden() and s.page.locator("#nav-menu").is_visible() else "still shown")
    s.shot("menu_hidden", w)
    s.goto("/players", check=False)
    s.note("menu: still hidden on the next page", None if s.page.locator("nav").is_hidden() else "shown again")
    s.step("menu: Menu", lambda p: (p.locator("#nav-menu").click(timeout=3000), p.wait_for_timeout(200)))
    s.note("menu: back", None if s.page.locator("nav").is_visible() and s.page.locator("#nav-menu").is_hidden() else "not back")
    s.goto("/", check=False)
    s.page.wait_for_selector("#hm-view .hm-mast", timeout=20000)
    # Print or save as PDF: the briefing alone (no nav, no controls)
    s.page.emulate_media(media="print")
    hidden = s.page.evaluate("() => ['nav', '.hm-bar'].every(q => getComputedStyle(document.querySelector(q)).display === 'none')")
    s.note("home: print shows the briefing alone", None if hidden else "nav or controls printed")
    # owner 2026-12-07: the PDF stops at Players reported (no Standouts)
    last = s.page.evaluate("() => [...document.querySelectorAll('#hm-view .hm-card')].filter(c => getComputedStyle(c).display !== 'none').map(c => c.querySelector('h2')?.textContent).pop()")
    s.note("home: PDF ends at Players reported", None if last == "Players reported" else f"ends at {last}")
    s.shot("briefing_print", w, full=True)
    s.page.emulate_media(media="screen")
    s.step("home: 2 weeks", lambda p: p.locator('#hm-rg [data-r="2"]').click(timeout=3000))
    s.page.wait_for_function("() => document.querySelector('#hm-view h1')?.textContent === 'Previous 2 weeks'", timeout=20000)
    s.note("home: 2 weeks heading", None)
    head = s.page.locator(".hm-mast .hm-head")
    path = s.out / f"home_two_weeks_head_{w}.png"
    head.screenshot(path=str(path))
    s.shots.append(str(path))
    # owner 2026-12-07: the heading must not be squeezed by the figures beside it
    wrapped = s.page.evaluate("() => { const h = document.querySelector('.hm-mast h1'); return h.getBoundingClientRect().height > parseFloat(getComputedStyle(h).lineHeight) * 1.5; }")
    s.note("home: 2 weeks heading on one line", "wraps" if wrapped else None)
    s.step("home: Upcoming week", lambda p: p.locator('#hm-wk [data-w="next"]').click(timeout=3000))
    s.page.wait_for_function("() => document.querySelector('#hm-view h1')?.textContent === 'Upcoming 2 weeks'", timeout=20000)
    figs = s.page.locator("#hm-view .hm-fig span").all_inner_texts()
    s.note("home: upcoming figures", None if figs == ["Assigned games", "Live", "Video"] else str(figs))
    # an assigned game shows, with Live (a test scout on a free game; removed at the end)
    H = {"X-LOFC-Request": "1"}
    free = s.page.evaluate("async () => (await (await fetch('/api/fixtures?win=7')).json()).games.filter(g => !g.scout && !g.manual).map(g => g.key)[0] || ''")
    if free:
        s.page.request.post(s.base + "/api/fixtures/assign", data={"key": free, "name": "Harness Scout"}, headers=H)
        try:
            s.goto("/?view=next", check=False)
            s.page.wait_for_selector("#hm-view .hm-fx li", timeout=20000)
            row = s.page.locator("#hm-view .hm-fx li").first.inner_text()
            s.note("home: an assigned game is listed, Live", None if "Harness Scout" in row and "Live" in row else row)
            s.shot("briefing_upcoming_assigned", w, full=True)
        finally:
            s.page.request.post(s.base + "/api/fixtures/assign", data={"key": free, "name": ""}, headers=H)
    s.note("home: in the nav", None if s.page.locator('nav a.home-link.on').count() else "no Home link")
    # Open report opens that report on Scout reports
    s.goto("/", check=False)
    s.page.wait_for_selector("#hm-view .hm-mast", timeout=20000)
    op = s.page.locator('#hm-view a[href^="/scout-reports?open="]').first
    if op.count():
        s.step("home: Open report", lambda p: op.click(timeout=3000), expect_nav=True)
        s.page.wait_for_selector("#sr-detail *", timeout=20000)
        s.note("home: the report opens", None if s.page.locator("#sr-detail").inner_text().strip() else "empty")


# -- Report ---------------------------------------------------------------------------------
# Real local database. A winger, a thin peer pool (Harry Gathercole, 8 Premier League 2 wingers in
# 2026/27: no composite, "Not rated: only 8 ..."; the old Scottish attacking-mid case is now
# rated against all midfielders, 2026-11-16), a goalkeeper (no playing style), a Leyton
# Orient player (Orient median line), a 2026/27 centre forward.
REPORT_BASE = "/report?player=39154&competition=5&season=318"
REPORT_CASES = [
    ("winger", REPORT_BASE),
    ("thin pool", "/report?player=2000159726&competition=903&season=319"),
    ("goalkeeper", "/report?player=44875&competition=3&season=318"),
    ("Leyton Orient player", "/report?player=24835&competition=4&season=318"),
    ("2026/27 centre forward", "/report?player=47357&competition=5&season=319"),
]


def _report_ready(s):
    try:
        s.page.locator("#rp-body:not([hidden])").wait_for(timeout=6000)
        return True
    except Exception:
        return False


def report_empty_state(s, w):
    """No player chosen: one line saying what to do, nothing else drawn."""
    s.goto("/report", check=True, desc="report: no player chosen")
    s.note("report: empty state asks for a search",
           None if "Search for a player" in s.page.inner_text("#rp-status") else s.page.inner_text("#rp-status"))
    s.note("report: no report drawn", None if s.page.locator("#rp-body").is_hidden() else "body shown")


def report_cases(s, w):
    """Every case loads clean (no console error, no None/nan, nothing past its card) with its
    sections, and the thin pool shows no composite."""
    for label, path in REPORT_CASES:
        s.goto(path, check=True, desc=f"report: {label}")
        if not _report_ready(s):
            s.note(f"report: {label} draws", "report body never shown: " + s.page.inner_text("#rp-status"))
            continue
        s.shot("case_" + re.sub(r"\W+", "_", label), w, full=True)
        body = s.page.inner_text("main").lower()      # section headings are small capitals
        s.note(f"report: {label} has its sections",
               None if all(t in body for t in ("composite", "summary", "technical", "physical", "availability"))
               else "a section heading is missing")
        bars = s.page.locator("#t-bars .rp-bar")
        if bars.count():
            h = bars.first.bounding_box()["height"]
            s.note(f"report: {label} bars have vertical room", None if h >= 30 else f"bar row {h:.0f}px")
        if label == "thin pool":
            v = s.page.inner_text("#c-verdict")
            s.note("report: thin pool shows the not-rated note and no composite",
                   None if "Not rated: only" in v and not s.page.locator("#c-verdict .rp-composite").count()
                   else v[:120])
            s.note("report: thin pool headings name the pool size",
                   None if re.search(r"Percentile vs \d+ ", s.page.inner_text("#t-sub")) else s.page.inner_text("#t-sub"))
        if label == "goalkeeper":
            s.note("report: goalkeeper has no playing style", None if s.page.locator("#c-style").is_hidden() else "style shown")


def report_search_pick(s, w):
    """Search reaches any position and league; picking a result draws his report in place and
    puts him in the URL."""
    s.goto("/report", check=False)
    box = s.control("Find a player", "text")
    if box is None:
        return s.note("report: search", skipped="no search box")
    s.step("report: search", lambda p: box.fill("Markanday", timeout=3000))
    res = s.page.locator("#rp-results [data-action=pick]")
    try:
        res.first.wait_for(timeout=4000)
    except Exception:
        return s.note("report: search", "no result for 'Markanday'")
    s.step("report: pick a result", lambda p: res.first.click(timeout=3000))
    s.note("report: report drawn", None if _report_ready(s) else "report not drawn")
    s.note("report: player in the URL", None if "player=39154" in s.page.url else s.page.url)
    s.step("report: search nothing", lambda p: box.fill("zzzz-no-such-player", timeout=3000))
    try:
        s.page.locator("#rp-results .none").wait_for(timeout=3000)
        s.note("report: no-match message", None)
    except Exception:
        s.note("report: no-match message", "no message")
    clear = s.page.locator("#rp-clear")
    s.step("report: clear search", lambda p: clear.click(timeout=3000))
    s.note("report: clear empties the box", None if box.input_value() == "" else box.input_value())


REPORT_SCOUTED = "/report?player=52132&competition=3&season=318"     # 3 scouts, 4 reports


def report_scout_verdicts(s, w):
    """Owner 2026-11-13: under Playing style, one line per scout (his latest report: name,
    verdict pill, date); in the authored download, never in the data-only one; absent for a
    player nobody has reported on."""
    s.goto(REPORT_SCOUTED, check=True, desc="report: player with scout reports")
    if not _report_ready(s):
        return s.note("report: scouted player draws", "report body never shown")
    card = s.page.locator("#c-scouts")
    lines = s.page.locator("#c-scouts .rp-scout")
    s.note("report: Scout verdicts block shown", None if card.is_visible() else "block hidden")
    texts = lines.all_inner_texts()
    scouts = [t.split("\n")[0].strip() for t in texts]
    s.note("report: one line per scout", None if texts and len(scouts) == len(set(scouts)) else texts)
    s.note("report: each line has a verdict pill and a date",
           None if texts and lines.count() == s.page.locator("#c-scouts .rp-scout .pill").count()
           and all(re.search(r"\d{1,2} [A-Z][a-z]{2} \d{4}", t) for t in texts) else texts)
    if card.is_visible() and s.page.locator("#c-style").is_visible():
        a, b = s.page.locator("#c-style").bounding_box(), card.bounding_box()
        s.note("report: block sits under Playing style",
               None if b["y"] >= a["y"] + a["height"] - 1 and abs(b["x"] - a["x"]) < 2 else f"{a} / {b}")
    card.scroll_into_view_if_needed()
    s.shot("scout_verdicts", w, full=True)
    name, text = _report_file(s, "#rp-dl", "report: Download report (scouted player)")
    s.note("report: authored file has the scout verdicts",
           None if name and 'id="c-scouts"' in text and all(x in text for x in scouts) else f"{name}: missing")
    name, text = _report_file(s, "#rp-dl-data", "report: Download data-only report (scouted player)")
    s.note("report: data-only file has no scout verdicts",
           None if name and 'id="c-scouts"' not in text and "Scout verdicts" not in text
           else f"{name}: verdicts present")
    s.goto("/report?player=47357&competition=5&season=319", check=False)    # nobody has reported on him
    _report_ready(s)
    s.note("report: no scout reports, no block", None if s.page.locator("#c-scouts").is_hidden() else "block shown")


def report_empty_search_lists(s, w):
    """Owner 2026-11-13: no Position control; the empty box lists EVERY player of the season A-Z
    (name · position · club · league), drawn as it scrolls; typing filters the same list;
    picking one opens his report; position= in a URL is dropped."""
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    s.note("report: no Position control", None if not s.page.locator("#rp-position").count()
           and s.control("Position") is None else "Position control still on the page")
    box = s.page.locator("#rp-search")
    t0 = time.perf_counter()
    s.step("report: focus the empty search box", lambda p: box.click(timeout=3000))
    res = s.page.locator("#rp-results [data-action=pick]")
    try:
        res.first.wait_for(timeout=6000)
    except Exception:
        return s.note("report: empty box lists players", "no list")
    secs = time.perf_counter() - t0
    s.note("report: the list opens fast", None if secs < 3.0 else f"{secs:.2f}s")
    names = [t.split(" · ")[0] for t in res.all_inner_texts()]
    s.note("report: empty box lists players (a page at a time)", None if 100 <= len(names) <= 300 else f"{len(names)} rows")
    import unicodedata
    plain = lambda n: "".join(c for c in unicodedata.normalize("NFKD", n) if c.isalnum()).casefold()  # noqa: E731
    s.note("report: list is A-Z", None if [plain(n) for n in names] == sorted(plain(n) for n in names) else names[:6])
    parts = res.first.inner_text().split(" · ")
    s.note("report: row reads name · position · club · league", None if len(parts) == 4 else res.first.inner_text())
    total = s.page.evaluate("async () => (await (await fetch('/api/report/players?season=318')).json()).rows.length")
    s.note("report: the season's whole list is there", None if total >= 1000 else f"{total} players")
    before = res.count()
    s.step("report: scroll the list", lambda p: (p.evaluate("() => { const o = document.querySelector('#rp-results'); o.scrollTop = o.scrollHeight; }"),
                                                 p.wait_for_timeout(300)))
    s.note("report: scrolling draws more", None if res.count() > before else f"{before} -> {res.count()}")
    s.shot("empty_search_list", w)
    s.step("report: type a winger's name", lambda p: box.fill("Markanday", timeout=3000))
    try:
        s.page.wait_for_function("() => { const b = [...document.querySelectorAll('#rp-results [data-action=pick]')];"
                                 " return b.length && b.every(x => x.textContent.includes('Markanday')); }", timeout=3000)
        s.note("report: typing filters the list", None)
    except Exception:
        s.note("report: typing filters the list", s.page.inner_text("#rp-results")[:120])
    s.step("report: type a club", lambda p: box.fill("Leyton Orient", timeout=3000))
    s.note("report: typing matches club too", None if res.count() >= 5 else f"{res.count()} rows")
    s.step("report: type a name again", lambda p: box.fill("Markanday", timeout=3000))
    pick = s.page.locator("#rp-results [data-action=pick]", has_text="Markanday").first
    s.step("report: pick him", lambda p: pick.click(timeout=3000))
    _report_ready(s)
    s.page.wait_for_timeout(500)
    s.note("report: picking opens his report", None if "Markanday" in s.page.inner_text("#h-name")
           and "player=" in s.page.url else s.page.inner_text("#h-name"))
    s.goto("/report?position=Goalkeeper", check=False)
    s.page.wait_for_timeout(500)
    s.note("report: position= in a URL is dropped", None if "position=" not in s.page.url else s.page.url)


def report_form_live(s, w):
    """Write your report: typing changes the stamp and the Summary; a Psychological score
    changes the band; nothing reloads."""
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    s.step("report: open the form", lambda p: p.locator("#rp-write").click(timeout=3000))
    ta = s.page.locator('#f-text textarea[data-key="summary"]')
    if not ta.count():
        return s.note("report: form", "no Summary box")
    s.step("report: type a summary", lambda p: (ta.fill("Quick, brave, presses well.", timeout=3000),
                                                 p.wait_for_timeout(400)))
    s.note("report: stamp names the author", None if "Report by" in s.page.inner_text("#h-stamp") else s.page.inner_text("#h-stamp"))
    s.note("report: summary shows the text", None if "Quick, brave" in s.page.inner_text("#c-summary") else "summary not updated")
    sel = s.page.locator("#f-psych select").first
    if sel.count():
        s.step("report: score a Psychological criterion", lambda p: (sel.select_option(value="4", timeout=3000),
                                                                     p.wait_for_timeout(300)))
        s.note("report: band caption", None if "Band: 4.00" in s.page.inner_text("#f-psych-band") else s.page.inner_text("#f-psych-band"))
        s.note("report: Psychological tile shows the score", None if "4.00" in s.page.inner_text("#c-verdict") else "not shown")
    radio = s.page.locator("#f-med input[type=radio][value='Meets']").first
    if radio.count():
        s.step("report: answer a medical check", lambda p: (radio.check(timeout=3000), p.wait_for_timeout(300)))
        s.note("report: medical checks line", None if "Medical checks" in s.page.inner_text("#c-verdict") else "no line")
    s.shot("form_open", w, full=True)
    s.step("report: clear the summary", lambda p: (ta.fill("", timeout=3000), p.wait_for_timeout(400)))
    _clear_drafts(s)


def _clear_drafts(s):
    """Report drafts live in this browser (owner 2026-11-13); a scenario's own draft must not
    reopen in the next one."""
    try:
        s.page.wait_for_timeout(500)          # a save still queued (300 ms) lands first
        s.page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('lofc.report.draft.'))"
                        ".forEach(k => localStorage.removeItem(k))")
    except Exception:
        pass


def _png(w=40, h=50):
    """A plain red PNG: the photo the harness chooses (any image the browser can decode)."""
    import struct
    import zlib
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\x00" + b"\xc8\x10\x2e" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


_PHOTO_PNG = _png()
_REPORT_FILE_IDS = ('id="h-name"', 'id="c-verdict"', 'id="c-summary"', 'id="c-tech"', 'id="c-phys"',
                    'id="p-avail"')


def _report_file(s, button, desc):
    """Click a download button; (filename, text) of the file, or (None, error)."""
    try:
        with s.page.expect_download(timeout=8000) as dl:
            s.step(desc, lambda p: p.locator(button).click(timeout=3000))
        d = dl.value
        return d.suggested_filename, open(d.path(), encoding="utf-8").read()
    except Exception as e:
        return None, str(e).splitlines()[0][:100]


def _report_file_problems(name, text, suffix):
    """The file is the on-screen layout, self-contained: no old-template marker, nothing
    fetched from the site, no form, no scripts."""
    if name is None:
        return f"no download: {text}"
    bad = [] if name.endswith(suffix) and "Markanday" in name else [f"name {name}"]
    bad += [f"missing {i}" for i in _REPORT_FILE_IDS if i not in text]
    bad += [f"has {m}" for m in ("Recruitment Report", "/static/", "<script", "<link", 'id="rp-form"', 'class="card',
                                 "rp-photo-file", "Add photo", "Download") if m in text]
    if not text.lower().startswith("<!doctype html"):
        bad.append("not a document")
    return "; ".join(bad) or None


def report_downloads(s, w):
    """Both downloads are the preview's own layout in one self-contained file; the photo is in
    both, the writer's Availability (%) only in the authored one (N53)."""
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    s.note("report: photo box on screen", None if s.page.locator("#rp-photo").is_visible()
           and "Add photo" in s.page.inner_text("#rp-photo") else "no photo box")
    name, text = _report_file(s, "#rp-dl-data", "report: Download data-only report (no photo)")
    s.note("report: data-only file is the preview layout", _report_file_problems(name, text, "_data_only_report.html"))
    if name:
        s.note("report: data-only file says Data only, no empty photo box",
               None if "Data only" in text and 'id="rp-photo"' not in text else "stamp or empty photo box")
    s.step("report: choose a photo", lambda p: (p.set_input_files(
        "#rp-photo-file", files=[{"name": "p.png", "mimeType": "image/png", "buffer": _PHOTO_PNG}]),
        p.wait_for_timeout(500)))
    src = s.page.locator("#rp-photo-img").get_attribute("src") or ""
    s.note("report: photo shown, downscaled in the browser",
           None if src.startswith("data:image/jpeg") and s.page.locator("#rp-photo-img").is_visible() else src[:40])
    pw = (s.page.locator("#rp-photo-img").bounding_box() or {}).get("width", 0)
    s.note("report: photo at least 150px wide", None if pw >= 150 else f"{pw:.0f}px")
    s.step("report: open the form", lambda p: p.locator("#rp-write").click(timeout=3000))
    box = s.page.locator("#f-avpct")
    s.note("report: Availability (%) box pre-filled with our figure",
           None if box.count() and (box.input_value() or "").isdigit() or "Not known" in s.page.inner_text("#p-avail")
           else "box missing or empty")
    s.note("report: no injury rows or table", None if not s.page.locator("#f-avail-add, .rp-avtab").count() else "old rows still there")
    s.note("report: scrape date line", None if "Injuries from Transfermarkt" in s.page.inner_text("#f-avasof") else "no date line")
    s.step("report: type 87 in Availability (%)", lambda p: (box.fill("87", timeout=3000), p.wait_for_timeout(300)))
    av = s.page.inner_text("#p-avail")
    s.note("report: 87% in the availability section, no matches-missed note", None if "87%" in av and "matches missed" not in av else av[:120])
    s.page.evaluate("window.scrollTo(0, 0)")
    s.shot("photo_and_availability", w, full=True)
    name, text = _report_file(s, "#rp-dl", "report: Download report")
    s.note("report: authored file is the preview layout", _report_file_problems(name, text, "_report.html"))
    if name:
        s.note("report: authored file has the photo and 87%",
               None if "data:image/jpeg" in text and "87%" in text else "photo or 87% missing")
        out = s.out / f"{s.cur_page}_downloaded_report.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        fresh = s.page.context.new_page()
        asked = []
        fresh.on("request", lambda r: asked.append(r.url) if not r.url.startswith(("data:", "about:")) else None)
        try:
            fresh.set_viewport_size({"width": w, "height": 900})
            fresh.set_content(text, wait_until="load")      # as opened from disk: no site
            p = s.out / f"{s.cur_page}_downloaded_file_{w}.png"
            fresh.screenshot(path=str(p), full_page=True)
            s.shots.append(str(p))
            s.note("report: file opens without the site", None if not asked else ", ".join(asked)[:120])
            fresh.emulate_media(media="print")
            pdf = fresh.pdf(format="A4", print_background=True, prefer_css_page_size=True)
            pages = pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages")
            box = re.search(rb"/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)", pdf)
            land = bool(box) and float(box.group(1)) > float(box.group(2))
            s.note("report: file prints on one landscape A4 page",
                   None if pages == 1 and land else f"{pages} pages, landscape={land}")
            # owner 2026-11-13: the sheet fills the printable width (A4 landscape inside 8 mm
            # margins = 1062 CSS px), not ~2/3 of it
            m = re.search(r"@media print\{.*?main\{width:(\d+)px[^}]*zoom:([\d.]+)", text, re.S)
            frac = int(m.group(1)) * float(m.group(2)) / 1062 if m else 0
            got = fresh.evaluate("() => document.querySelector('main').getBoundingClientRect().width") / 1062
            s.note("report: printed sheet fills the page width (>= 95%)",
                   None if frac >= 0.95 and got >= 0.95 else f"{frac:.0%} by its CSS, {got:.0%} measured")
        except Exception as e:
            s.note("report: open the downloaded file", str(e).splitlines()[0][:100])
        finally:
            fresh.close()
    name, text = _report_file(s, "#rp-dl-data", "report: Download data-only report (photo)")
    if name:
        s.note("report: data-only file has the photo, not the writer's 87%",
               None if "data:image/jpeg" in text and "87%" not in text else "photo missing or 87% present")
    s.step("report: remove the photo", lambda p: p.locator("#rp-photo-del").click(timeout=3000))
    s.note("report: photo removed", None if s.page.locator("#rp-photo-img").is_hidden() else "still shown")
    _clear_drafts(s)


# owner 2026-11-13: the downloaded file, opened in a browser, is the preview (same sheet width,
# centred, nothing outside the sheet); printed, one landscape page filling its width; no help
# icons or tooltips in it.
_FILE_FIT_JS = """() => {
  const S = document.querySelector('.rp-sheet'); if (!S) return null;
  const b = S.getBoundingClientRect(), col = document.querySelector('#r-right');
  const box = e => { const q = e && e.getBoundingClientRect(); return q && [Math.round(q.left), Math.round(q.right)]; };
  const vis = e => !e.closest('[hidden]') && e.getBoundingClientRect().width > 0;
  const out = [...document.body.querySelectorAll('*')].filter(e => e !== S && !e.matches('main') && vis(e))
    .filter(e => { const q = e.getBoundingClientRect(); return q.right > b.right + 1 || q.left < b.left - 1; })
    .map(e => (e.id || e.getAttribute('class') || e.tagName) + ' ' + box(e)).slice(0, 4);
  const c = col && col.getBoundingClientRect();
  const inCol = s => { const e = document.querySelector(s); if (!e || !c) return null;
    const q = e.getBoundingClientRect(); return q.left >= c.left - 1 && q.right <= c.right + 1; };
  return {width: Math.round(b.width), left: Math.round(b.left), right: Math.round(innerWidth - b.right),
    out, radar: inCol('svg.rdr-svg'), avail: inCol('#p-avail'), col: box(col), svg: box(document.querySelector('svg.rdr-svg')),
    hscroll: document.documentElement.scrollWidth > innerWidth + 1};
}"""
_FILE_HELP = ('class="hlp', "hlp-i", "has-help", "data-tip", " title=", "ⓘ", "tabindex", "rdr-hit")


def report_download_fits(s, w):
    """The two downloads (photo, availability row, scout verdicts) opened at 1280/1440/1920:
    the preview's sheet width, centred, every element inside the sheet, the radar and the
    availability inside their column; printed: one landscape A4 page, sheet >= 95% of its width."""
    s.goto(REPORT_SCOUTED, check=True, desc="report: download fit, scouted player")
    if not _report_ready(s):
        return s.note("report: download fit", "report body never shown")
    s.step("report: choose a photo", lambda p: (p.set_input_files(
        "#rp-photo-file", files=[{"name": "p.png", "mimeType": "image/png", "buffer": _PHOTO_PNG}]),
        p.wait_for_timeout(500)))
    s.step("report: open the form", lambda p: p.locator("#rp-write").click(timeout=3000))
    s.step("report: type 87 in Availability (%)", lambda p: (
        p.locator("#f-avpct").fill("87", timeout=3000), p.wait_for_timeout(300)))
    s.page.set_viewport_size({"width": 1920, "height": 900})     # the owner's window: the radar drawn large
    s.page.wait_for_timeout(500)
    files = {}
    for kind, button in (("authored", "#rp-dl"), ("data-only", "#rp-dl-data")):
        name, text = _report_file(s, button, f"report: download {kind} (fit)")
        if not name:
            s.note(f"report: download {kind} (fit)", text)
            continue
        files[kind] = text
        body = text.split("<body", 1)[-1]          # the stylesheet names these classes; the content must not use them
        left = [m for m in _FILE_HELP if m in body]
        s.note(f"report: {kind} file has no help icons or tooltips", None if not left else left)
    for width in s.widths + ([] if s.quick else [2560]):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.page.wait_for_timeout(300)
        want = round(s.page.locator("#rp-sheet").bounding_box()["width"])
        for kind, text in files.items():
            fresh = s.page.context.new_page()
            try:
                fresh.set_viewport_size({"width": width, "height": 900})
                fresh.set_content(text, wait_until="load")
                m = fresh.evaluate(_FILE_FIT_JS) or {}
                s.note(f"report: {kind} file sheet = preview width @{width}",
                       None if abs(m.get("width", 0) - want) <= 2 else f"file {m.get('width')} vs preview {want}")
                s.note(f"report: {kind} file sheet centred @{width}",
                       None if abs(m.get("left", 0) - m.get("right", 99)) <= 2 else m)
                s.note(f"report: {kind} file, nothing outside the sheet @{width}",
                       None if not m.get("out") and not m.get("hscroll") else m)
                s.note(f"report: {kind} file radar and availability inside their column @{width}",
                       None if m.get("radar") is not False and m.get("avail") else m)
                if kind == "authored" and width in (1440, 1920):
                    fresh.evaluate("document.querySelector('#c-avail').scrollIntoView({block: 'end'})")
                    p = s.out / f"{s.cur_page}_file_bottom_{width}.png"
                    fresh.screenshot(path=str(p))
                    s.shots.append(str(p))
                if width == s.widths[0]:
                    fresh.emulate_media(media="print")
                    pdf = fresh.pdf(format="A4", print_background=True, prefer_css_page_size=True)
                    pages = pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages")
                    box = re.search(rb"/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)", pdf)
                    land = bool(box) and float(box.group(1)) > float(box.group(2))
                    s.note(f"report: {kind} file prints on one landscape A4 page",
                           None if pages == 1 and land else f"{pages} pages, landscape={land}")
                    # printable width: A4 landscape inside 8 mm margins = 1062 CSS px (rect includes zoom)
                    got = fresh.evaluate("() => document.querySelector('.rp-sheet').getBoundingClientRect().width") / 1062
                    s.note(f"report: {kind} printed sheet >= 95% of the page width",
                           None if got >= 0.95 else f"{got:.0%}")
                    if kind == "authored":
                        s.out.mkdir(parents=True, exist_ok=True)
                        (s.out / f"{s.cur_page}_file_printed.pdf").write_bytes(pdf)
            except Exception as e:
                s.note(f"report: open the {kind} file @{width}", str(e).splitlines()[0][:100])
            finally:
                fresh.close()
    s.page.set_viewport_size({"width": w, "height": 900})
    s.step("report: remove the photo", lambda p: p.locator("#rp-photo-del").click(timeout=3000))
    _clear_drafts(s)


_SHEET_JS = """() => {
  const sh = [...document.querySelectorAll('#v-report .rp-sheet')];
  if (sh.length !== 1) return {sheets: sh.length};
  const S = sh[0], b = S.getBoundingClientRect(), page = getComputedStyle(document.body).backgroundColor;
  const vis = e => !e.closest('[hidden]') && e.getBoundingClientRect().width > 0;
  const inner = [...S.querySelectorAll('*')].filter(vis);
  const rows = [...S.querySelectorAll('.rp-top, .rp-bottom')].map(r => [...r.children].filter(vis)
    .map(c => { const q = c.getBoundingClientRect(); return [Math.round(q.top), Math.round(q.bottom)]; }));
  const sc = S.querySelector('.rp-score');
  const cb = S.querySelector('.rp-cblock'), br = [...S.querySelectorAll('.rp-brow')];
  const comp = cb && br.length ? [Math.round(cb.getBoundingClientRect().top - br[0].getBoundingClientRect().top),
    Math.round(cb.getBoundingClientRect().bottom - br[br.length - 1].getBoundingClientRect().bottom)] : null;
  return {sheets: 1, comp, bordered: getComputedStyle(S).borderLeftStyle !== 'none',
    grey: inner.filter(e => getComputedStyle(e).backgroundColor === page).map(e => e.id || e.className).slice(0, 4),
    cards: S.querySelectorAll('.card').length,
    rows, score: sc ? parseFloat(getComputedStyle(sc).fontSize) : null,
    over: inner.filter(e => { const q = e.getBoundingClientRect(); return q.right > b.right + 1 || q.left < b.left - 1; })
      .map(e => e.id || e.className).slice(0, 4),
    hscroll: document.documentElement.scrollWidth > innerWidth + 1};
}"""


# owner 2026-11-13: Scout verdicts' heading level with Availability's; both blocks end level;
# Playing style stays at the top
_VERDICTS_JS = """() => { const r = s => document.querySelector(s) && document.querySelector(s).getBoundingClientRect();
  const sc = document.querySelector('#c-scouts:not([hidden]) h2');
  if (!sc || !r('#c-avail h2')) return null;
  return {head: sc.getBoundingClientRect().top - r('#c-avail h2').top, end: r('#c-scouts').bottom - r('#c-avail').bottom,
          style: r('#c-style').top - r('#c-phys').top}; }"""


def _verdicts_level(s, page, where):
    m = page.evaluate(_VERDICTS_JS)
    if m is None:
        return s.note(f"report: scout verdicts line up ({where})", skipped="no scout verdicts shown")
    s.note(f"report: scout verdicts line up with Availability ({where})",
           None if abs(m["head"]) <= 2 and abs(m["end"]) <= 2 and abs(m["style"]) <= 2 else m)


def report_one_sheet(s, w):
    """Owner 2026-11-13: the report is ONE white bordered sheet (the wide layout): no cards and
    no page grey inside it; the two columns of each row share top and bottom edges; the
    composite is a large number; nothing overflows, at every width."""
    for width in s.widths:
        s.page.set_viewport_size({"width": width, "height": 900})
        for label, path in (("winger", REPORT_BASE), ("scouted", REPORT_SCOUTED)):
            s.goto(path, check=True, desc=f"report: sheet {label} @{width}")
            if not _report_ready(s):
                s.note(f"report: sheet {label} @{width}", "report body never shown")
                continue
            s.page.wait_for_timeout(300)
            m = s.page.evaluate(_SHEET_JS)
            if m.get("sheets") != 1:
                s.note(f"report: one sheet @{width}", f"{m.get('sheets')} sheets")
                continue
            s.note(f"report: one bordered sheet, no cards or grey inside ({label} @{width})",
                   None if m["bordered"] and not m["cards"] and not m["grey"] else m)
            bad = [r for r in m["rows"] if len(r) == 2 and (abs(r[0][0] - r[1][0]) > 2 or abs(r[0][1] - r[1][1]) > 2)]
            s.note(f"report: row columns align ({label} @{width})", None if not bad else bad)
            s.note(f"report: composite is a large number ({label} @{width})",
                   None if (m["score"] or 0) >= 44 else m["score"])
            s.note(f"report: composite block level with the four rows ({label} @{width})",
                   None if m["comp"] and all(abs(d) <= 2 for d in m["comp"]) else m["comp"])
            s.note(f"report: nothing overflows the sheet ({label} @{width})",
                   None if not m["over"] and not m["hscroll"] else m)
            if label == "scouted":
                _verdicts_level(s, s.page, f"@{width}")
                if width == 1440:          # the downloaded file, on screen and printed
                    name, text = _report_file(s, "#rp-dl", "report: download (scouted)")
                    if not name:
                        s.note("report: download (scouted)", text)
                    else:
                        fresh = s.page.context.new_page()
                        try:
                            fresh.set_viewport_size({"width": 1440, "height": 900})
                            fresh.set_content(text, wait_until="load")
                            _verdicts_level(s, fresh, "downloaded file")
                            fresh.emulate_media(media="print")
                            _verdicts_level(s, fresh, "downloaded file, printed")
                        finally:
                            fresh.close()
        if width == 1440:
            s.shot("one_sheet", width, full=True)
    s.page.set_viewport_size({"width": w, "height": 900})


_DRAFT_RULES_JS = """async (url) => {
  const m = await import(url);
  const mem = {}, big = {getItem: k => mem[k] ?? null, removeItem: k => { delete mem[k]; },
    setItem: (k, v) => { if (v.includes('data:image')) throw new DOMException('full', 'QuotaExceededError'); mem[k] = v; }};
  const ids = {player: 1, competition: 2, season: 3};
  const out = {key: m.draftKey(ids)};
  out.dropped = m.writeDraft(big, ids, {text: {summary: 'x'}, photo: 'data:image/jpeg;base64,AA'});
  out.kept = JSON.parse(mem[out.key] || 'null');
  out.empty = m.writeDraft(big, ids, {text: {summary: '  '}, avail: [], photo: null});
  out.gone = !(out.key in mem);
  out.nostore = m.writeDraft(null, ids, {text: {summary: 'x'}});
  out.read = m.readDraft(null, ids);
  return out;
}"""


def report_draft(s, w):
    """Owner 2026-11-13: the writer's draft (text, availability rows, photo) is kept in this
    browser per player-season and comes back after leaving the page; Clear draft empties it."""
    s.goto(REPORT_BASE, check=False)
    if not _report_ready(s):
        return s.note("report: draft", "report body never shown")
    _clear_drafts(s)
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    src = s.page.evaluate("[...document.scripts].map(x => x.src).find(x => /report\\.js/.test(x)) || ''")
    if src:
        r = s.page.evaluate(_DRAFT_RULES_JS, src.replace("report.js", "report_draft.js"))
        s.note("report: draft key", None if r["key"] == "lofc.report.draft.1-2-3" else r["key"])
        s.note("report: photo too large: saved without it, with a note",
               None if r["dropped"] == "Photo not kept — too large to save" and r["kept"]
               and r["kept"]["photo"] is None and r["kept"]["text"]["summary"] == "x" else r)
        s.note("report: an empty draft is removed", None if r["empty"] == "" and r["gone"] else r)
        s.note("report: no storage: page still works", None if r["nostore"] == "unsaved" and r["read"] is None else r)
    if s.page.locator("#rp-form").is_hidden():
        s.step("report: open the form", lambda p: p.locator("#rp-write").click(timeout=3000))
    ta = s.page.locator('#f-text textarea[data-key="summary"]')
    s.step("report: draft: type a summary", lambda p: ta.fill("Draft kept: sharp in the box.", timeout=3000))
    s.step("report: draft: Availability 64%", lambda p: p.locator("#f-avpct").fill("64", timeout=3000))
    s.step("report: draft: choose a photo", lambda p: (p.set_input_files(
        "#rp-photo-file", files=[{"name": "p.png", "mimeType": "image/png", "buffer": _PHOTO_PNG}]),
        p.wait_for_timeout(900)))
    s.goto("/players", check=False)
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    s.page.wait_for_timeout(900)
    got = {"summary": ta.input_value() if ta.count() else None,
           "row": s.page.locator("#f-avpct").input_value() if s.page.locator("#f-avpct").count() else None,
           "photo": (s.page.locator("#rp-photo-img").get_attribute("src") or "")[:15]}
    s.note("report: draft restored after leaving the page",
           None if got["summary"] == "Draft kept: sharp in the box." and got["row"] == "64"
           and got["photo"].startswith("data:image/jpeg") else got)
    s.note("report: restored draft is in the preview",
           None if "sharp in the box" in s.page.inner_text("#c-summary") and "64%" in s.page.inner_text("#p-avail")
           else "preview not redrawn")
    s.shot("draft_restored", w, full=True)
    # owner 2026-11-13: Clear draft asks first, inline: "Clear your draft? Yes · No"
    s.step("report: Clear draft (asks)", lambda p: p.locator("#rp-draft-clear").click(timeout=3000))
    s.note("report: Clear draft asks inline", None if s.page.locator("#rp-draft-confirm").is_visible()
           and "Clear your draft?" in s.page.inner_text("#rp-draft-confirm")
           and s.page.locator("#rp-draft-clear").is_hidden() else "no inline question")
    s.step("report: No keeps the draft", lambda p: p.locator("#rp-draft-no").click(timeout=3000))
    s.note("report: No keeps the draft", None if ta.input_value() == "Draft kept: sharp in the box."
           and s.page.locator("#rp-draft-clear").is_visible() and s.page.locator("#rp-draft-confirm").is_hidden()
           else ta.input_value())
    s.step("report: Clear draft (asks again)", lambda p: p.locator("#rp-draft-clear").click(timeout=3000))
    s.step("report: Yes clears", lambda p: (p.locator("#rp-draft-yes").click(timeout=3000), p.wait_for_timeout(600)))
    left = s.page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('lofc.report.draft.'))")
    s.note("report: Clear draft empties the form, puts our availability back, photo and storage",
           None if ta.input_value() == "" and s.page.locator("#f-avpct").input_value() != "64"
           and s.page.locator("#rp-photo-img").is_hidden() and not left else left)
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    s.page.wait_for_timeout(500)
    s.note("report: nothing comes back after Clear draft",
           None if s.page.locator("#rp-form").is_hidden() and s.page.locator("#rp-photo-img").is_hidden()
           else "draft came back")
    _clear_drafts(s)


def report_season_switch(s, w):
    """Season switch keeps the page and the player, and is in the URL."""
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    sel = s.control("Season")
    if sel is None:
        return s.note("report: season", skipped="no Season select")
    s.step("report: season 2026/27", lambda p: sel.select_option(value="319", timeout=3000))
    s.note("report: season in the URL", None if "season=319" in s.page.url else s.page.url)
    s.note("report: same player, other season",
           None if "Markanday" in s.page.inner_text("#h-name") or "No report" in s.page.inner_text("#rp-status")
           else "neither his report nor a message")


def report_history_and_url(s, w):
    """Two players, back and forward between them; the URL reopens the same report."""
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    box = s.control("Find a player", "text")
    s.step("report: search another player", lambda p: box.fill("Nygren", timeout=3000))
    res = s.page.locator("#rp-results [data-action=pick]")
    try:
        res.first.wait_for(timeout=4000)
    except Exception:
        return s.note("report: history", skipped="no result for 'Nygren'")
    s.step("report: open him", lambda p: res.first.click(timeout=3000))
    second = s.page.url
    name2 = s.page.inner_text("#h-name")
    s.step("report: back", lambda p: p.go_back())
    s.note("report: back shows the first player", None if "Markanday" in s.page.inner_text("#h-name") else s.page.inner_text("#h-name"))
    s.step("report: forward", lambda p: p.go_forward())
    s.note("report: forward shows the second player", None if s.page.inner_text("#h-name") == name2 else s.page.inner_text("#h-name"))
    fresh = s.page.context.new_page()
    try:
        fresh.goto(second, wait_until="load")
        fresh.locator("#rp-body:not([hidden])").wait_for(timeout=6000)
        s.note("report: shareable URL reopens the same report",
               None if fresh.inner_text("#h-name") == name2 else fresh.inner_text("#h-name"))
    except Exception as e:
        s.note("report: shareable URL reopens the same report", str(e).splitlines()[0][:100])
    finally:
        fresh.close()


def report_layout_widths(s, w):
    """With the form open, nothing overflows at any width."""
    for width in s.widths:
        s.page.set_viewport_size({"width": width, "height": 900})
        s.goto(REPORT_BASE, check=True, desc=f"report: layout @{width}")
        _report_ready(s)
        s.step(f"report: form open @{width}", lambda p: p.locator("#rp-write").click(timeout=3000))
        s.shot("form_layout", width, full=True)
    s.page.set_viewport_size({"width": w, "height": 900})



# -- Compare -------------------------------------------------------------------------------
CMP3 = "/compare?season=318&position=Winger&a=39154-5&b=150216-5&c=47739-5"


def _cmp_heads(s):
    return [t.strip() for t in s.page.locator("#cmp-sum thead a.nm").all_inner_texts()]


def compare_three_players_every_width(s, w):
    """Three wingers at 1280 / 1440 / 1920: every section draws, nothing overflows."""
    for width in s.widths:
        s.page.set_viewport_size({"width": width, "height": 900})
        s.goto(CMP3, check=True, desc=f"compare: three players @{width}")
        s.shot("three", width, full=True)
        body = s.page.inner_text("main")
        s.note(f"compare: every section @{width}", None if all(t in body for t in (
            "Composite", "Performance profile", "Physical profile", "Performance · in the rating",
            "Physical · in the rating", "Packing zones")) else "a section is missing")
    s.page.set_viewport_size({"width": w, "height": 900})
    s.note("compare: three name columns", None if len(_cmp_heads(s)) == 3 else _cmp_heads(s))


def compare_defaults_fill_the_url(s, w):
    """A bare /compare opens two players and writes them into the URL (shareable)."""
    s.goto("/compare?season=318&position=Winger", check=True, desc="compare: defaults")
    s.note("compare: two defaults", None if len(_cmp_heads(s)) == 2 else _cmp_heads(s))
    s.note("compare: defaults in the URL", None if re.search(r"[?&]a=\d+-\d+.*&b=\d+-\d+", s.page.url)
           else s.page.url)


def compare_position_season_back_forward(s, w):
    """position -> season, then back x2 / forward x2 restore the state; the URL reopens it."""
    s.goto("/compare?season=318&position=Winger", check=False)
    pos, sea = _need(s, "position"), _need(s, "season")
    if pos is None or sea is None:
        return
    states = [s.snapshot()]
    s.step("compare: position = Centre Back", lambda p: pos.select_option(value="Centre Back", timeout=3000))
    states.append(s.snapshot())
    s.note("compare: position change picks two Centre Backs",
           None if "Centre Back" in s.page.inner_text("#cmp-title") and len(_cmp_heads(s)) == 2 else s.page.inner_text("#cmp-title"))
    _pick_other(s, sea, "compare: change season")
    states.append(s.snapshot())
    for i in (1, 0):
        s.step(f"compare: back to state {i}", lambda p: p.go_back())
        s.note(f"compare: back restores state {i}", None if s.snapshot() == states[i]
               else f"expected {states[i]}, got {s.snapshot()}")
    for i in (1, 2):
        s.step(f"compare: forward to state {i}", lambda p: p.go_forward())
        s.note(f"compare: forward restores state {i}", None if s.snapshot() == states[i]
               else f"expected {states[i]}, got {s.snapshot()}")
    other = s.page.context.new_page()
    try:
        from web_check import open_fresh
        got = open_fresh(other, s.page.url)
    finally:
        other.close()
    s.note("compare: URL is shareable", None if got == states[2] else f"reopened as {got}")


def compare_pick_from_pool_list(s, w):
    """Focusing a slot lists the ranked pool; clicking one puts him in that slot."""
    s.goto("/compare?season=318&position=Winger", check=False)
    box = s.page.locator("#slot-b")
    s.step("compare: open Player B list", lambda p: box.click(timeout=3000))
    items = s.page.locator("#res-b [data-action=pick]")
    if items.count() < 4:
        return s.note("compare: pool list", skipped="fewer than 4 players listed")
    target = items.nth(3)
    name = target.inner_text().split(" — ")[0].strip()
    s.step("compare: pick the 4th player into B", lambda p: target.click(timeout=3000))
    s.note("compare: B is the picked player", None if name in _cmp_heads(s)[1] else f"{name} vs {_cmp_heads(s)}")


def compare_search_this_position_only(s, w):
    """C5 (owner 2026-11-09): search in Player C lists only Wingers; a pick keeps the position
    and the other two slots."""
    s.goto(CMP3, check=False)
    heads = _cmp_heads(s)
    box = s.page.locator("#slot-c")
    s.step("compare: type in Player C", lambda p: (box.click(timeout=3000), box.fill("son", timeout=3000)))
    res = s.page.locator("#res-c [data-action=pick]")
    try:
        s.page.wait_for_function("() => document.querySelectorAll('#res-c [data-action=pick]').length > 1", timeout=5000)
    except Exception:
        return s.note("compare: search this position", skipped="no result for 'son'")
    texts = [t for t in res.all_inner_texts() if "none" not in t]
    bad = [t for t in texts if "Winger" not in t]
    s.note("compare: search lists Wingers only", None if texts and not bad else f"other positions: {bad[:3]}")
    i = next((k for k, t in enumerate(res.all_inner_texts()) if "Winger" in t and t.split(" · ")[0] not in " ".join(heads[:2])), None)
    if i is None:
        return s.note("compare: pick from search", skipped="no other winger listed")
    s.step("compare: pick a winger into C", lambda p: res.nth(i).click(timeout=3000))
    s.note("compare: position kept", None if "Winger" in s.page.inner_text("#cmp-title") else s.page.inner_text("#cmp-title"))
    s.note("compare: A and B kept", None if _cmp_heads(s)[:2] == heads[:2] else f"{heads} -> {_cmp_heads(s)}")


def compare_none_in_c(s, w):
    s.goto(CMP3, check=False)
    box = s.page.locator("#slot-c")
    s.step("compare: open Player C list", lambda p: box.click(timeout=3000))
    none = s.page.locator("#res-c [data-action=pick]").first
    s.step("compare: Player C = none", lambda p: none.click(timeout=3000))
    s.note("compare: two players left", None if len(_cmp_heads(s)) == 2 else _cmp_heads(s))
    s.note("compare: c gone from the URL", None if "&c=" not in s.page.url and "?c=" not in s.page.url else s.page.url)


def compare_name_opens_card(s, w):
    s.goto(CMP3, check=False)
    link = s.page.locator("#cmp-sum thead a.nm").first
    _go_card(s, "compare: a name opens his card with a way back", lambda: link.click(timeout=3000))
    s.note("compare: back link returns to Compare", None if "back=%2Fcompare" in s.page.url else s.page.url)
    s.step("compare: browser back", lambda p: p.go_back(), expect_nav=True)
    s.note("compare: same players after back", None if len(_cmp_heads(s)) == 3 else _cmp_heads(s))


def compare_zones_and_money(s, w):
    s.goto(CMP3, check=False)
    m = s.page.locator("#pz-m")
    if m.count() and m.is_visible():
        for v in m.evaluate("e => [...e.options].map(o => o.value)")[1:4]:
            s.step(f"compare: zone measure {v}", lambda p, v=v: m.select_option(value=v, timeout=3000))
        s.note("compare: one pitch per player", None if s.page.locator("#pz .pitch").count() == 3
               else f"{s.page.locator('#pz .pitch').count()} pitches")
    else:
        s.note("compare: packing zones", skipped="no zone data")
    sw = s.page.get_by_label("Market value")
    s.step("compare: Market value on", lambda p: sw.check(timeout=3000))
    s.note("compare: Market row shown", None if "Market (€m)" in s.page.inner_text("#cmp-sum") else "no Market row")
    s.step("compare: Market value off", lambda p: sw.uncheck(timeout=3000))


def compare_special_cases(s, w):
    """Goalkeepers (no physical), a 2024/25 pair (no physical data), a thin-pool player
    (no composite, 'vs N' in the headings) and a league filter all draw cleanly."""
    for label, path, want in (
        ("goalkeepers", "/compare?season=318&position=Goalkeeper&a=66767-3&b=6423-4", "Performance profile"),
        ("2024/25", "/compare?season=317&position=Winger&a=142372-903&b=36385-901", "Performance profile"),
        # Harry Gathercole, PL2 Winger 2026/27 (pool of 8); Lyall Cameron, the midfield fallback
        ("thin pool", "/compare?season=319&position=Winger&a=2000159726-903", "Not rated: only"),
        ("midfield pool", "/compare?season=319&position=Central%20Mid&a=2000169232-901",
         "Rated against all midfielders"),
        ("league filter", "/compare?season=318&position=Centre%20Back&leagues=Championship&leagues=National%20League",
         "Performance profile")):
        s.goto(path, check=True, desc=f"compare: {label}")
        s.shot("case_" + re.sub(r"\W+", "_", label), w, full=True)
        s.note(f"compare: {label} draws", None if want in s.page.inner_text("main") else f"no {want!r}")
        if label == "goalkeepers":
            s.note("compare: goalkeepers have no Physical profile",
                   None if not s.page.locator("#c-phrad").is_visible() else "Physical profile shown")


def compare_remembers_players(s, w):
    """R4a: two players chosen, away to Players, back by the nav link: the same two players."""
    s.goto("/compare?season=318&position=Winger&a=39154-5&b=150216-5", check=False)
    heads = _cmp_heads(s)
    s.step("compare: to Players by the nav", lambda p: p.locator("nav a[href='/players']").click(timeout=3000),
           expect_nav=True)
    s.step("compare: back by the nav", lambda p: p.locator("nav a[href='/compare']").click(timeout=3000),
           expect_nav=True)
    try:
        s.page.wait_for_function("() => document.querySelectorAll('#cmp-sum thead a.nm').length >= 2", timeout=8000)
    except Exception:
        pass
    s.note("compare: same players after the nav", None if heads and _cmp_heads(s) == heads
           else f"{heads} -> {_cmp_heads(s)}")
    s.note("compare: URL restored", None if "a=39154-5" in s.page.url and "b=150216-5" in s.page.url else s.page.url)
    s.goto("/compare?season=318&position=Winger&a=47739-5&b=39154-5", check=False)
    s.note("compare: explicit URL wins", None if "a=47739-5" in s.page.url else s.page.url)


def compare_download(s, w):
    """R4b: one self-contained file of the screen; two players: no Player C, no controls."""
    s.goto("/compare?season=318&position=Winger&a=39154-5&b=150216-5", check=False)
    heads = _cmp_heads(s)
    try:
        with s.page.expect_download(timeout=8000) as dl:
            s.step("compare: Download", lambda p: p.locator("#cmp-dl").click(timeout=3000))
        d = dl.value
        name, text = d.suggested_filename, open(d.path(), encoding="utf-8").read()
        import shutil
        s.out.mkdir(parents=True, exist_ok=True)
        shutil.copy(d.path(), s.out / name)
    except Exception as e:
        return s.note("compare: download", f"no download: {str(e).splitlines()[0][:100]}")
    bad = [] if re.fullmatch(r"Compare_[A-Za-z0-9_]+_v_[A-Za-z0-9_]+_2025_26\.html", name) else [f"name {name}"]
    bad += [f"has {m!r}" for m in ("Player C", "/static/", "<script", "<link", "<select", "<input",
                                   "<button", 'id="filters"', "href=") if m in text]
    bad += [f"missing {m!r}" for m in ('id="cmp-sum"', "<svg", "Performance profile", "Packing zones")
            if m not in text]
    bad += [f"missing {h!r}" for h in heads if h not in text]
    if not text.lower().startswith("<!doctype html"):
        bad.append("not a document")
    s.note("compare: download is the screen, two players, no controls", "; ".join(bad) or None)
    if text and name:
        page = s.page.context.new_page()
        try:
            page.set_viewport_size({"width": w, "height": 900})
            page.set_content(text)
            page.screenshot(path=str(s.out / "compare_download.png"), full_page=True)
            cols = page.evaluate("() => document.querySelectorAll('#cmp-sum thead th').length")
            s.note("compare: file has two player columns", None if cols == 3 else f"{cols - 1} columns")
        finally:
            page.close()


def compare_more_filters(s, w):
    """C4: More filters narrow the list a picker shows, live in the URL, and reopen from it;
    typing a name still searches everyone."""
    s.goto("/compare?season=318&position=Winger", check=False)

    def listed():
        box = s.page.locator("#slot-b")
        box.click(timeout=3000)
        s.page.locator("#res-b [data-action=pick]").first.wait_for(timeout=4000)
        n = s.page.locator("#res-b [data-action=pick]").count()
        s.page.keyboard.press("Escape")
        return n
    before = listed()
    b = s.page.get_by_role("button", name=re.compile("More filters", re.I)).first
    s.step("compare: open More filters", lambda p: b.click(timeout=3000))
    foot = _need(s, "Preferred foot")
    if foot is None:
        return
    s.step("compare: foot = Left", lambda p: foot.select_option(value="Left", timeout=3000))
    age = s.page.locator("#f-age")
    s.step("compare: max age = 24", lambda p: age.evaluate(
        "e => { e.value = 24; e.dispatchEvent(new Event('change', {bubbles: true})); }"))
    s.note("compare: filters in the URL", None if "foot=Left" in s.page.url and "max_age=24" in s.page.url else s.page.url)
    s.note("compare: button counts them", None if "2 active" in b.inner_text() else b.inner_text())
    after = listed()
    s.note("compare: the picker list is narrowed", None if 0 < after < before else f"{before} -> {after}")
    box = s.page.locator("#slot-c")
    s.step("compare: type a name in Player C", lambda p: (box.click(timeout=3000), box.fill("son", timeout=3000)))
    try:
        s.page.wait_for_function("() => document.querySelectorAll('#res-c [data-action=pick]').length > 1", timeout=5000)
        typed = len([t for t in s.page.locator("#res-c [data-action=pick]").all_inner_texts() if "none" not in t])
        s.note("compare: typing searches past the filters", None if typed > 0 else "no results")
    except Exception:
        s.note("compare: typing searches past the filters", skipped="no result for 'son'")
    s.page.keyboard.press("Escape")
    fresh = s.page.context.new_page()
    try:
        fresh.goto(s.page.url, wait_until="load")
        fresh.locator("#cmp-body:not([hidden])").wait_for(timeout=6000)
        ok = fresh.locator("#f-foot").input_value() == "Left" and fresh.locator("#more").is_visible()
        s.note("compare: URL reopens with the filters shown", None if ok else "filters lost")
    except Exception as e:
        s.note("compare: URL reopens with the filters shown", str(e).splitlines()[0][:100])
    finally:
        fresh.close()


# -- Squads & loans (rebuilt 2026-11-16) -------------------------------------------------------
SQ_ORIENT = "/squads?league=League+One&club=Leyton+Orient"
# the 7 leagues with Transfermarkt squad data; any other league has none
SQ_TM_LEAGUES = {"Championship", "League One", "League Two", "National League",
                 "Scottish Premiership", "Scottish Championship", "Premier League 2"}


def _sq_rows(s):
    """Rows in the list (the table draws them in pages as it scrolls; the total is on tbody)."""
    t = s.page.locator("#sq-body").get_attribute("data-total")
    return int(t) if t and t.isdigit() else 0


def _sq_tile(s, label):
    """A tile's value as an int (the tiles say "3,783")."""
    for t in s.page.locator("#sq-tiles .tile").all():
        if t.locator(".k").inner_text().strip() == label:
            return int(t.locator(".v").inner_text().replace(",", "") or 0)
    return None


def _sq_heads(s):
    return [h.strip().replace("ⓘ", "").replace(" ▲", "").replace(" ▼", "").strip()
            for h in s.page.locator("#sq-head th").all_inner_texts()]


def _sq_col(s, label):
    """Every drawn cell of one column, by its header label."""
    heads = _sq_heads(s)
    if label not in heads:
        return []
    i = heads.index(label)
    return s.page.locator(f"#sq-body tr.click td:nth-child({i + 1})").all_inner_texts()


def _sq_clubs(s):
    """This league's clubs, as the Club box lists them when opened without typing."""
    s.page.locator("#f-club").focus()
    s.page.wait_for_timeout(100)
    out = [b.get_attribute("data-club") for b in s.page.locator("#club-results button[data-club]").all()]
    s.page.locator("#f-club").press("Escape")
    return [c for c in out if c and c != "All"]


def _pick_club(s, club):
    """Pick a club from the Club box (type its name, click it): returns the click step."""
    def go(p):
        box = p.locator("#f-club")
        box.click(timeout=3000)
        box.fill(club)
        p.locator(f'#club-results button[data-club="{club}"]').first.click(timeout=3000)
        p.wait_for_function("c => new URLSearchParams(location.search).get('club') === c", arg=club, timeout=5000)
    return go


def _sq_non_tm(s):
    """(league, club) in a league with no Transfermarkt data, from the page's own lists."""
    leagues = s.page.locator("#f-league option").all_inner_texts()
    other = [x for x in leagues if x != "All" and x not in SQ_TM_LEAGUES]
    if not other:
        return None, None
    s.step(f"squads: League = {other[0]}", lambda p: p.locator("#f-league").select_option(value=other[0], timeout=3000))
    clubs = _sq_clubs(s)
    return other[0], (clubs[0] if clubs else None)


def squads_first_view(s, w):
    """Opens on Leyton Orient: League + Club in the URL, tiles = rows, the date line names both
    sources in one quiet "Data as of" line beside Download (N40: no amber), the filter boxes
    line up, the first row is in view."""
    s.goto("/squads", check=False)
    _wait_js(s, "() => /club=/.test(location.search)")
    s.note("squads: opens on Leyton Orient", None if "club=Leyton+Orient" in s.page.url
           and "league=League+One" in s.page.url else s.page.url)
    n = _sq_rows(s)
    s.note("squads: Players tile = rows", None if n and _sq_tile(s, "Players") == n
           else f"tile {_sq_tile(s, 'Players')} vs {n} rows")
    line = s.page.inner_text("#sq-asof")
    s.note("squads: date line names Impect and Transfermarkt",
           None if re.match(r"Data as of: Impect \d+ \w{3} · Transfermarkt", line) else line)
    s.note("squads: date line sits beside Download", None if s.page.locator(".sq-head #sq-asof").count() else "not in the table head")
    s.note("squads: no amber anywhere (N40)", None if not s.page.locator("#v-squads .stale").count() else "amber shown")
    # owner 2026-12-07 (N40): both filter rows share one grid -- the boxes' left edges line up
    lefts = s.page.evaluate("""() => [...document.querySelectorAll('#v-squads .sq-grid')].map(g =>
        [...g.children].map(c => Math.round(c.getBoundingClientRect().left)))""")
    ok = len(lefts) == 2 and lefts[0][:3] == lefts[1][:3] and lefts[0][3] == lefts[1][4]
    s.note("squads: filter boxes line up in both rows", None if ok else str(lefts))
    first = s.page.locator("#sq-body tr.click").first
    box = first.bounding_box() if first.count() else None
    s.note("squads: first row inside the 1440x900 viewport",
           None if box and box["y"] + box["height"] <= 900 else f"first row box {box}")
    heads = _sq_heads(s)
    s.note("squads: columns", None if heads[:4] == ["Player", "Position", "Age", "Minutes"]
           and heads[4].startswith("Rating") and heads[5:] == ["Contract to", "Loan", "Loan ends"] else str(heads))


def squads_markers(s, w):
    """Orient: registered players with no minutes are marked; any 'Not on TM list' and 'Now at'
    markers read as the owner's wording, the date from the data."""
    s.goto(SQ_ORIENT, check=False)
    marks = s.page.locator("#sq-body .mk").all_inner_texts()
    s.note("squads: 'TM only, no minutes' marked", None if "TM only, no minutes" in marks else str(marks[:5]))
    bad = [m for m in marks if not (m == "TM only, no minutes"
                                    or re.fullmatch(r"Not on TM list \(\d{1,2} \w{3}\)", m)
                                    or re.fullmatch(r"Now at .+", m))]
    s.note("squads: every marker is one of the three", None if not bad else str(bad[:5]))
    rows = s.page.locator("#sq-body tr.click").all()
    zero = [r for r in rows if "TM only, no minutes" in r.inner_text()]
    i = _sq_heads(s).index("Minutes")
    s.note("squads: TM-only rows show 0 minutes",
           None if zero and all(r.locator("td").nth(i).inner_text() == "0" for r in zero) else "minutes not 0")


def squads_layout_widths(s, w):
    """Orient, a club in a league with no Transfermarkt data, and Loans out, at every width."""
    for width in s.widths:
        s.page.set_viewport_size({"width": width, "height": 900})
        s.goto(SQ_ORIENT, check=True, desc=f"squads: Leyton Orient @{width}")
        s.shot("orient", width)
        s.goto(SQ_ORIENT + "&view=out", check=True, desc=f"squads: Orient loans out @{width}")
        s.shot("loans_out", width)
        s.goto(SQ_ORIENT, check=False)
        league, club = _sq_non_tm(s)
        if club:
            s.step(f"squads: Club = {club} @{width}", _pick_club(s, club))
            s.shot("non_tm_club", width)
    s.page.set_viewport_size({"width": w, "height": 900})


def squads_club_search(s, w):
    """Owner 2026-11-23: typing in the Club box finds a club in ANY league and switches league and
    club at once; the three View buttons are the same width."""
    s.goto(SQ_ORIENT, check=False)
    widths = s.page.evaluate("() => [...document.querySelectorAll('#f-view button')].map(b => Math.round(b.getBoundingClientRect().width))")
    box = s.page.evaluate("() => { const g = document.getElementById('f-view').getBoundingClientRect(), b = [...document.querySelectorAll('#f-view button')].pop().getBoundingClientRect(); return Math.round(g.right - b.right); }")
    s.note("squads: View buttons equal, no space after Loans out",
           None if widths and max(widths) - min(widths) <= 2 and box <= 2 else f"widths {widths}, gap {box}")
    s.step("squads: type 'celtic' in Club", lambda p: (p.locator("#f-club").click(timeout=3000), p.locator("#f-club").fill("celtic")))
    hits = s.page.locator("#club-results button[data-club]")
    first = hits.first
    s.note("squads: club search lists another league's club",
           None if hits.count() and "Scottish" in first.inner_text() else s.page.locator("#club-results").inner_text()[:120])
    if hits.count():
        club, league = first.get_attribute("data-club"), first.get_attribute("data-league")
        s.step("squads: pick it", lambda p: first.click(timeout=3000))
        s.page.wait_for_timeout(400)
        q = s.page.evaluate("() => Object.fromEntries(new URLSearchParams(location.search))")
        s.note("squads: league and club switched together",
               None if q.get("club") == club and q.get("league") == league and _sq_rows(s) > 0 else str(q))


def squads_exercise_controls(s, w):
    """The generic exerciser over every filter control (rows are left to the scenarios)."""
    g = s.exercise.__globals__
    orig = g["sample_controls"]
    g["sample_controls"] = lambda cs, **kw: orig([c for c in cs if c["kind"] != "row"], **kw)
    try:
        s.exercise("/squads?league=League+Two&club=All")
    finally:
        g["sample_controls"] = orig


def squads_league_club(s, w):
    """League -> Club in a Transfermarkt league, then in a league without: there the date line
    says so and the contract and loan columns are gone."""
    s.goto(SQ_ORIENT, check=False)
    s.step("squads: League = League Two", lambda p: p.locator("#f-league").select_option(value="League Two", timeout=3000))
    s.note("squads: club resets to All", None if s.page.locator("#f-club").input_value() == "All clubs" else s.page.url)
    s.note("squads: Club column with All clubs", None if _sq_heads(s)[0] == "Club" else str(_sq_heads(s)))
    clubs = _sq_clubs(s)
    s.step(f"squads: Club = {clubs[0]}", _pick_club(s, clubs[0]))
    s.note("squads: TM league club has contracts", None if "Contract to" in _sq_heads(s) else str(_sq_heads(s)))
    league, club = _sq_non_tm(s)
    if not club:
        return s.note("squads: league with no Transfermarkt data", skipped="every league has TM data")
    s.step(f"squads: Club = {club}", _pick_club(s, club))
    s.note(f"squads: {club} lists players", None if _sq_rows(s) > 5 else f"{_sq_rows(s)} rows")
    s.note("squads: no contract or loan columns", None if "Contract to" not in _sq_heads(s)
           and "Loan" not in _sq_heads(s) else str(_sq_heads(s)))
    s.note("squads: date line says no Transfermarkt data",
           None if "No Transfermarkt data" in s.page.inner_text("#sq-asof") else s.page.inner_text("#sq-asof"))
    s.note("squads: no Transfermarkt markers", None if not s.page.locator("#sq-body .mk", has_text="TM").count() else "TM marker shown")


def squads_open_back(s, w):
    """Open a player from Orient's squad; the card's back link and browser back return."""
    s.goto(SQ_ORIENT, check=False)
    snap = s.snapshot()
    row = s.page.locator("#sq-body tr[data-href]").first
    if not row.count():
        return s.note("squads: open a player", skipped="no linked row")
    href = row.locator("td.pname a").get_attribute("href") or ""
    s.note("squads: name links to the card with ?back=", None if "?back=%2Fsquads" in href else href)
    _go_card(s, "squads: row opens the player card with a way back", lambda: row.locator("td").nth(1).click(timeout=3000))
    back = s.page.locator("#back")
    s.note("squads: back link keeps the filters",
           None if (back.get_attribute("href") or "").startswith("/squads?") and "Leyton" in back.get_attribute("href")
           else back.get_attribute("href"))
    s.step("squads: browser back", lambda p: p.go_back(), expect_nav=True)
    s.note("squads: back restores filters", None if s.snapshot() == snap else f"before {snap} / after {s.snapshot()}")
    row = s.page.locator("#sq-body tr[data-href]").first
    _go_card(s, "squads: open again", lambda: row.locator("td").nth(1).click(timeout=3000))
    s.step("squads: click ← Back", lambda p: p.locator("#back").click(timeout=3000), expect_nav=True)
    s.page.wait_for_url(re.compile(r"/squads\?"), timeout=6000)
    s.note("squads: ← Back lands on the same squad", None if "Leyton" in s.page.url and _sq_rows(s) > 20 else s.page.url)


def squads_views(s, w):
    """View: Loans in (every Loan 'From'), Loans out (every Loan 'To', minutes at the loan
    club); tiles agree; view in the URL; Squad restores the list."""
    s.goto(SQ_ORIENT, check=False)
    squad = _sq_rows(s)
    tiles = {k: _sq_tile(s, k) for k in ("Loans in", "Loans out")}
    s.step("squads: View = Loans in", lambda p: p.locator("#f-view [data-view=in]").click(timeout=3000))
    loans = _sq_col(s, "Loan")
    s.note("squads: loans in, every Loan 'From …'", None if loans and all(x.startswith("From ") for x in loans) else str(loans[:4]))
    s.note("squads: Loans in tile = rows", None if tiles["Loans in"] == _sq_rows(s) else f"{tiles} / {_sq_rows(s)}")
    s.note("squads: view=in in the URL", None if "view=in" in s.page.url else s.page.url)
    s.step("squads: View = Loans out", lambda p: p.locator("#f-view [data-view=out]").click(timeout=3000))
    loans = _sq_col(s, "Loan")
    s.note("squads: loans out, every Loan 'To …'", None if loans and all(x.startswith("To ") for x in loans) else str(loans[:4]))
    s.note("squads: Loans out tile = rows", None if tiles["Loans out"] == _sq_rows(s) else f"{tiles} / {_sq_rows(s)}")
    s.note("squads: minutes at the loan club", None if "Minutes (loan club)" in _sq_heads(s) else str(_sq_heads(s)))
    s.step("squads: View = Squad", lambda p: p.locator("#f-view [data-view=squad]").click(timeout=3000))
    s.note("squads: Squad restores the list", None if _sq_rows(s) == squad else f"{squad} -> {_sq_rows(s)}")


def squads_filters_url(s, w):
    """Each filter narrows the list and is in the URL; the URL reopens identically."""
    s.goto("/squads?league=League+One&club=All", check=False)
    base = _sq_rows(s)
    for sel, value, param in (("#f-contract", "Under 12 months", "contract="),
                              ("#f-loan", "On loan", "loan=On")):
        s.step(f"squads: {sel[3:]} = {value}", lambda p, sel=sel, v=value: p.locator(sel).select_option(value=v, timeout=3000))
        s.note(f"squads: {value} narrows", None if 0 < _sq_rows(s) < base else f"{base} -> {_sq_rows(s)}")
        s.note(f"squads: {value} in the URL", None if param in s.page.url else s.page.url)
        s.step(f"squads: {sel[3:]} = Any", lambda p, sel=sel: p.locator(sel).select_option(value="Any", timeout=3000))
    s.step("squads: Position = Goalkeeper", lambda p: p.locator("#f-position").select_option(value="Goalkeeper", timeout=3000))
    pos = _sq_col(s, "Position")
    s.note("squads: every row a goalkeeper", None if pos and all(x.startswith("Goalkeeper") for x in pos) else str(pos[:4]))
    s.step("squads: Maximum age 21", lambda p: p.locator("#f-age").evaluate(
        "e => { e.value = 21; e.dispatchEvent(new Event('change', {bubbles: true})); }"))
    ages = [int(a) for a in _sq_col(s, "Age") if a.isdigit()]
    s.note("squads: every age 21 or under", None if ages and max(ages) <= 21 else str(ages[:6]))
    s.step("squads: Contract = Under 6 months", lambda p: p.locator("#f-contract").select_option(value="Under 6 months", timeout=3000))
    url = s.page.url
    s.note("squads: every filter in the URL", None if all(x in url for x in ("position=Goalkeeper", "max_age=21", "contract=Under"))
           else url)
    want = s.snapshot()
    other = s.page.context.new_page()
    try:
        from web_check import open_fresh
        got = open_fresh(other, url)
    finally:
        other.close()
    s.note("squads: URL is shareable", None if got == want else f"{url} reopened as {got}")


def squads_rating_sort(s, w):
    """Rating sorts only within one league: not offered across leagues (and refused by the
    server); offered in one league, and sorts."""
    s.goto("/squads?league=All&club=All&sort=Rating&dir=desc", check=False)
    s.note("squads: no Rating sort across leagues", None if not s.page.locator("#sq-head [data-sort='Rating']").count()
           and "sort=" not in s.page.url else s.page.url)
    s.goto("/squads?league=League+One&club=All", check=False)
    head = s.page.locator("#sq-head [data-sort='Rating']")
    if not head.count():
        return s.note("squads: Rating sort in one league", "not offered")
    s.step("squads: sort by Rating (asc)", lambda p: head.click(timeout=3000))
    s.step("squads: sort by Rating (desc)", lambda p: s.page.locator("#sq-head [data-sort='Rating']").click(timeout=3000))
    vals = [float(v) for v in _sq_col(s, _sq_heads(s)[[h.startswith("Rating") for h in _sq_heads(s)].index(True)])
            if re.fullmatch(r"\d\.\d\d", v.strip().replace("ⓘ", ""))]
    s.note("squads: Rating sorted high to low", None if vals and vals == sorted(vals, reverse=True) else str(vals[:6]))
    s.note("squads: sort in the URL", None if "sort=Rating" in s.page.url and "dir=desc" in s.page.url else s.page.url)
    head = s.page.locator("#sq-head [data-sort='Minutes']")
    s.step("squads: sort by Minutes (asc)", lambda p: head.click(timeout=3000))
    s.step("squads: sort by Minutes (desc)", lambda p: s.page.locator("#sq-head [data-sort='Minutes']").click(timeout=3000))
    first = _sq_col(s, "Minutes")[:1]
    s.note("squads: most minutes first", None if first and int(first[0].replace(",", "")) > 300 else str(first))
    s.step("squads: sort off", lambda p: s.page.locator("#sq-head [data-sort='Minutes']").click(timeout=3000))
    s.note("squads: sort gone from the URL", None if "sort=" not in s.page.url else s.page.url)


def squads_thin_note(s, w):
    """A composite from a thin peer pool is withheld with the not-rated line."""
    s.goto("/squads?league=League+One&club=All", check=False)
    thin = s.page.locator("#sq-body span[data-tip^='Not rated: only'], #sq-body span[title^='Not rated: only']")
    for _ in range(20):
        if thin.count() or not s.page.locator("#sq-body tr.sentinel").count():
            break
        s.page.locator("#tw").evaluate("e => { e.scrollTop = e.scrollHeight; }")
        s.page.wait_for_timeout(150)
    if not thin.count():
        return s.note("squads: thin-pool composite withheld", skipped="no thin pool in League One")
    tip = thin.first.get_attribute("data-tip") or thin.first.get_attribute("title")
    s.note("squads: thin-pool composite withheld with the note",
           None if re.fullmatch(r"Not rated: only \d+ [A-Za-z ]+s in .+ with 450\+ minutes \(needs 10\)\.", tip) else tip)


def squads_row_message(s, w):
    """A squad member with no card: the click says why, in place, no navigation."""
    s.goto(SQ_ORIENT, check=False)
    row = s.page.locator("#sq-body tr[data-row]").first
    if not row.count():
        return s.note("squads: no-profile row", skipped="every row has a profile")
    s.step("squads: click a row with no profile", lambda p: row.locator("td").nth(1).click(timeout=3000))
    msg = s.page.inner_text("#sq-click")
    s.note("squads: the click says why", None if "no profile to open" in msg else repr(msg))


def squads_search(s, w):
    """Player search narrows in place (accent / case-insensitive, on the server)."""
    s.goto("/squads?league=All&club=All", check=False)
    box = _need(s, "player", "text")
    if box is None:
        return
    s.step("squads: search 'smith'", lambda p: (box.fill("smith"), box.press("Enter")))
    names = [n.split("\n")[0] for n in s.page.locator("#sq-body td.pname").all_inner_texts()]
    s.note("squads: every row matches", None if names and all("smith" in n.lower() for n in names) else str(names[:5]))
    s.note("squads: q in the URL", None if "q=smith" in s.page.url else s.page.url)


def squads_scroll_draws_more(s, w):
    """A long list draws its first rows, then the next ones as the table scrolls."""
    s.goto("/squads?league=All&club=All", check=False)
    first = s.page.locator("#sq-body tr.click").count()
    s.step("squads: scroll the table to the end", lambda p: p.locator("#tw").evaluate(
        "e => { e.scrollTop = e.scrollHeight; }"))
    after = s.page.locator("#sq-body tr.click").count()
    s.note("squads: scrolling draws more rows", None if 0 < first < after <= _sq_rows(s) else f"{first} -> {after}")


def squads_download(s, w):
    s.goto(SQ_ORIENT + "&view=out", check=False)
    href = s.page.locator("#csv").get_attribute("href") or ""
    s.note("squads: CSV link carries the filters", None if "club=Leyton" in href and "view=out" in href else href)
    got = s.page.evaluate("(h) => fetch(h).then(r => r.text().then(t => [r.status, t.split('\\n')[0], "
                          "t.trim().split('\\n').length - 1, r.headers.get('content-disposition')]))", href)
    s.note("squads: CSV is the table on screen", None if got[0] == 200
           and got[1].startswith("Player,Position,Age,Minutes (loan club),Rating") and got[1].endswith(",Note")
           and got[2] == _sq_rows(s) and "lofc_squads_leyton_orient_loans_out.csv" in (got[3] or "") else str(got))


def squads_history_and_url(s, w):
    """Two changes, back x2, forward x2 restore state."""
    s.goto(SQ_ORIENT, check=False)
    states = [s.snapshot()]
    s.step("squads: history League = League Two", lambda p: p.locator("#f-league").select_option(value="League Two", timeout=3000))
    states.append(s.snapshot())
    s.step("squads: history View = Loans in", lambda p: p.locator("#f-view [data-view=in]").click(timeout=3000))
    states.append(s.snapshot())
    for i in (1, 0):
        s.step(f"squads: back to state {i}", lambda p: p.go_back())
        s.note(f"squads: back restores state {i}", None if s.snapshot() == states[i]
               else f"expected {states[i]}, got {s.snapshot()}")
    for i in (1, 2):
        s.step(f"squads: forward to state {i}", lambda p: p.go_forward())
        s.note(f"squads: forward restores state {i}", None if s.snapshot() == states[i]
               else f"expected {states[i]}, got {s.snapshot()}")


# -- Scout reports --------------------------------------------------------------------------
# Real local database. Floyd Samba (Scottish Championship centre mid, 2025/26): a pool of 8, so
# his 2025/26 rating is withheld on the web page.
SR_PATH = "/scout-reports"


def _sr_rows(s):
    return s.page.locator("#sr-body tr[data-row]")


def _sr_ready(s):
    try:
        s.page.locator("#sr-main:not([hidden])").wait_for(timeout=6000)
        return True
    except Exception:
        return False


def scout_first_view(s, w):
    """Sync line, four tabs (By club added 2026-11-27), the filters and the table; Refresh is never pressed."""
    s.goto(SR_PATH, check=True, desc="scout reports: first view")
    if not _sr_ready(s):
        return s.note("scout reports: page draws", "main never shown: " + s.page.inner_text("main")[:120])
    s.note("scout reports: sync line", None if re.search(r"synced", s.page.inner_text("#sr-sync"), re.I)
           else s.page.inner_text("#sr-sync"))
    tabs = s.page.locator("#sr-tabs button")
    s.note("scout reports: four tabs", None if tabs.count() == 4 else f"{tabs.count()} tabs")
    s.note("scout reports: rows drawn", None if _sr_rows(s).count() > 0 else "no rows")
    s.note("scout reports: caption", None if re.search(r"\d+ of [\d,]+ reports", s.page.inner_text("#sr-cap"))
           else s.page.inner_text("#sr-cap"))
    s.note("scout reports: Refresh present (never pressed: reads the club's sheet)",
           None if s.page.locator("#sr-refresh").is_visible() else "no Refresh button")


def scout_filters_url(s, w):
    """A filter narrows the list, goes in the URL, back restores it, the URL reopens it."""
    s.goto(SR_PATH, check=False)
    sel = _need(s, "Verdict")
    if sel is None:
        return
    before = _sr_rows(s).count()
    s.step("scout reports: Verdict = Sign", lambda p: sel.select_option(value="Sign", timeout=3000))
    after = _sr_rows(s).count()
    s.note("scout reports: filter narrows", None if 0 < after < before else f"{before} -> {after}")
    s.note("scout reports: filter in the URL", None if "verdict=Sign" in s.page.url else s.page.url)
    url = s.page.url
    s.step("scout reports: back", lambda p: p.go_back())
    s.note("scout reports: back restores all", None if _sr_rows(s).count() == before
           else f"{_sr_rows(s).count()} rows, expected {before}")
    s.goto(urlparse(url).path + "?" + urlparse(url).query, check=True, desc="scout reports: shared filter URL")
    s.note("scout reports: shared URL keeps the filter",
           None if s.page.locator("#f-verdict").input_value() == "Sign" and _sr_rows(s).count() == after
           else f"{s.page.locator('#f-verdict').input_value()} / {_sr_rows(s).count()}")


def scout_squad_role(s, w):
    """Squad role (owner 2026-11-13): the sheet's values, narrows the list with the caption's
    count, goes in the URL, All restores, combines with another filter."""
    s.goto(SR_PATH, check=False)
    sel = _need(s, "Squad role")
    if sel is None:
        return
    opts = sel.locator("option").all_inner_texts()
    want = ["All", "Core (>70% of Minutes)", "Support (21-69% of Minutes)", "Fringe (<20% of Minutes)",
            "Emerging Talent (Ready in Next 12-18 Months)", "Below the Required Standard for LOFC"]
    s.note("scout reports: Squad role options", None if opts == want else opts)
    before = _sr_rows(s).count()
    cap = lambda: s.page.inner_text("#sr-cap")
    s.step("scout reports: Squad role = Core", lambda p: (sel.select_option(value="Core (>70% of Minutes)", timeout=3000),
                                                           p.wait_for_timeout(600)))
    after = _sr_rows(s).count()
    s.note("scout reports: squad role narrows", None if 0 < after < before else f"{before} -> {after}")
    s.note("scout reports: caption counts the filtered rows",
           None if cap().startswith(f"{after:,} of ") else cap())
    s.note("scout reports: squad role in the URL", None if "role=Core" in s.page.url else s.page.url)
    s.shot("squad_role_core", w)
    v = _need(s, "Verdict")
    if v is not None:
        s.step("scout reports: plus Verdict = Sign", lambda p: (v.select_option(value="Sign", timeout=3000),
                                                                 p.wait_for_timeout(600)))
        both = _sr_rows(s).count()
        s.note("scout reports: squad role combines with Verdict", None if both <= after and "role=Core" in s.page.url
               and "verdict=Sign" in s.page.url else f"{both} rows / {s.page.url}")
        s.step("scout reports: Verdict = All", lambda p: (v.select_option(value="All", timeout=3000),
                                                           p.wait_for_timeout(600)))
    s.step("scout reports: Squad role = All", lambda p: (sel.select_option(value="All", timeout=3000),
                                                          p.wait_for_timeout(600)))
    s.note("scout reports: All restores every row", None if _sr_rows(s).count() == before and "role=" not in s.page.url
           else f"{_sr_rows(s).count()} rows / {s.page.url}")
    s.goto(SR_PATH + "?role=Fringe%20(%3C20%25%20of%20Minutes)", check=True, desc="scout reports: squad role URL")
    s.note("scout reports: URL opens the squad role", None if sel.input_value() == "Fringe (<20% of Minutes)"
           and 0 < _sr_rows(s).count() < before else sel.input_value())


def scout_by_club(s, w):
    """Owner 2026-11-27 (phase 5b): By club lists each club we hold reports on; a click shows its
    reports, and the search finds a club's players and the games it played in."""
    s.goto(SR_PATH, check=False)
    try:
        s.page.locator('#sr-tabs [data-tab="clubs"]').wait_for(timeout=8000)
    except Exception:                                   # noqa: BLE001
        return s.note("scout reports: By club", skipped="no reports here")
    s.step("scout reports: By club tab", lambda p: p.locator('#sr-tabs [data-tab="clubs"]').click(timeout=3000))
    s.page.locator("#sr-body tr[data-club]").first.wait_for(timeout=8000)
    heads = s.page.locator("#sr-thead th").all_inner_texts()
    s.note("scout reports: By club columns", None if heads == ["Club", "Players scouted", "Reports", "Last seen", "Verdicts"] else str(heads))
    total = s.page.locator("#sr-body tr[data-club]").count()
    club = s.page.locator("#sr-body tr[data-club]").first.get_attribute("data-club")
    s.step("scout reports: Find a club", lambda p: p.locator("#f-club-q").fill(club[:4], timeout=3000))
    shown = s.page.locator("#sr-body tr[data-club]").all_inner_texts()
    s.note("scout reports: Find a club narrows the list", None if shown and len(shown) <= total
           and all(club[:4].lower() in t.lower() for t in shown) else str(shown[:3]))
    s.step("scout reports: open a club", lambda p: p.locator("#sr-body tr[data-club]").first.click(timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("scout reports: a club opens its reports", None if "tab=clubs" not in s.page.url and s.page.locator("#f-q").input_value() == club
           and _sr_rows(s).count() > 0 else f"{s.page.url} / {_sr_rows(s).count()} rows")
    s.goto(SR_PATH, check=False)


def scout_search_and_age(s, w):
    s.goto(SR_PATH, check=False)
    box = _need(s, "Search a player, club or game", "text")
    if box is None:
        return
    s.step("scout reports: search", lambda p: (box.fill("Samba", timeout=3000), box.press("Enter")))
    names = s.page.locator("#sr-body .pname").all_inner_texts()
    s.note("scout reports: search matches names", None if names and all("samba" in n.lower() for n in names) else names[:5])
    # Floyd Samba's 2025/26 pool was thin until the midfield fallback (2026-11-16): now rated
    # against all midfielders, tagged on hover
    s.note("scout reports: midfield-pool rating tagged",
           None if s.page.locator("#sr-body [data-tip='Rated against all midfielders']").count()
           else "no 'Rated against all midfielders' tag")
    age = s.page.locator("#f-max_age")
    s.step("scout reports: max age 24", lambda p: (age.fill("24"), age.press("Enter"), age.blur()))
    s.note("scout reports: max age in the URL", None if "max_age=24" in s.page.url else s.page.url)


def scout_tabs(s, w):
    s.goto(SR_PATH, check=False)
    b = s.page.locator("#sr-tabs [data-tab=disagree]")
    s.step("scout reports: Data disagrees tab", lambda p: b.click(timeout=3000))
    s.note("scout reports: disagree caption", None if "Sign but rated under" in s.page.inner_text("#sr-cap")
           else s.page.inner_text("#sr-cap"))
    s.note("scout reports: filters hidden on that tab", None if s.page.locator("#sr-filters").is_hidden() else "filters shown")
    s.step("scout reports: Scout activity tab", lambda p: s.page.locator("#sr-tabs [data-tab=activity]").click(timeout=3000))
    s.note("scout reports: activity table", None if "Reports" in s.page.inner_text("#sr-thead") else s.page.inner_text("#sr-thead"))
    s.step("scout reports: back to Data disagrees", lambda p: p.go_back())
    s.note("scout reports: back restores the tab", None if "tab=disagree" in s.page.url else s.page.url)


def scout_list_height(s, w):
    """Owner 2026-11-23: no report open, the list reaches the bottom of the screen; a report open,
    the list is about 40% of the screen with the report below it in view; closing it fills the
    screen again."""
    s.page.set_viewport_size({"width": 1440, "height": 900})
    s.goto(SR_PATH, check=False)
    rows = _sr_rows(s)
    if not rows.count():
        return s.note("scout reports: list height", skipped="no reports")
    s.page.wait_for_timeout(300)
    geo = lambda: s.page.evaluate("""() => { const t = document.getElementById('sr-tw').getBoundingClientRect();
        const d = document.querySelector('#sr-detail .sr-report');
        return {bottom: t.bottom + scrollY, h: t.height, vh: innerHeight, scrollH: document.getElementById('sr-tw').scrollHeight,
                rep: d ? d.getBoundingClientRect().top : null}; }""")
    g = geo()
    full = g["scrollH"] <= g["h"] + 1                     # a short list ends where its rows end
    s.note("scout reports: list reaches the bottom of the screen",
           None if full or g["vh"] - 40 <= g["bottom"] <= g["vh"] + 2 else str(g))
    s.step("scout reports: open a report (height)", lambda p: rows.nth(min(5, rows.count() - 1)).locator("td").nth(0).click(timeout=3000))
    try:
        s.page.locator("#sr-detail .sr-report").wait_for(timeout=4000)
    except Exception:
        return s.note("scout reports: list shrinks", "no report card")
    s.page.wait_for_timeout(700)                          # smooth scroll + height transition
    g = geo()
    s.note("scout reports: list about 40% of the screen with a report open",
           None if abs(g["h"] - 0.4 * g["vh"]) <= 30 or (full and g["h"] < 0.4 * g["vh"]) else str(g))
    s.note("scout reports: report in view below the list",
           None if g["rep"] is not None and 0 < g["rep"] < g["vh"] - 60 else str(g))
    me = s.page.evaluate("""() => { const tr = document.querySelector('#sr-body tr.me'), tw = document.getElementById('sr-tw');
        if (!tr) return false; const a = tr.getBoundingClientRect(), b = tw.getBoundingClientRect();
        return a.top >= b.top - 1 && a.bottom <= b.bottom + 1; }""")
    s.note("scout reports: the clicked row stays visible", None if me else "scrolled out of the list")
    s.shot("report_open_list", 1440)
    s.step("scout reports: close the report", lambda p: p.locator("[data-action=close-report]").click(timeout=3000))
    s.page.evaluate("() => scrollTo(0, 0)")
    s.page.wait_for_timeout(400)
    g = geo()
    s.note("scout reports: list fills the screen again after closing",
           None if full or g["vh"] - 40 <= g["bottom"] <= g["vh"] + 2 else str(g))
    s.page.set_viewport_size({"width": w, "height": 900})


def scout_open_report(s, w):
    """A row opens the full report below the table; it is in the URL; a fresh load reopens it;
    nothing overflows at any width."""
    s.goto(SR_PATH, check=False)
    row = _sr_rows(s).first
    s.step("scout reports: open a report", lambda p: row.locator("td").nth(0).click(timeout=3000))
    try:
        s.page.locator("#sr-detail .sr-report").wait_for(timeout=3000)
    except Exception:
        return s.note("scout reports: report card shown", "no report card")
    s.note("scout reports: open report in the URL", None if "open=" in s.page.url else s.page.url)
    body = s.page.inner_text("#sr-detail")
    s.note("scout reports: report card has a way on", None if ("Open card" in body or "Not in our data" in body
                                                                or "no card to open" in body) else body[:120])
    url = s.page.url
    for width in (1280, 1440, 1920):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.goto(urlparse(url).path + "?" + urlparse(url).query, check=True, desc=f"scout reports: open report @{width}")
        try:                     # the report opens once its JSON has arrived
            s.page.locator("#sr-detail .sr-report").first.wait_for(state="attached", timeout=3000)
        except Exception:
            pass
        s.shot("report_open", width, full=True)
        s.note(f"scout reports: report reopens from the URL @{width}",
               None if s.page.locator("#sr-detail .sr-report").count() else "not reopened")
    s.page.set_viewport_size({"width": w, "height": 900})
    close = s.page.locator("[data-action=close-report]")
    if close.count():
        s.step("scout reports: close the report", lambda p: close.click(timeout=3000))
        s.note("scout reports: closed", None if not s.page.locator("#sr-detail .sr-report").count() else "still shown")


def scout_name_opens_card(s, w):
    s.goto(SR_PATH + "?verdict=Sign", check=False)
    link = s.page.locator("#sr-body a.plink").first
    if not link.count():
        return s.note("scout reports: name link", skipped="no linked player")
    _go_card(s, "scout reports: a name opens his card with a way back", lambda: link.click(timeout=3000))
    s.note("scout reports: back link returns to Scout reports",
           None if "back=%2Fscout-reports%3Fverdict%3DSign" in s.page.url else s.page.url)
    back = s.page.locator("#back")
    try:
        s.page.wait_for_function("() => document.querySelector('#back')?.getAttribute('href')?.startsWith('/scout')", timeout=4000)
        s.step("scout reports: card ← Back", lambda p: back.click(timeout=3000), expect_nav=True)
    except Exception as e:
        return s.note("scout reports: card ← Back", f"back link not set: {str(e)[:80]}")
    s.note("scout reports: ← Back keeps the filter",
           None if urlparse(s.page.url).path == SR_PATH and "verdict=Sign" in s.page.url else s.page.url)


def scout_sort(s, w):
    """Joe 2026-12-04: Submitted (newest first by default) and Match date columns, Squad role."""
    s.goto(SR_PATH, check=False)
    heads = [h.replace("ⓘ", "").strip() for h in s.page.locator("#sr-thead th").all_inner_texts()]
    s.note("scout reports: Submitted, Match date, Squad role columns",
           None if heads[:2] == ["Submitted", "Match date"] and "Squad role" in heads else str(heads[:8]))
    subs = [t for t in s.page.locator("#sr-body tr td:first-child").all_inner_texts()[:30] if t != "—"]
    s.note("scout reports: newest submitted first", None if subs == sorted(subs, reverse=True) else str(subs[:6]))
    b = s.page.locator('#sr-thead [data-sort="Match date"]')
    s.step("scout reports: sort by Match date", lambda p: b.click(timeout=3000))
    first = s.page.locator("#sr-body tr td:nth-child(2)").first.inner_text()
    s.step("scout reports: sort by Match date (descending)", lambda p: s.page.locator('#sr-thead [data-sort="Match date"]').click(timeout=3000))
    first_d = s.page.locator("#sr-body tr td:nth-child(2)").first.inner_text()
    s.note("scout reports: sort flips", None if first <= first_d else f"{first} / {first_d}")
    s.note("scout reports: sort in the URL", None if "sort=Match" in s.page.url and "dir=desc" in s.page.url else s.page.url)


# -- Watchlist --------------------------------------------------------------------------------
WL_PATH = "/watchlist"


def _wl_rows(s):
    return s.page.locator("#wl-groups tr.wr")


def _wl_ready(s):
    """The list (or its empty line) has drawn."""
    try:
        s.page.locator("#wl-groups tr.wr, #wl-empty:not([hidden])").first.wait_for(timeout=8000)
        return _wl_rows(s).count() > 0
    except Exception:
        return False


def watchlist_first_view(s, w):
    """Owner 2026-11-23 redesign: four tiles, one list grouped by position, each group naming our
    best (League One) for reference, a clean row (no Market value, no Assessed), feed and News
    below the list."""
    s.goto(WL_PATH, check=True, desc="watchlist: first view")
    if not _wl_ready(s):
        return s.note("watchlist: rows", skipped="watchlist empty in this database")
    tiles = s.page.locator("#wl-tiles .tile .k").all_inner_texts()
    s.note("watchlist: four tiles", None if tiles == ["On the list", "Shortlisted", "In form (3+ Top in last 5)",
                                                      "New scout report (14 days)"] else str(tiles))
    heads = [h.replace("ⓘ", "").strip() for h in s.page.locator("#wl-groups table.wl-t").first.locator("th").all_inner_texts()]
    s.note("watchlist: columns", None if heads == ["Player", "Overall", "Last 5", "Stage", "Scout verdict",
                                                   "Next step", "Due"] else str(heads))
    body = s.page.inner_text("#v-watchlist")
    s.note("watchlist: no Market value, no assessment", None if "Market value" not in body
           and "Not yet assessed" not in body and "Assessed" not in body else "still shown")
    gh = s.page.locator(".wl-gh").all_inner_texts()
    s.note("watchlist: groups name our best (L1) for reference",
           None if gh and any("Our best:" in g and "L1" in g for g in gh) else str(gh[:3]))
    side = s.page.evaluate("""() => { const l = document.getElementById('wl-card').getBoundingClientRect(),
        f = document.querySelector('.wl-side').getBoundingClientRect(); return [l.bottom <= f.top + 1, l.width]; }""")
    s.note("watchlist: What changed and News below the list, list full width", None if side[0] else str(side))
    s.shot("first_view", w, full=True)


def watchlist_filters(s, w):
    """Stage, Position, Owner and search narrow the list and go into the URL."""
    s.goto(WL_PATH, check=False)
    if not _wl_ready(s):
        return s.note("watchlist: filters", skipped="watchlist empty")
    n = _wl_rows(s).count()
    pos = s.page.locator("#f-pos option").nth(1).get_attribute("value")
    s.step("watchlist: Position filter", lambda p: p.select_option("#f-pos", pos, timeout=3000))
    s.note("watchlist: position in the URL", None if "pos=" in s.page.url else s.page.url)
    s.note("watchlist: one group shown", None if s.page.locator(".wl-gh").count() == 1 else str(s.page.locator(".wl-gh").count()))
    s.step("watchlist: Position all", lambda p: p.select_option("#f-pos", "", timeout=3000))
    first = _wl_rows(s).first.locator("b").first.inner_text()
    s.step("watchlist: search", lambda p: p.fill("#f-q", first[:5]))
    s.page.wait_for_timeout(200)
    s.note("watchlist: search narrows", None if 0 < _wl_rows(s).count() <= n else str(_wl_rows(s).count()))
    s.step("watchlist: clear search", lambda p: p.fill("#f-q", ""))
    s.step("watchlist: Owner Unassigned", lambda p: p.select_option("#f-owner", "none", timeout=3000))
    s.note("watchlist: owner in the URL", None if "owner=none" in s.page.url else s.page.url)
    s.step("watchlist: Owner anyone", lambda p: p.select_option("#f-owner", "", timeout=3000))


def watchlist_editor(s, w):
    """A row opens its details inline (owner, next step, due, notes); in the URL; a fresh load
    reopens it. Writes only with --allow-writes, and they are put back."""
    s.goto(WL_PATH, check=False)
    if not _wl_ready(s):
        return s.note("watchlist: details", skipped="watchlist empty")
    s.step("watchlist: open a row", lambda p: _wl_rows(s).first.locator("td").nth(1).click(timeout=3000))
    det = s.page.locator("tr.wl-det")
    s.note("watchlist: details open in the row", None if det.count() == 1 and det.is_visible() else "not shown")
    s.note("watchlist: open row in the URL", None if "open=" in s.page.url else s.page.url)
    s.note("watchlist: details have owner, next step, due and notes",
           None if all(det.locator(f'[data-field="{f}"]').count() for f in ("owner", "next_step", "due", "note"))
           else "a field is missing")
    s.note("watchlist: no drop reason unless Dropped",
           None if not det.locator('[data-field="drop_reason"]').count() else "shown")
    url = s.page.url
    s.goto(urlparse(url).path + "?" + urlparse(url).query, check=True, desc="watchlist: details from the URL")
    _wl_ready(s)
    s.note("watchlist: details reopen from the URL", None if s.page.locator("tr.wl-det").count() == 1 else "not reopened")
    s.shot("details", w, full=True)
    if not s.allow_writes:
        return s.note("watchlist: save", skipped="write control (use --allow-writes)")
    box = s.page.locator('tr.wl-det [data-field="next_step"]')
    before = box.input_value()
    box.fill("webcheck step"); box.press("Tab")
    s.page.wait_for_timeout(800)
    s.note("watchlist: next step saved and shown", None if "webcheck step" in s.page.inner_text("#wl-groups") else "not shown")
    box = s.page.locator('tr.wl-det [data-field="next_step"]')
    box.fill(before); box.press("Tab")
    s.page.wait_for_timeout(800)


def watchlist_suggestions(s, w):
    """"Suggested from scout reports": last 30 days by default, "All" in the URL; Add / Dismiss
    buttons (writes only with --allow-writes)."""
    s.goto(WL_PATH, check=False)
    _wl_ready(s)
    box = s.page.locator("#wl-sugg")
    if box.is_hidden():
        return s.note("watchlist: suggestions", skipped="no suggestions in this database")
    s.note("watchlist: suggestion rows have Add and Dismiss",
           None if s.page.locator("#wl-sugg-body [data-add]").count() == s.page.locator("#wl-sugg-body [data-dismiss]").count()
           else "buttons missing")
    s.step("watchlist: suggestions All", lambda p: p.locator('#wl-sugg-win [data-win="all"]').click(timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("watchlist: All in the URL", None if "sugg=all" in s.page.url else s.page.url)
    s.shot("suggestions_all", w)


def watchlist_name_opens_card(s, w):
    s.goto(WL_PATH, check=False)
    if not _wl_ready(s):
        return s.note("watchlist: name link", skipped="watchlist empty")
    link = s.page.locator("#wl-groups a.plink").first
    if not link.count():
        return s.note("watchlist: name link", skipped="no openable card")
    _go_card(s, "watchlist: a name opens his card with a way back", lambda: link.click(timeout=3000))
    try:
        s.page.wait_for_function("() => document.querySelector('#back')?.getAttribute('href')?.startsWith('/watchlist')", timeout=4000)
        s.step("watchlist: card ← Back", lambda p: s.page.locator("#back").click(timeout=3000), expect_nav=True)
    except Exception as e:
        return s.note("watchlist: card ← Back", f"back link not set: {str(e)[:80]}")
    s.note("watchlist: ← Back returns", None if urlparse(s.page.url).path == WL_PATH else s.page.url)


def watchlist_download(s, w):
    s.goto(WL_PATH, check=False)
    if not _wl_ready(s):
        return s.note("watchlist: CSV", skipped="watchlist empty")
    href = s.page.locator("#wl-dl").get_attribute("href") or ""
    got = s.page.evaluate("(h) => fetch(h).then(r => r.text().then(t => [r.status, t.split('\\n')[0]]))", href)
    s.note("watchlist: CSV downloads with today's header",
           None if got[0] == 200 and got[1].startswith("Player,Club,League,Position,Age,Overall,Last 5,Stage,Scout verdict")
           and "Market value" not in got[1] else str(got))


# -- Physical ---------------------------------------------------------------------------------
PH_PATH = "/physical"


def _ph_ready(s):
    try:
        s.page.locator("#ph-main:not([hidden]), #ph-empty:not([hidden])").first.wait_for(timeout=6000)
        return s.page.locator("#ph-main:not([hidden])").count() > 0
    except Exception:
        return False


def _ph_rows(s):
    return s.page.locator("#ld-body tr:not(.sec)")


def physical_exercise_controls(s, w):
    """The generic exerciser over every control except the player links (each leaves for the
    card, which has its own entry; the hand-off is physical_name_opens_card)."""
    g = s.exercise.__globals__
    orig = g["sample_controls"]
    g["sample_controls"] = lambda cs, **kw: orig([c for c in cs if c["kind"] not in ("row", "link")], **kw)
    try:
        s.exercise(PH_PATH)
    finally:
        g["sample_controls"] = orig


def reference_rating(s, w):
    """What goes into each rating: a position button redraws in place and goes in the URL; the
    Excel download answers."""
    s.page.wait_for_selector("#rr-table tbody tr", timeout=5000)
    s.note("rating reference: metrics listed", None if s.page.locator("#rr-table tbody tr").count() > 8 else "few rows")
    s.step("rating reference: Winger", lambda p: s.page.locator("#rr-pos button[data-p='Winger']").click(timeout=3000))
    s.page.wait_for_timeout(300)
    s.note("rating reference: position in the URL", None if "position=Winger" in s.page.url else s.page.url)
    s.note("rating reference: archetype columns", None if "Direct & 1v1" in s.page.inner_text("#rr-table") else "no archetype column")
    r = s.page.request.get(s.base + "/api/rating-reference.xlsx")
    s.note("rating reference: Excel download", None if r.status == 200 and len(r.body()) > 1000 else f"HTTP {r.status}")


def reference_styles(s, w):
    """How playing styles work: steps, labels, a position switch, the worked example."""
    s.page.wait_for_selector("#ps-table tbody tr", timeout=5000)
    s.note("playing styles: three steps", None if s.page.locator(".ps-step").count() == 3 else "steps missing")
    s.note("playing styles: worked example (Winger)", None if s.page.locator("#ps-ex tbody tr").count() >= 1 else "no example")
    s.step("playing styles: Centre Back", lambda p: s.page.locator("#ps-group button[data-g='Centre Back']").click(timeout=3000))
    s.page.wait_for_timeout(300)
    s.note("playing styles: group in the URL", None if "group=Centre" in s.page.url else s.page.url)


def reference_glossary(s, w):
    """Glossary: search narrows (in the URL), a group tab switches, nothing matches -> a note."""
    s.page.wait_for_selector(".gl-row", timeout=5000)
    before = s.page.locator(".gl-row").count()
    s.step("glossary: search 'sprint'", lambda p: s.page.locator("#gl-q").fill("sprint", timeout=3000))
    s.note("glossary: search narrows", None if 0 < s.page.locator(".gl-row").count() < before else "no change")
    s.note("glossary: search in the URL", None if "q=sprint" in s.page.url else s.page.url)
    s.step("glossary: clear", lambda p: s.page.locator("#gl-q").fill("", timeout=3000))
    tab = s.page.locator("#gl-tabs [data-g='Physical']")
    s.step("glossary: Physical tab", lambda p: tab.click(timeout=3000))
    s.note("glossary: Physical entries", None if "SkillCorner" in s.page.inner_text("#gl-list") else "not switched")
    s.step("glossary: search nothing", lambda p: s.page.locator("#gl-q").fill("zzzzqq", timeout=3000))
    s.note("glossary: empty note", None if "No metric matches" in s.page.inner_text("#gl-list") else "no note")


def club_vs_league(s, w):
    """Club vs League One (owner's redesign 2026-11-10): Top 6 + our row, Big picture in two
    columns, gap map (one line per position, a click opens its detail, shortfall columns aligned),
    percentiles as plain numbers, and the remembered Leagues picker."""
    s.page.evaluate("() => { try { localStorage.removeItem('lofc.cvl.leagues'); } catch (e) {} }")
    s.page.reload()
    s.page.wait_for_selector("#cv-gap-t tr.pos", timeout=8000)
    s.shot("top", w)
    top = s.page.locator("#cv-top6-t tbody tr:not(.us)").count()
    us = s.page.locator("#cv-top6-t tbody tr.us")
    s.note("club vs league: top 6 + our row", None if us.count() == 1 and top + 1 in (6, 7) else f"{top} clubs, {us.count()} our rows")
    if us.count():
        chips = us.locator(".chip").all_inner_texts()
        s.note("club vs league: our row has 3 ratings", None if len(chips) == 3 and all(re.match(r"^\d\.\d\d$", c) for c in chips) else str(chips))
    gap = s.page.evaluate("""() => { const c = document.querySelector('#cv-top6'), t = document.querySelector('#cv-top6-t');
      return c.getBoundingClientRect().bottom - t.getBoundingClientRect().bottom; }""")
    s.note("club vs league: Top 6 card ends at its table", None if gap < 48 else f"{gap:.0f}px empty below the table")
    s.note("club vs league: how-it-works closed", None if not s.page.locator("#cv-how").evaluate("d => d.open") else "open")
    bp = s.page.locator("#cv-big-l, #cv-big-r").count()
    side = s.page.evaluate("() => { const l = document.querySelector('#cv-big-l').getBoundingClientRect(), r = document.querySelector('#cv-big-r').getBoundingClientRect(); return Math.abs(l.top - r.top) < 2 && r.left > l.right; }")
    s.note("club vs league: Big picture in two columns", None if bp == 2 and side else "not side by side")
    ranks = s.page.locator("#cv-big .cv-rk").all_inner_texts()
    s.note("club vs league: ranks are ordinals only", None if ranks and all(re.match(r"^\d+(st|nd|rd|th)$", r) for r in ranks) else str(ranks[:5]))
    s.note("club vs league: six positions", None if s.page.locator("#cv-gap-t tr.pos").count() == 6 else "not 6")
    vis = s.page.locator("#cv-gap-t tr.cv-det:not([hidden])")
    first = s.page.locator("#cv-gap-t tr.pos").first.get_attribute("data-g")
    s.note("club vs league: first gap row open by default", None if vis.count() == 1 and vis.first.get_attribute("data-d") == first else f"{vis.count()} open")
    over = s.page.evaluate("() => { const c = document.querySelector('#cv-gap'); return c.scrollWidth - c.clientWidth; }")
    s.note("club vs league: gap map has no sideways scroll", None if over <= 1 else f"{over}px wider than its card")
    gtext = s.page.inner_text("#cv-gap-t")
    s.note("club vs league: gap map percentiles are plain numbers", None if not re.search(r"\b\d+(st|nd|rd|th)\b", gtext) else "ordinal found")
    if first != "Full Back":
        s.step("club vs league: close the first gap row", lambda p: s.page.locator(f"#cv-gap-t tr.pos[data-g='{first}']").click(timeout=3000))
    fb = s.page.locator("#cv-gap-t tr.pos[data-g='Full Back']")
    if fb.count():
        if first != "Full Back":
            s.step("club vs league: open Full Back", lambda p: fb.click(timeout=3000))
        det = s.page.locator("#cv-gap-t tr.cv-det[data-d='Full Back']")
        s.note("club vs league: Full Back detail open", None if det.is_visible() else "closed")
        # owner 2026-11-10: opening a gap row also switches "Players who could close the gap"
        s.page.wait_for_timeout(1500)
        pos = s.page.eval_on_selector("#cv-group", "e => e.value")
        s.note("club vs league: a gap-row click switches the recommendations", None if pos == "Full Back" else pos)
        s.note("club vs league: detail stays open after the switch", None if det.is_visible() else "closed")
        if s.page.locator("#cv-gap-t tr.pos[data-g='Midfield']").count():
            s.step("club vs league: open Midfield", lambda p: s.page.locator("#cv-gap-t tr.pos[data-g='Midfield']").click(timeout=3000))
            s.page.wait_for_timeout(1500)
            pos = s.page.eval_on_selector("#cv-group", "e => e.value")
            s.note("club vs league: recommendations follow the opened row", None if pos == "Midfield" else pos)
        # the summary row's Ours/Top 6/Behind columns line up with "Every shortfall" below
        al = s.page.evaluate("""() => {
          const a = [...document.querySelectorAll("#cv-gap-t tr.pos[data-g='Full Back'] .cv-sfl > span")].slice(0, 4),
                b = [...document.querySelectorAll("#cv-gap-t tr.cv-det[data-d='Full Back'] .cv-sfd > span")].slice(0, 4),
                h = [...document.querySelectorAll("#cv-gap-t thead .cv-sfh > span")];
          if (a.length < 4 || b.length < 4) return 'missing';
          const bad = [1, 2, 3].filter(i => Math.abs(a[i].getBoundingClientRect().right - b[i].getBoundingClientRect().right) > 0.5
                                         || Math.abs(a[i].getBoundingClientRect().right - h[i].getBoundingClientRect().right) > 0.5);
          return bad.length ? 'columns ' + bad.join(',') + ' off' : ''; }""")
        s.note("club vs league: shortfall columns aligned", al or None)
        same = s.page.evaluate("""() => {
          const pick = sel => { const s = [...document.querySelectorAll(sel)], o = {};
            for (let i = 0; i + 3 < s.length; i += 4) o[s[i].innerText] = s[i + 3].innerText; return o; };
          const top = pick("#cv-gap-t tr.pos[data-g='Full Back'] .cv-sfl > span"),
                all = pick("#cv-gap-t tr.cv-det[data-d='Full Back'] .cv-sfd > span:not(.h)");
          return Object.keys(top).filter(k => k in all && all[k] !== top[k]).join(', '); }""")
        s.note("club vs league: one Behind figure", None if not same else f"differ: {same}")
        cut = s.page.evaluate("""() => [...document.querySelectorAll("#cv-gap-t tr.cv-det[data-d='Full Back'] td, #cv-gap-t tr.cv-det[data-d='Full Back'] span")]
          .filter(e => e.scrollWidth > e.clientWidth + 1).length""")
        s.note("club vs league: nothing cut off in the detail", None if not cut else f"{cut} clipped")
        fb.scroll_into_view_if_needed()
        s.page.evaluate("() => document.querySelector(\"#cv-gap-t tr.pos[data-g='Full Back']\").scrollIntoView({block: 'start'}); window.scrollBy(0, -130)")
        s.shot("gap_fullback", w)
    s.step("club vs league: pick Centre Back", lambda p: s.page.select_option("#cv-group", "Centre Back", timeout=3000))
    s.page.wait_for_timeout(400)
    s.note("club vs league: position in the URL", None if "group=Centre" in s.page.url else s.page.url)
    rows = s.page.locator("#cv-rec-t tbody tr")
    cnt = re.match(r"^(\d+) ", s.page.inner_text("#cv-count"))
    s.note("club vs league: every player listed (no cap)", None if cnt and rows.count() == int(cnt.group(1)) > 0 else f"{rows.count()} rows / {s.page.inner_text('#cv-count')}")
    # Leagues picker: default three, a checklist of every league, remembered on this computer
    btn = s.page.locator("#cv-leagues")
    s.note("club vs league: default leagues", None if btn.inner_text().startswith("3 selected: League One, Championship, League Two") else btn.inner_text())
    s.note("club vs league: one tab per selected league", None if s.page.locator("#cv-tabs button[data-l]").count() == 3 else "not 3 tabs")
    cap = s.page.inner_text("#cv-count")
    s.note("club vs league: caption names the league", None if re.match(r"^\d+ centre backs above .+ · ranked within League One$", cap) else cap)
    # owner 2026-11-16: no own-league line on League One; minutes beside our player and the bar players
    lvl = s.page.inner_text("#cv-level")
    s.note("club vs league: level strip shows our player's minutes", None if re.search(r"· [\d,]+ min", lvl) else lvl)
    det = s.page.inner_text("#cv-gap-t tr.cv-det:not([hidden])") if s.page.locator("#cv-gap-t tr.cv-det:not([hidden])").count() else ""
    s.note("club vs league: top-6 bar players show minutes", None if re.search(r"\d\.\d\d\s+[\d,]+ min", det) else det[:200])
    lows = s.page.evaluate("""() => [...document.querySelectorAll('#cv-level .cv-min, #cv-gap-t .cv-min')].filter(e => {
        const m = +e.textContent.replace(/[^\\d]/g, ''), low = !!(e.nextElementSibling && e.nextElementSibling.classList.contains('cv-low'));
        return (m < 900) !== low; }).length""")
    s.note("club vs league: low-minutes marker exactly under 900", None if not lows else f"{lows} wrong")
    hh = s.page.evaluate("() => [document.querySelector('#cv-leagues'), document.querySelector('#cv-contract')].map(e => { const r = e.getBoundingClientRect(); return [r.top, r.bottom]; })")
    s.note("club vs league: Leagues lines up with the other filters", None if abs(hh[0][0] - hh[1][0]) <= 2 and abs(hh[0][1] - hh[1][1]) <= 2 else str(hh))
    s.step("club vs league: open Leagues", lambda p: btn.click(timeout=3000))
    boxes = s.page.locator("#cv-lp-menu input[type=checkbox]")
    s.note("club vs league: every league in the checklist", None if boxes.count() >= 3 else f"{boxes.count()} leagues")
    s.page.evaluate("() => window.scrollTo(0, document.querySelector('#cv-rec').getBoundingClientRect().top + scrollY - 10)")
    s.shot("leagues_open", w)
    if boxes.count() > 3:
        extra = boxes.nth(3)
        s.step("club vs league: add a fourth league", lambda p: extra.check(timeout=3000))
        s.note("club vs league: four tabs", None if s.page.locator("#cv-tabs button[data-l]").count() == 4 else "not 4")
        s.page.keyboard.press("Escape")
        s.page.reload(); s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=8000)
        s.note("club vs league: selection remembered", None if s.page.locator("#cv-tabs button[data-l]").count() == 4 else "forgotten")
        s.step("club vs league: open Leagues again", lambda p: s.page.locator("#cv-leagues").click(timeout=3000))
        s.step("club vs league: remove it", lambda p: s.page.locator("#cv-lp-menu input[type=checkbox]").nth(3).uncheck(timeout=3000))
        s.page.keyboard.press("Escape")
        s.note("club vs league: back to three tabs", None if s.page.locator("#cv-tabs button[data-l]").count() == 3 else "not 3")
    tab = s.page.locator("#cv-tabs button[data-l]").nth(1)
    if tab.count():
        s.step("club vs league: second league tab", lambda p: tab.click(timeout=3000))
        s.note("club vs league: active league in the URL", None if f"league={tab.get_attribute('data-l')}" in s.page.url else s.page.url)
        s.note("club vs league: active tab bold + underlined", None if tab.evaluate("b => b.classList.contains('on') && getComputedStyle(b).fontWeight >= 600") else "not marked")
        s.note("club vs league: no own-league line (raw values on every tab)",
               None if not s.page.locator("#cv-own").count() else "still there")
        # owner 2026-11-20 (decision A): other leagues have no "vs our best", no Top-6 badge,
        # and are ranked by Gap closed
        heads_o = s.page.locator("#cv-rec-t th.cv-sort").all_inner_texts()
        s.note("club vs league: no 'vs our best' on another league's tab",
               None if not any(h.startswith("vs ") for h in heads_o) else str(heads_o))
        s.note("club vs league: no Top-6 badge on another league's tab",
               None if not s.page.locator("#cv-rec-t tbody tr .cv-t6").count() else "badges shown")
        gi = s.page.evaluate("() => [...document.querySelectorAll('#cv-rec-t thead th')].findIndex(t => t.innerText.trim().startsWith('Gap closed')) + 1")
        if gi:
            gc = [int(re.sub(r"\D", "", v)) for v in
                  s.page.locator(f"#cv-rec-t tbody tr td:nth-child({gi})").all_inner_texts() if re.search(r"\d", v)]
            s.note("club vs league: another league's tab ranked by Gap closed",
                   None if gc and gc == sorted(gc, reverse=True) else str(gc[:8]))
        first = s.page.locator("#cv-tabs button[data-l]").nth(0)
        s.step("club vs league: back to the League One tab", lambda p: first.click(timeout=3000))
        s.page.wait_for_timeout(300)
    s.step("club vs league: strong on 2+ weaknesses", lambda p: s.page.locator("#cv-strong").click(timeout=3000))
    s.page.wait_for_timeout(300)
    s.note("club vs league: strong filter in the URL", None if "strong=1" in s.page.url else s.page.url)
    s.step("club vs league: strong off", lambda p: s.page.locator("#cv-strong").click(timeout=3000))
    # owner 2026-11-09: three weakness columns (sortable), "vs our best", Top-6 level only
    heads = s.page.locator("#cv-rec-t th.cv-sort")
    nw = s.page.locator("#cv-rec-t th[data-sort^='w']").count()
    s.note("club vs league: every heading sortable (owner 2026-11-13)",
           None if heads.count() == 9 + nw else f"{heads.count()} sortable headings, {nw} metric columns")
    s.note("club vs league: no tag column", None if "Strong where we are weak" not in s.page.inner_text("#cv-rec-t") else "old column")
    col = s.page.locator("#cv-rec-t th[data-sort='w0']")
    if col.count():
        s.step("club vs league: sort by first weakness", lambda p: col.click(timeout=3000))
        idx = s.page.evaluate("() => [...document.querySelectorAll('#cv-rec-t thead th')].findIndex(t => t.dataset.sort === 'w0') + 1")
        vals = s.page.locator(f"#cv-rec-t tbody tr td:nth-child({idx})").all_inner_texts()
        s.note("club vs league: weakness columns are plain numbers", None if all(re.match(r"^(\d+|—)$", v.strip()) for v in vals) else str(vals[:5]))
        nums = [int(re.sub(r"\D", "", v)) for v in vals if re.search(r"\d", v)]
        s.note("club vs league: weakness sort is best first", None if nums == sorted(nums, reverse=True) else str(nums))
        s.note("club vs league: sort in the URL", None if "sort=w0" in s.page.url else s.page.url)
        s.step("club vs league: back to Overall", lambda p: s.page.locator("#cv-rec-t th[data-sort='ov']").click(timeout=3000))
    s.step("club vs league: Top-6 level only", lambda p: s.page.locator("#cv-top6only").click(timeout=3000))
    s.page.wait_for_timeout(300)
    s.note("club vs league: top6 filter in the URL", None if "top6=1" in s.page.url else s.page.url)
    rows = s.page.locator("#cv-rec-t tbody tr")
    badges = s.page.locator("#cv-rec-t tbody tr .cv-t6")
    s.note("club vs league: Top-6 level only keeps badged players", None if rows.count() == badges.count() else f"{rows.count()} rows, {badges.count()} badges")
    s.step("club vs league: Top-6 level off", lambda p: s.page.locator("#cv-top6only").click(timeout=3000))
    s.shot("weakness_columns", w)
    # owner 2026-11-10: a player opened from "Players who could close the gap" comes back to
    # this section with every filter still set (contract, "Strong on 2+", league, ...)
    s.step("club vs league: set a contract filter", lambda p: s.page.select_option("#cv-contract", index=1))
    s.page.wait_for_timeout(1200)
    s.step("club vs league: Strong on 2+ on", lambda p: s.page.locator("#cv-strong").click(timeout=3000))
    s.page.wait_for_timeout(1200)
    before = s.page.url
    names = s.page.locator("#cv-rec-t a.pname")
    if names.count() == 0:
        return s.note("club vs league: back from a player", skipped="no players under these filters")
    _go_card(s, "club vs league: open a player by name", lambda: names.first.click(timeout=3000))
    s.page.wait_for_selector("#back", timeout=8000)
    s.note("club vs league: player page names the way back",
           None if s.page.inner_text("#back").strip() == "← Back to Club vs League One" else s.page.inner_text("#back"))
    s.goto(s.page.locator("#back").get_attribute("href"), check=True, desc="club vs league: back from the player")
    s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=8000)
    s.page.wait_for_timeout(800)
    s.note("club vs league: filters kept after coming back",
           None if ("contract=" in s.page.url and "strong=1" in s.page.url) else f"{before} -> {s.page.url}")
    s.note("club vs league: lands on the players section", None if s.page.evaluate(
        "() => { const r = document.getElementById('cv-rec').getBoundingClientRect(); return r.top < innerHeight && r.bottom > 0; }") else "not scrolled to it")


def _cv_gc(s):
    """The Gap closed cells of the shown list: ints, or None for "—"."""
    vals = [v.strip().rstrip("%") for v in s.page.locator("#cv-rec-t tbody td.cv-gc").all_inner_texts()]
    return vals, [None if v == "—" else int(v) for v in vals if re.fullmatch(r"\d+|—", v)]


def _cv_cols(s):
    return [t.replace("▼", "").replace("▲", "").strip()
            for t in s.page.locator("#cv-rec-t th[data-sort^='w']").all_inner_texts()]


def club_vs_league_gap_closed(s, w):
    """Owner 2026-11-13: the Gap closed column (0-100 or —), Rank by Gap closed, the Metric
    columns picker (add / remove / reset, kept in the URL) and the way back from a player."""
    s.page.evaluate("() => { try { localStorage.removeItem('lofc.cvl.leagues'); } catch (e) {} }")
    s.goto("/club-vs-league?group=Full%20Back", check=True, desc="club vs league: Full Back")
    s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=15000)
    th = s.page.locator("#cv-rec-t th[data-sort='gc']")
    s.note("club vs league: Gap closed % column", None if th.count() == 1 and th.inner_text().replace("▼", "").replace("▲", "").strip() == "Gap closed %" else th.inner_text() if th.count() else "missing")
    order = s.page.evaluate("() => [...document.querySelectorAll('#cv-rec-t thead th')].map(t => t.dataset.sort ?? t.textContent.trim())")
    s.note("club vs league: Gap closed after vs our best", None if "gc" in order and order.index("gc") == order.index("vb") + 1 else str(order))
    tip = th.get_attribute("data-tip") or ""
    s.note("club vs league: Gap closed help", None if ("How much of our player's shortfall vs the top 6 he would make up, "
                                                      "measure by measure on raw values. 100% = all of it.") in tip else tip)
    cells = [v.strip() for v in s.page.locator("#cv-rec-t tbody td.cv-gc").all_inner_texts()]
    s.note("club vs league: Gap closed cells show %", None if cells and all(re.fullmatch(r"\d+%|—", v) for v in cells) else str(cells[:6]))
    raw, gc = _cv_gc(s)
    s.note("club vs league: Gap closed is 0-100 or —", None if raw and len(gc) == len(raw)
           and all(v is None or 0 <= v <= 100 for v in gc) else str(raw[:6]))
    s.step("club vs league: rank by Gap closed", lambda p: s.page.locator("#cv-rank button[data-r='gap']").click(timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("club vs league: rank in the URL", None if "rank=gap" in s.page.url else s.page.url)
    raw, gc = _cv_gc(s)
    nums = [v for v in gc if v is not None]
    tail_ok = all(v is None for v in gc[len(nums):])
    s.note("club vs league: ranked by Gap closed, highest first", None if nums == sorted(nums, reverse=True) and tail_ok else str(raw))
    s.note("club vs league: Rank by switch shows Gap closed", None if s.page.locator("#cv-rank button.on").inner_text() == "Gap closed" else "not marked")
    s.page.evaluate("() => window.scrollTo(0, document.querySelector('#cv-rec').getBoundingClientRect().top + scrollY - 10)")
    s.shot("gap_closed_ranked", w)
    # the metric columns picker
    before = _cv_cols(s)
    chips = s.page.locator("#cv-cols .fchip")
    s.note("club vs league: one chip per metric column", None if chips.count() == len(before) else f"{chips.count()} chips, {len(before)} columns")
    s.note("club vs league: reset hidden by default", None if s.page.locator("#cv-reset").is_hidden() else "shown")
    if s.page.locator("#cv-add option").count() < 2:
        return s.note("club vs league: metric picker", skipped="no metric to add")
    added = s.page.locator("#cv-add option").nth(1).inner_text().strip()
    s.step("club vs league: add a metric column", lambda p: s.page.select_option("#cv-add", index=1, timeout=3000))
    s.page.wait_for_timeout(800)
    after = _cv_cols(s)
    s.note("club vs league: added column shown", None if after == before + [added] else f"{before} -> {after}")
    s.note("club vs league: columns in the URL", None if "cols=" in s.page.url else s.page.url)
    s.note("club vs league: reset shown after a change", None if s.page.locator("#cv-reset").is_visible() else "hidden")
    raw, gc = _cv_gc(s)
    note = s.page.locator("#cv-cols-note")
    s.note("club vs league: Gap closed with chosen columns is 0-100 or —", None if raw and len(gc) == len(raw)
           and all(v is None or 0 <= v <= 100 for v in gc) and (any(v is not None for v in gc) or note.is_visible()) else str(raw[:6]))
    if before:
        s.step("club vs league: remove the first column", lambda p: s.page.locator("#cv-cols .fchip button").first.click(timeout=3000))
        s.page.wait_for_timeout(800)
        now = _cv_cols(s)
        s.note("club vs league: removed column gone", None if now == after[1:] else f"{after} -> {now}")
        s.note("club vs league: URL follows the columns", None if "cols=" in s.page.url else s.page.url)
    s.page.evaluate("() => window.scrollTo(0, document.querySelector('#cv-rec').getBoundingClientRect().top + scrollY - 10)")
    s.shot("metric_picker_changed", w)
    url = s.page.url
    names = s.page.locator("#cv-rec-t a.pname")
    if names.count():
        _go_card(s, "club vs league: open a player (chosen columns)", lambda: names.first.click(timeout=3000))
        s.page.wait_for_selector("#back", timeout=8000)
        s.goto(s.page.locator("#back").get_attribute("href"), check=True, desc="club vs league: back with chosen columns")
        s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=15000)
        s.page.wait_for_timeout(500)
        s.note("club vs league: columns and rank kept after coming back",
               None if ("cols=" in s.page.url and "rank=gap" in s.page.url and _cv_cols(s) == (after[1:] if before else after))
               else f"{url} -> {s.page.url}")
    s.step("club vs league: reset the columns", lambda p: s.page.locator("#cv-reset").click(timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("club vs league: reset restores our biggest shortfalls", None if _cv_cols(s) == before and "cols=" not in s.page.url
           else f"{_cv_cols(s)} / {s.page.url}")
    s.step("club vs league: rank by Overall", lambda p: s.page.locator("#cv-rank button[data-r='']").click(timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("club vs league: rank cleared", None if "rank=" not in s.page.url else s.page.url)


def _cv_over(s):
    """Elements in the gap map / players card wider than their box, and either card's sideways scroll."""
    return s.page.evaluate("""() => {
      const cards = ['#cv-gap', '#cv-rec'].map(q => document.querySelector(q));
      const wide = cards.filter(c => c.scrollWidth - c.clientWidth > 1).map(c => c.id);
      const cut = [...document.querySelectorAll('#cv-gap-t td, #cv-gap-t .cv-pick, #cv-gap-t .cv-back, #cv-level div, #cv-rec-t th')]
        .filter(e => e.offsetParent && e.scrollWidth > e.clientWidth + 1).map(e => e.innerText.trim().slice(0, 30));
      return wide.concat(cut).join(' | '); }""")


def club_vs_league_pick_player(s, w):
    """Owner 2026-11-13 (mock-up tab 4): in the open Full Back detail, pick our second rated full
    back -- vs in the URL, the gap, the level strip, the list caption and the "vs" heading all
    follow him; "Back to our best" restores; nothing overflows at 1280 / 1440."""
    s.page.evaluate("() => { try { localStorage.removeItem('lofc.cvl.leagues'); } catch (e) {} }")
    s.goto("/club-vs-league?group=Full%20Back", check=True, desc="club vs league: Full Back (pick a player)")
    s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=15000)
    fb = s.page.locator("#cv-gap-t tr.pos[data-g='Full Back']")
    det = s.page.locator("#cv-gap-t tr.cv-det[data-d='Full Back']")
    if not fb.count():
        return s.note("club vs league: pick a player", skipped="no Full Back row")
    if not det.is_visible():
        s.step("club vs league: open Full Back detail", lambda p: fb.click(timeout=3000))
    picks = det.locator("button.cv-pick")
    if picks.count() < 2:
        return s.note("club vs league: pick a player", skipped=f"{picks.count()} rated full backs")
    s.note("club vs league: our best marked and highlighted",
           None if picks.first.evaluate("b => b.classList.contains('on')") and "our best" in det.inner_text() else "not marked")
    gap0 = fb.locator(".cv-gapv").inner_text().strip()
    vs0 = s.page.locator("#cv-rec-t th[data-sort='vb']").inner_text()
    second = picks.nth(1)
    name, pid = second.inner_text().strip(), second.get_attribute("data-vs")
    s.step("club vs league: pick the second full back", lambda p: second.click(timeout=3000))
    s.page.wait_for_function(f"() => location.search.includes('vs={pid}') && document.querySelector('#cv-level').innerText.includes('Comparing')", timeout=15000)
    s.page.wait_for_timeout(400)
    s.note("club vs league: vs in the URL", None if f"vs={pid}" in s.page.url else s.page.url)
    fb = s.page.locator("#cv-gap-t tr.pos[data-g='Full Back']")
    det = s.page.locator("#cv-gap-t tr.cv-det[data-d='Full Back']")
    gap1 = fb.locator(".cv-gapv").inner_text().strip()
    s.note("club vs league: gap follows him", None if gap1 != gap0 else f"still {gap0}")
    s.note("club vs league: summary row names him", None if name in fb.locator(".cv-who").inner_text() else fb.inner_text())
    strip = s.page.inner_text("#cv-level")
    s.note("club vs league: strip says Comparing <him>", None if "Comparing" in strip and name in strip and gap1.replace("−", "") in strip else strip)
    s.note("club vs league: detail still open, him highlighted",
           None if det.is_visible() and det.locator("button.cv-pick.on").inner_text().strip() == name else "not")
    cap, sub = s.page.inner_text("#cv-count"), s.page.inner_text("#cv-rec-sub")
    s.note("club vs league: list caption names him", None if f"above {name} · ranked within " in cap and name in sub else f"{cap} / {sub}")
    vs1 = s.page.locator("#cv-rec-t th[data-sort='vb']")
    s.note("club vs league: vs heading changes", None if vs1.inner_text().startswith("vs him") and vs0.startswith("vs our best")
           and name in (vs1.get_attribute("data-tip") or "") else f"{vs0} -> {vs1.inner_text()}")
    ov = [float(v) for v in s.page.locator("#cv-rec-t tbody td:nth-child(6)").all_inner_texts() if re.fullmatch(r"\d\.\d\d", v.strip())]
    his = float(re.search(r"\d\.\d\d", strip).group(0))
    s.note("club vs league: every listed player above him", None if ov and all(v > his for v in ov) else f"{his}: {ov[:5]}")
    for width in (1280, 1440):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.page.wait_for_timeout(300)
        bad = _cv_over(s)
        s.note(f"club vs league: nothing overflowing with him picked @{width}", bad or None)
        s.page.evaluate("() => { document.querySelector(\"#cv-gap-t tr.pos[data-g='Full Back']\").scrollIntoView({block: 'start'}); window.scrollBy(0, -130); }")
        s.shot("pick_gap", width)
        s.page.evaluate("() => window.scrollTo(0, document.querySelector('#cv-rec').getBoundingClientRect().top + scrollY - 10)")
        s.shot("pick_list", width)
    s.page.set_viewport_size({"width": w, "height": 900})
    s.step("club vs league: Back to our best", lambda p: s.page.locator("#cv-gap-t button.cv-back").click(timeout=3000))
    s.page.wait_for_function("() => !location.search.includes('vs=') && !document.querySelector('#cv-level').innerText.includes('Comparing')", timeout=15000)
    s.page.wait_for_timeout(300)
    fb = s.page.locator("#cv-gap-t tr.pos[data-g='Full Back']")
    s.note("club vs league: back to our best restores", None if fb.locator(".cv-gapv").inner_text().strip() == gap0
           and s.page.locator("#cv-rec-t th[data-sort='vb']").inner_text().startswith("vs our best")
           and s.page.locator("#cv-gap-t button.cv-back").count() == 0 else s.page.url)
    # changing position drops vs
    s.goto(f"/club-vs-league?group=Full%20Back&vs={pid}", check=True, desc="club vs league: Full Back vs him")
    s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=15000)
    s.step("club vs league: change position", lambda p: s.page.select_option("#cv-group", "Centre Back", timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("club vs league: a new position drops vs", None if "vs=" not in s.page.url else s.page.url)


def club_vs_league_phase_and_example(s, w):
    """Owner 2026-11-13: Big picture's Physical section switches All phases / In possession / Out
    of possession (phase in the URL; top speed "—" in a split; ratings unchanged), and "How this
    is worked out" shows Gap closed as a live mini table for the selected position."""
    s.page.evaluate("() => { try { localStorage.removeItem('lofc.cvl.leagues'); } catch (e) {} }")
    s.goto("/club-vs-league?group=Full%20Back", check=True, desc="club vs league: Full Back (phase, example)")
    s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=15000)
    seg = s.page.locator("#cv-phase button")
    s.note("club vs league: phase switch on Physical", None if seg.all_inner_texts() == ["All phases", "In possession", "Out of possession"] else str(seg.all_inner_texts()))
    if seg.count() != 3:
        return
    s.note("club vs league: All phases by default", None if s.page.locator("#cv-phase button.on").inner_text() == "All phases" else "not")
    # [section, row text] for every Big picture row (section headings are upper-cased by CSS)
    grab = r"""() => { let sec = ''; return [...document.querySelectorAll('#cv-big-l tbody tr, #cv-big-r tbody tr')].flatMap(r => {
      if (r.classList.contains('sec')) { sec = r.firstElementChild.firstChild.textContent.trim(); return []; }
      return [[sec, r.innerText.replace(/\s+/g, ' ').trim()]]; }); }"""
    before = s.page.evaluate(grab)
    s.step("club vs league: In possession", lambda p: seg.nth(1).click(timeout=3000))
    s.page.wait_for_timeout(300)
    after = s.page.evaluate(grab)
    s.note("club vs league: phase in the URL", None if "phase=tip" in s.page.url else s.page.url)
    phys = lambda rows: [t for sec, t in rows if sec == "Physical"]
    rest = lambda rows: [(sec, t) for sec, t in rows if sec != "Physical"]
    s.note("club vs league: physical ranks change", None if phys(before) and phys(after) != phys(before) else str(phys(after)[:3]))
    s.note("club vs league: only the Physical section changes", None if rest(after) == rest(before) else "changed")
    after = phys(after)
    speed = [r for r in after if r.startswith(("Top speed", "Average match top speed"))]
    s.note("club vs league: top speed has no split", None if speed and all(r.endswith("— —") for r in speed) else str(speed))
    s.page.evaluate("() => document.querySelector('#cv-big').scrollIntoView({block: 'start'})")
    s.shot("big_in_possession", w)
    s.page.reload(); s.page.wait_for_selector("#cv-phase", timeout=15000)
    s.note("club vs league: phase kept on reload", None if s.page.locator("#cv-phase button.on").inner_text() == "In possession" else "lost")
    s.step("club vs league: Out of possession", lambda p: s.page.locator("#cv-phase button").nth(2).click(timeout=3000))
    s.page.wait_for_timeout(300)
    s.note("club vs league: out of possession", None if "phase=otip" in s.page.url and phys(s.page.evaluate(grab)) not in (after, phys(before)) else s.page.url)
    s.step("club vs league: All phases", lambda p: s.page.locator("#cv-phase button").nth(0).click(timeout=3000))
    s.page.wait_for_timeout(300)
    s.note("club vs league: back to all phases", None if "phase=" not in s.page.url and s.page.evaluate(grab) == before else s.page.url)
    # the live Gap closed mini table
    s.step("club vs league: open How this is worked out", lambda p: s.page.locator("#cv-how summary").click(timeout=3000))
    gc = s.page.locator("#cv-how-gc")
    fb = gc.inner_text()
    who = re.sub(r"\s*·.*$", "", s.page.locator("#cv-gap-t tr.pos[data-g='Full Back'] .cv-who").inner_text().split("\n")[0]).strip()
    heads = gc.locator("table.cv-gx th").all_inner_texts()
    want = ["Measure", f"Ours ({who.split()[-1]})", "Top 6", "Gap (Top 6 − Ours)", "Target − Ours", "Share closed"]
    s.note("club vs league: Full Back mini table", None if fb.startswith("Gap closed: how much of our player's shortfall a target would make up.")
           and len(heads) == 7 and [h for i, h in enumerate(heads) if i != 4] == want and heads[4].startswith("Target (")
           and 1 <= gc.locator("table.cv-gx tbody tr:not(.cv-gx-more)").count() <= 3
           and all(r.is_visible() for r in gc.locator("table.cv-gx tbody tr").all())
           and "weight in the Full Back rating and the size of its gap" in fb
           and "Why: it ranks players by how much they fix our weaknesses" in fb else fb[:300])
    # the % is the list's figure for the active tab's first player by Gap closed
    pct = re.search(r"= (\d+)%", fb)
    best = max([v for v in _cv_gc(s)[1] if v is not None], default=None)
    s.note("club vs league: example's % is the list's top Gap closed", None if pct and best is not None and int(pct.group(1)) == best else f"{pct and pct.group(1)} vs {best}")
    s.page.evaluate("() => document.querySelector('#cv-how').scrollIntoView({block: 'start'})")
    s.shot("how_full_back", w)
    s.step("club vs league: change position", lambda p: s.page.select_option("#cv-group", "Centre Back", timeout=3000))
    s.page.wait_for_function("() => document.querySelector('#cv-how-gc').innerText.includes('Centre Back rating') || !document.querySelector('#cv-how-gc table')", timeout=15000)
    cb = gc.inner_text()
    s.note("club vs league: mini table follows the position", None if cb != fb and "Centre Back rating" in cb else cb[:200])
    s.page.evaluate("() => document.querySelector('#cv-how').scrollIntoView({block: 'start'})")
    s.shot("how_centre_back", w)
    # no top-15 cap: the biggest list of any position and league still draws fast
    big = s.page.evaluate("""async () => { let best = null;
      for (const g of ['Goalkeeper', 'Centre Back', 'Full Back', 'Midfield', 'Winger', 'Centre Forward']) {
        const d = await (await fetch('/api/club-vs-league?group=' + encodeURIComponent(g))).json();
        for (const l of d.recommendations.leagues) if (!best || l.count > best.n) best = {g, id: l.competition_id, n: l.count, league: l.league};
      } return best; }""")
    if not big:
        return s.note("club vs league: biggest list", skipped="no lists")
    from urllib.parse import quote
    s.goto(f"/club-vs-league?group={quote(big['g'])}&league={big['id']}", check=True,
           desc=f"club vs league: biggest list ({big['league']}, {big['g']}, {big['n']})")
    s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=15000)
    rows = s.page.locator("#cv-rec-t tbody tr").count()
    s.note(f"club vs league: all {big['n']} rows listed", None if rows == big["n"] else f"{rows} rows")
    ms = s.page.evaluate("""() => { const th = document.querySelector("#cv-rec-t th[data-sort='gc']"), t0 = performance.now();
      th.click(); return performance.now() - t0; }""")
    s.note(f"club vs league: sorting {big['n']} rows under 150 ms", None if ms < 150 else f"{ms:.0f} ms")
    s.page.evaluate("() => window.scrollTo(0, document.querySelector('#cv-rec').getBoundingClientRect().top + scrollY - 10)")
    s.shot("biggest_list", w)


def _cv_col(s, nth):
    """The shown list's numbers in column `nth` (1-based); None for "—"."""
    out = []
    for v in s.page.locator(f"#cv-rec-t tbody tr td:nth-child({nth})").all_inner_texts():
        v = v.strip().replace(",", "").replace("−", "-").replace("+", "")
        out.append(None if v in ("—", "") else float(v))
    return out


def club_vs_league_sort_every_column(s, w):
    """Owner 2026-11-13: every numeric heading of "Players who could close the gap" sorts (first
    click highest first, again lowest first; arrow on it; sort= in the URL); Player and Club A-Z."""
    s.goto("/club-vs-league?group=Full%20Back", check=True, desc="club vs league: Full Back (sort every column)")
    s.page.wait_for_selector("#cv-rec-t tbody tr", timeout=15000)
    heads = s.page.locator("#cv-rec-t th.cv-sort").all_inner_texts()
    need = ["Player", "Club", "Age", "Minutes", "Overall", "Gap closed", "Performance", "Physical"]
    s.note("club vs league: every heading sortable", None if all(any(h.startswith(n) for h in heads) for n in need)
           and any(h.startswith("vs ") for h in heads) else str(heads))
    for key, nth, name in (("age", 4, "Age"), ("min", 5, "Minutes"), ("perf", 9, "Performance")):
        th = s.page.locator(f"#cv-rec-t th[data-sort='{key}']")
        if not th.count():
            s.note(f"club vs league: sort by {name}", "no heading"); continue
        s.step(f"club vs league: sort by {name}", lambda p: th.click(timeout=3000))
        s.page.wait_for_timeout(300)
        v = [x for x in _cv_col(s, nth) if x is not None]
        tail = _cv_col(s, nth)[len(v):]
        s.note(f"club vs league: {name} highest first", None if v and v == sorted(v, reverse=True) and all(x is None for x in tail)
               and f"sort={key}" in s.page.url and "▼" in th.inner_text() else f"{v[:6]} {s.page.url}")
        s.step(f"club vs league: {name} again", lambda p: th.click(timeout=3000))
        s.page.wait_for_timeout(300)
        v = [x for x in _cv_col(s, nth) if x is not None]
        s.note(f"club vs league: {name} lowest first", None if v and v == sorted(v) and f"sort=-{key}" in s.page.url
               and "▲" in th.inner_text() else f"{v[:6]} {s.page.url}")
    th = s.page.locator("#cv-rec-t th[data-sort='name']")
    if th.count():
        s.step("club vs league: sort by Player", lambda p: th.click(timeout=3000))
        s.page.wait_for_timeout(300)
        names = [n.strip() for n in s.page.locator("#cv-rec-t tbody a.pname").all_inner_texts()]
        s.note("club vs league: Player A-Z", None if names == sorted(names, key=str.casefold) else str(names[:5]))
    s.page.evaluate("() => window.scrollTo(0, document.querySelector('#cv-rec').getBoundingClientRect().top + scrollY - 10)")
    s.shot("sorted_by_name", w)


def users_first_view(s, w):
    """Users (admin): the accounts list, a row opens the account panel, Close shuts it; the
    create form opens and cancels. Writes are never sent without --allow-writes."""
    if s.page.locator("#us-body").count() == 0:
        return s.note("users: page", skipped="not an admin (run with --role admin)")
    s.page.wait_for_selector("#us-body tr[data-id]", timeout=5000)
    s.note("users: accounts listed", None if s.page.locator("#us-body tr[data-id]").count() >= 1 else "no rows")
    s.step("users: open an account", lambda p: s.page.locator("#us-body tr[data-id]").first.click(timeout=3000))
    s.note("users: account panel", None if s.page.locator("#us-panel").is_visible()
           and "Reset password" in s.page.inner_text("#us-panel") else "panel not shown")
    s.step("users: close the panel", lambda p: s.page.locator("[data-action=close]").click(timeout=3000))
    s.note("users: panel closed", None if not s.page.locator("#us-panel").is_visible() else "still open")
    s.step("users: open the create form", lambda p: s.page.locator("#us-new").click(timeout=3000))
    s.note("users: create form", None if s.page.locator("#us-create").is_visible() else "form hidden")
    s.step("users: cancel", lambda p: s.page.locator("#c-cancel").click(timeout=3000))


def physical_additions(s, w):
    """TASKS 2.36: Physical rating first in the metric list and ranked; age filter in the URL;
    chart medians, named top dots, instant tooltips, find-a-player; no browser title tips."""
    s.goto(PH_PATH, check=True, desc="physical: additions")
    if not _ph_ready(s):
        return s.note("physical: additions", "page did not draw")
    first = s.page.locator("#f-metric option").first
    s.note("physical: 'Physical rating' is the first metric",
           None if first.inner_text().strip() == "Physical rating" else first.inner_text())
    s.step("physical: rank by Physical rating",
           lambda p: s.page.locator("#f-metric").select_option(value="physical_rating", timeout=3000))
    rk = s.page.locator("#ld-body .ph-rk").all_inner_texts()
    s.note("physical: rating ranks 'Nth of M'",
           None if rk and all(re.fullmatch(r"\d+(st|nd|rd|th) of \d+", t.strip()) for t in rk[:5]) else f"{rk[:3]}")
    s.note("physical: two median lines", None if s.page.locator("#sc-plot line.med").count() == 2 else "no medians")
    s.note("physical: named dots", None if s.page.locator("#sc-plot text.ptl").count() >= 1 else "no names")
    dot = s.page.locator("#sc-plot circle[data-tip]").first
    tip = dot.get_attribute("data-tip") or ""
    s.note("physical: dot tooltip has club, minutes and both values",
           None if tip.count("\n") >= 3 and " min" in tip else f"tooltip {tip!r}")
    s.note("physical: no browser title tooltips", None if s.page.locator("main [title], main svg title").count() == 0
           else "title attributes left")
    s.step("physical: age Under 23", lambda p: s.page.locator("#f-age").select_option(value="u23", timeout=3000))
    s.note("physical: age in the URL", None if "age=u23" in s.page.url else s.page.url)
    name = s.page.locator("#ld-body .pname").first.inner_text() if s.page.locator("#ld-body .pname").count() else ""
    if name:
        s.step("physical: find a player on the chart", lambda p: s.page.locator("#f-find").fill(name.split()[-1], timeout=3000))
        s.note("physical: found player highlighted", None if s.page.locator("#sc-plot circle.found").count() >= 1
               else "no highlighted dot")
    box = s.page.locator("#ph-scatter .sc-chart").bounding_box()
    grid = s.page.locator("#ph-scatter .sc-grid").bounding_box()
    side = s.page.locator("#sc-side").bounding_box()
    # the chart column fills the grid: down to its bottom beside the list, or down to the list below it
    gap = ((side["y"] - (box["y"] + box["height"])) if box and side and side["y"] > box["y"] + 10
           else (grid["y"] + grid["height"]) - (box["y"] + box["height"])) if box and grid else 999
    s.note("physical: chart fills its box", None if gap < 60 else f"space below the chart ({gap:.0f}px)")


def physical_two_metrics(s, w):
    """Owner 2026-11-13 (mock-up tab 2): dashed red medians on both axes, the shaded "High on
    both" quadrant with its corner labels, grid + tick values, Orient dots blue and named, the
    top five red and numbered 1-5 = rows 1-5 of the "High on both" list (8 rows at most), list
    links carry back=, find-a-player rings and names him; nothing cut off at 1280 / 1440."""
    s.goto(PH_PATH + "?season=319&league=4&position=Centre+Back", check=True, desc="physical: two metrics")
    if not _ph_ready(s):
        return s.note("physical: two metrics", "page did not draw")
    plot = s.page.locator("#sc-plot")
    s.note("physical: two dashed red median lines",
           None if plot.locator("line.med").count() == 2 and plot.locator("line.med").first.evaluate(
               "e => getComputedStyle(e).stroke === 'rgb(192, 57, 43)' && getComputedStyle(e).strokeDasharray !== 'none'")
           else "medians missing or not dashed red")
    s.note("physical: shaded quadrant + corner labels",
           None if plot.locator("rect.quad").count() == 1
           and plot.locator("text.ql").all_text_contents() == ["Better on both", "Worse on both"] else "quadrant missing")
    ticks = plot.locator("text.ax").all_text_contents()
    s.note("physical: grid lines with tick values", None if plot.locator("line.grid").count() >= 6
           and len(ticks) >= 6 and all(re.fullmatch(r"-?\d+(\.\d+)?", t) for t in ticks) else str(ticks[:6]))
    s.note("physical: axis titles", None if plot.locator("text.axl").count() == 2 else "no axis titles")
    rows = s.page.locator("#sc-top-body tr")
    names = [n.strip() for n in s.page.locator("#sc-top-body .pname").all_inner_texts()]
    s.note("physical: Better on both list, at most 8", None if 1 <= rows.count() <= 8 else f"{rows.count()} rows")
    marks = s.page.evaluate("""() => [...document.querySelectorAll('#sc-plot g.t5')].map(g =>
        [+g.dataset.rank, g.closest('a') ? g.closest('a').getAttribute('aria-label') : g.dataset.tip.split('\\n')[0],
         getComputedStyle(g.querySelector('circle.pt')).fill, g.querySelector('text').textContent])""")
    want = min(5, len(names))
    s.note("physical: top 5 red, numbered 1-5",
           None if len(marks) == want and sorted(m[0] for m in marks) == list(range(1, want + 1))
           and all(m[2] == "rgb(200, 16, 46)" and m[3] == str(m[0]) for m in marks) else str(marks))
    by_rank = {m[0]: m[1] for m in marks}
    s.note("physical: numbered dots = list rows 1-5",
           None if [by_rank.get(k) for k in range(1, want + 1)] == names[:want] else f"{by_rank} vs {names[:want]}")
    badges = s.page.locator("#sc-top-body .t5b").all_inner_texts()
    s.note("physical: list rows 1-5 carry the red badge", None if badges == [str(k) for k in range(1, want + 1)] else str(badges))
    links = s.page.locator("#sc-top-body a.plink")
    href = links.first.get_attribute("href") if links.count() else ""
    s.note("physical: list links carry back= with the page state",
           None if href and "back=%2Fphysical%3F" in href and "position%3DCentre" in href else href)
    orient = plot.locator("circle.pt.orient")
    if orient.count():
        fill = orient.first.evaluate("e => getComputedStyle(e).fill")
        s.note("physical: Orient dots blue", None if fill == "rgb(31, 95, 168)" else fill)
        s.note("physical: Orient surnames on the chart", None if plot.locator("text.ptl.orient").count() >= 1 else "no names")
    other = plot.locator("circle.pt:not(.orient):not(.t5)").first.evaluate("e => getComputedStyle(e).fill")
    s.note("physical: other players light grey", None if other == "rgb(185, 191, 199)" else other)
    s.note("physical: no browser title tooltips", None if s.page.locator("main svg title, #ph-scatter [title]").count() == 0 else "title present")
    # find a player: someone outside the five
    target = s.page.evaluate("""() => { const a = [...document.querySelectorAll('#sc-plot a')].filter(a => !a.querySelector('g.t5'));
        return a.length ? a[Math.floor(a.length / 2)].getAttribute('aria-label') : ''; }""")
    if target:
        s.step("physical: find a player", lambda p: s.page.locator("#f-find").fill(target, timeout=3000))
        s.note("physical: found player ringed and named",
               None if plot.locator("circle.ring").count() >= 1 and target in plot.locator("text.ptl.found").all_text_contents()
               else f"no ring/name for {target!r}")
        s.step("physical: clear find", lambda p: s.page.locator("#f-find").fill("", timeout=3000))
        s.note("physical: ring gone after clearing", None if plot.locator("circle.ring").count() == 0 else "ring left")
        # the focused empty box lists the players over the chart (owner 2026-11-13): Escape shuts it
        s.step("physical: close the find list", lambda p: s.page.locator("#f-find").press("Escape", timeout=3000))
    # hover a numbered dot: the page's own tooltip with name, club and both values
    if marks:
        s.page.locator("#sc-plot g.t5[data-rank='1']").hover()
        s.page.wait_for_timeout(250)
        tip = s.page.evaluate("() => { const t = [...document.querySelectorAll('.tip')].find(e => !e.hidden); return t ? t.innerText : ''; }")
        s.note("physical: hover shows name, club and both values",
               None if names[0] in tip and tip.count("\n") >= 3 else repr(tip[:80]))
    for width in (1280, 1440):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.page.wait_for_timeout(400)
        ov = s.page.evaluate("""() => { const c = document.getElementById('ph-scatter'), out = [];
          const cr = c.getBoundingClientRect();
          if (document.documentElement.scrollWidth > document.documentElement.clientWidth + 1) out.push('page scrolls sideways');
          for (const e of c.querySelectorAll('svg, #sc-top, .sc-side, .ph-key')) { const r = e.getBoundingClientRect();
            if (r.right > cr.right + 1 || r.left < cr.left - 1) out.push(e.id || e.className.baseVal || e.className); }
          const tw = c.querySelector('.sc-side .tw'); if (tw && tw.scrollWidth > tw.clientWidth + 1) out.push('list scrolls');
          const svg = c.querySelector('#sc-plot svg'); if (svg) { const sr = svg.getBoundingClientRect();
            for (const t of svg.querySelectorAll('text')) { const r = t.getBoundingClientRect();
              if (r.width && (r.left < sr.left - 1 || r.right > sr.right + 1 || r.top < sr.top - 1 || r.bottom > sr.bottom + 1)) out.push('cut: ' + t.textContent); } }
          return out; }""")
        s.note(f"physical: Two metrics fits, nothing cut off @{width}", None if not ov else str(ov[:4]))
        s.page.evaluate("() => scrollTo(0, document.getElementById('ph-scatter').getBoundingClientRect().top + scrollY - 140)")
        path = s.out / f"physical_two_metrics_{width}.png"
        s.page.locator("#ph-scatter").screenshot(path=str(path))
        s.shots.append(str(path))
    s.page.set_viewport_size({"width": w, "height": 900})


def _ph_api(s):
    """The page's own /api/physical answer for the current URL."""
    return s.page.evaluate("() => fetch('/api/physical' + location.search).then(r => r.json())")


def physical_reversed_axis(s, w):
    """Owner 2026-11-13: a lower-is-better axis (Time to sprint) runs high -> low, its title says
    "(lower is better)", and the "Better on both" list = quicker AND faster than both medians."""
    s.goto(PH_PATH + "?season=319&league=4&position=Centre+Back&x=time_to_sprint&y=top5_psv99_kmh",
           check=True, desc="physical: reversed axis")
    if not _ph_ready(s):
        return s.note("physical: reversed axis", "page did not draw")
    plot = s.page.locator("#sc-plot")
    titles = plot.locator("text.axl").all_text_contents()
    s.note("physical: reversed axis title says lower is better",
           None if len(titles) == 2 and titles[0].endswith("(lower is better)") and "lower" not in titles[1] else str(titles))
    xt = s.page.evaluate("""() => [...document.querySelectorAll('#sc-plot text.ax[text-anchor=middle]')]
        .map(t => [+t.getAttribute('x'), +t.textContent]).sort((a, b) => a[0] - b[0]).map(p => p[1])""")
    s.note("physical: reversed axis ticks run high to low",
           None if len(xt) >= 3 and all(a > b for a, b in zip(xt, xt[1:])) else str(xt))
    d = _ph_api(s)
    sc, pl = d["scatter"], d["pool"]["players"]
    s.note("physical: API marks the axis reversed", None if sc["rev"] == {"x": True, "y": False} else str(sc["rev"]))
    bad = [pl[i]["name"] for i in sc["top"] if not (pl[i]["v"]["time_to_sprint"] < sc["median"]["x"]
                                                     and pl[i]["v"]["top5_psv99_kmh"] > sc["median"]["y"])]
    s.note("physical: Better on both = quicker and faster than the medians", None if not bad else str(bad))
    names = [n.strip() for n in s.page.locator("#sc-top-body .pname").all_inner_texts()]
    s.note("physical: list is the API's order", None if names == [pl[i]["name"] for i in sc["top"]] else str(names[:3]))
    vals = s.page.locator("#sc-top-body tr td:nth-child(3)").all_inner_texts()
    # owner 2026-11-13: timing measures (lower is better) show two decimals on this chart and list
    s.note("physical: list shows real times to two decimals", None if vals and all(
        v.strip() == f'{pl[i]["v"]["time_to_sprint"]:.2f}' for v, i in zip(vals, sc["top"])) else str(vals[:3]))
    if sc["top"]:
        pos = s.page.evaluate("""() => { const g = document.querySelector('#sc-plot g.t5[data-rank="1"]');
            const m = [...document.querySelectorAll('#sc-plot line.med')];
            const c = g.querySelector('circle.t5s') || g.querySelector('circle.pt');
            return [+c.getAttribute('cx'), +c.getAttribute('cy'), +m[0].getAttribute('x1'), +m[1].getAttribute('y1')]; }""")
        s.note("physical: number 1 sits top right", None if pos[0] > pos[2] and pos[1] < pos[3] else str(pos))
    s.page.evaluate("() => scrollTo(0, document.getElementById('ph-scatter').getBoundingClientRect().top + scrollY - 140)")
    path = s.out / "physical_reversed_axis.png"
    s.page.locator("#ph-scatter").screenshot(path=str(path))
    s.shots.append(str(path))


def physical_min_minutes(s, w):
    """Owner 2026-11-13: "Min minutes" is a slider on Two metrics (450 up to the plotted pool's
    most minutes rounded up to 90, step 90, "900+ min" label): set on release, in the URL, the
    chart and list follow it, back restores; under 10 players: no ranking, the note says why."""
    s.goto(PH_PATH + "?season=319&league=4&position=Centre+Back", check=True, desc="physical: min minutes")
    if not _ph_ready(s):
        return s.note("physical: min minutes", "page did not draw")
    sel = s.page.locator("#f-min")
    rng = sel.evaluate("e => [e.type, +e.min, +e.max, +e.step, e.value]")
    d0 = _ph_api(s)
    most = max((d0["pool"]["players"][i]["mins"] for i in d0["scatter"]["idx"]), default=0)
    s.note("physical: Min minutes slider 450 to the pool's most minutes (x90), step 90",
           None if rng[0] == "range" and rng[1] == 450 and rng[3] == 90 and rng[4] == "450"
           and rng[2] % 90 == 0 and rng[2] - 90 < most <= rng[2] else f"{rng} most={most}")
    s.note("physical: slider label", None if s.page.inner_text("#min-out").strip() == "450+ min" else s.page.inner_text("#min-out"))
    before = s.page.locator("#sc-plot circle[data-tip], #sc-plot g.t5").count()
    url0 = s.page.url
    # dragging (input events) only moves the label; releasing (change) redraws
    sel.evaluate("e => { e.value = 900; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    s.page.wait_for_timeout(300)
    s.note("physical: dragging moves the label only", None if s.page.inner_text("#min-out").strip() == "900+ min"
           and s.page.url == url0 else f"{s.page.inner_text('#min-out')} {s.page.url}")
    s.step("physical: Min minutes 900", lambda p: sel.evaluate("e => e.dispatchEvent(new Event('change', {bubbles: true}))"))
    s.page.wait_for_function("() => document.getElementById('sc-sub').textContent.endsWith('900+ minutes')", timeout=8000)
    s.note("physical: min in the URL", None if "min=900" in s.page.url else s.page.url)
    tips = s.page.evaluate("() => [...document.querySelectorAll('#sc-plot [data-tip]')].map(e => e.dataset.tip.split('\\n')[1])")
    mins = [int(re.search(r"([\d,]+) min", t).group(1).replace(",", "")) for t in tips if re.search(r"([\d,]+) min", t)]
    s.note("physical: every plotted player has 900+ minutes", None if mins and min(mins) >= 900 else str(mins[:5]))
    after = s.page.locator("#sc-plot circle[data-tip], #sc-plot g.t5").count()
    s.note("physical: fewer or as many dots", None if after <= before else f"{before} -> {after}")
    d = _ph_api(s)
    s.note("physical: list follows the minimum", None if all(d["pool"]["players"][i]["mins"] >= 900 for i in d["scatter"]["top"]) else "list not filtered")
    s.page.evaluate("() => scrollTo(0, document.getElementById('ph-scatter').getBoundingClientRect().top + scrollY - 140)")
    path = s.out / "physical_min_minutes_900.png"
    s.page.locator("#ph-scatter").screenshot(path=str(path))
    s.shots.append(str(path))
    s.step("physical: back", lambda p: p.go_back())
    s.page.wait_for_function("() => document.getElementById('sc-sub').textContent.endsWith('450+ minutes')", timeout=8000)
    s.note("physical: back restores 450", None if "min=" not in s.page.url and sel.input_value() == "450"
           and s.page.inner_text("#min-out").strip() == "450+ min" else s.page.url)
    # a small pool at 1,800: under 10 plotted players = no ranking, the thin note
    s.goto(PH_PATH + "?season=319&league=4&position=Centre+Back&age=u21&min=1800", check=True, desc="physical: min minutes thin")
    if _ph_ready(s):
        d = _ph_api(s)
        n = len(d["scatter"]["idx"])
        note = s.page.locator("#sc-top-note")
        if n < 10:
            s.note("physical: under 10 players, no ranking and the note",
                   None if s.page.locator("#sc-top-body tr").count() == 0 and (n == 0 or (note.is_visible()
                   and note.inner_text().strip() == f"Not rated: only {n} comparable players (needs 10)")) else note.inner_text())
        else:
            s.note("physical: thin pool at 1,800", skipped=f"{n} players")


def physical_goalkeeper_row(s, w):
    """Owner 2026-11-13: no metric in both Strongest 3 and Weakest 3 (seen on Nathan Baxter);
    the line under the table names the season shown."""
    s.goto(PH_PATH + "?season=319&view=perf", check=False)
    if not _ph_ready(s):
        return s.note("physical: goalkeeper row", "page did not draw")
    both = s.page.evaluate("""() => [...document.querySelectorAll('#sp-body tr:not(.sp-sec)')].map(tr => {
        const l = [...tr.querySelectorAll('td.sp-list')].map(td => [...td.querySelectorAll('.sp-ml span:first-child')].map(e => e.textContent));
        return [tr.querySelector('.pname').textContent, (l[0] || []).filter(m => (l[1] || []).includes(m))]; }).filter(x => x[1].length)""")
    s.note("physical: no metric in both Strongest 3 and Weakest 3", None if not both else str(both[:3]))
    line = s.page.locator("#sp-unrated")
    if line.is_visible():
        s.note("physical: unrated line names the season",
               None if re.fullmatch(r"\d+ squad players? not rated in 2026/27 \(under 450 minutes or too few peers\)",
                                    line.inner_text().strip()) else line.inner_text())
    gk = s.page.locator("#sp-body tr:not(.sp-sec)").filter(has_text="Baxter")
    if gk.count():
        gk.first.scroll_into_view_if_needed()
        path = s.out / "physical_goalkeeper_row.png"
        gk.first.screenshot(path=str(path))
        s.shots.append(str(path))


def physical_squad_download(s, w):
    """R5: the squad card's Excel button returns our squad as an .xlsx for the page's season."""
    s.goto(PH_PATH, check=False)
    if not _ph_ready(s):
        return s.note("physical: squad download", "page did not draw")
    href = s.page.locator("#sq-xlsx").get_attribute("href") or ""
    s.note("physical: Excel link carries the season", None if "season=319" in href else href)
    got = s.page.evaluate("(h) => fetch(h).then(r => r.arrayBuffer().then(b => [r.status, "
                          "r.headers.get('content-type'), r.headers.get('content-disposition'), "
                          "String.fromCharCode(...new Uint8Array(b).slice(0, 2))]))", href)
    s.note("physical: squad .xlsx", None if got[0] == 200 and "spreadsheetml" in (got[1] or "")
           and ".xlsx" in (got[2] or "") and got[3] == "PK" else str(got))


def physical_performance_view(s, w):
    """Owner 2026-11-13: the squad card's "Physical | Performance" switch. Performance = rated
    squad players grouped by position (section rows), strongest / weakest 3 as plain coloured
    percentiles, links carry back=, the view is in the URL; Physical stays as it was; nothing
    wider than its card at 1280 / 1440."""
    s.goto(PH_PATH, check=False)
    if not _ph_ready(s):
        return s.note("physical: performance view", "page did not draw")
    phys_rows = s.page.locator("#sq-body tr").count()
    s.note("physical: Physical is the default view",
           None if s.page.locator("#sq-view button.on").inner_text() == "Physical"
           and s.page.locator("#sq-tw:not([hidden])").count() == 1 else "Physical not on")
    s.step("physical: switch to Performance",
           lambda p: s.page.locator("#sq-view button[data-view=perf]").click(timeout=3000))
    s.note("physical: view in the URL", None if "view=perf" in s.page.url else s.page.url)
    s.note("physical: Physical table hidden", None if s.page.locator("#sq-tw[hidden]").count() == 1 else "still shown")
    secs = s.page.locator("#sp-body tr.sp-sec").all_inner_texts()
    order = ["GOALKEEPER", "CENTRE BACK", "FULL BACK", "MIDFIELD", "WINGER", "CENTRE FORWARD"]
    up = [t.strip().upper() for t in secs]
    s.note("physical: rows grouped by position, in order",
           None if up and up == [g for g in order if g in up] else str(secs))
    sec_style = s.page.locator("#sp-body tr.sp-sec td").first.evaluate(
        "e => [getComputedStyle(e).textTransform, getComputedStyle(e).fontWeight, parseFloat(getComputedStyle(e).paddingTop)]")
    s.note("physical: section rows bold uppercase with space above",
           None if sec_style[0] == "uppercase" and int(sec_style[1]) >= 600 and sec_style[2] >= 12 else str(sec_style))
    rows = s.page.locator("#sp-body tr:not(.sp-sec)")
    s.note("physical: rated players listed", None if rows.count() >= 3 else f"{rows.count()} rows")
    s.note("physical: seven columns", None if s.page.locator("#sp-table thead th").all_inner_texts() == [
        "Player", "Minutes", "Overall", "Performance", "Physical", "Strongest 3", "Weakest 3"]
        else str(s.page.locator("#sp-table thead th").all_inner_texts()))
    first = rows.first
    s.note("physical: strongest and weakest 3 listed",
           None if first.locator("td.sp-list").nth(0).locator(".sp-ml").count() >= 2
           and first.locator("td.sp-list").nth(1).locator(".sp-ml").count() >= 2 else "lists missing")
    s.note("physical: percentiles are plain coloured numbers (no bars or pills)",
           None if s.page.locator("#sp-body .pctn").count() > 0
           and s.page.locator("#sp-body .pb, #sp-body .ph-pp").count() == 0 else "not plain numbers")
    hues = s.page.locator("#sp-body .pctn").evaluate_all(
        "es => es.map(e => [parseInt(e.textContent), e.classList.contains('hi'), e.classList.contains('lo')])")
    bad = [h for h in hues if (h[0] >= 70) != h[1] or (h[0] < 30) != h[2]]
    s.note("physical: green 70+, red under 30", None if not bad else str(bad[:3]))
    href = first.locator("a.plink").get_attribute("href") or ""
    s.note("physical: player link carries back= with the view",
           None if "back=" in href and "view%3Dperf" in href else href)
    s.note("physical: Excel button in both views",
           None if s.page.locator("#sq-xlsx").is_visible() else "button hidden")
    s.note("physical: no browser title tooltips", None if s.page.locator("#ph-squad [title]").count() == 0
           else "title attribute present")
    for width in (1280, 1440):
        s.page.set_viewport_size({"width": width, "height": 900})
        s.page.wait_for_timeout(300)
        ov = s.page.evaluate("""() => { const tw = document.getElementById('sp-tw'), c = document.getElementById('ph-squad');
          const out = [];
          if (tw.scrollWidth > tw.clientWidth + 1) out.push('table ' + tw.scrollWidth + ' > ' + tw.clientWidth);
          for (const e of c.querySelectorAll('#sp-body td, .sp-ml span')) if (e.scrollWidth > e.clientWidth + 1) out.push((e.textContent || '').slice(0, 40));
          return out; }""")
        s.note(f"physical: Performance view fits @{width}", None if not ov else str(ov[:4]))
        s.page.locator("#ph-squad").scroll_into_view_if_needed()
        s.page.locator("#ph-squad").screenshot(path=str(s.out / f"physical_perf_view_{width}.png"))
        s.shots.append(str(s.out / f"physical_perf_view_{width}.png"))
    s.page.set_viewport_size({"width": w, "height": 900})
    s.page.go_back()
    s.page.wait_for_timeout(500)
    s.note("physical: back restores the Physical view",
           None if s.page.locator("#sq-tw:not([hidden])").count() == 1 and "view=" not in s.page.url
           and s.page.locator("#sq-body tr").count() == phys_rows else s.page.url)
    s.goto(PH_PATH + "?view=perf", check=True, desc="physical: performance view from the URL")
    _ph_ready(s)
    s.note("physical: ?view=perf opens on Performance",
           None if s.page.locator("#sq-perf:not([hidden])").count() == 1 else "not Performance")


def info_bar_dates(s, w):
    """R6: the info bar ends with the last Impect and SkillCorner pull dates."""
    text = s.page.inner_text("#infobar")
    s.note("info bar: pull dates", None if re.search(
        r"Impect (\d{1,2} [A-Z][a-z]{2}|—) · SkillCorner (\d{1,2} [A-Z][a-z]{2}|—)$", text.strip())
        else repr(text))
    s.shot("infobar", w)


def physical_first_view(s, w):
    """Opens on the live season and Orient's league: leaders (three large tiles + table), the
    scatter with Orient's players, and the squad table."""
    s.goto(PH_PATH, check=True, desc="physical: first view")
    if not _ph_ready(s):
        return s.note("physical: first view", "page did not draw")
    s.note("physical: opens on 2026/27", None if s.page.locator("#f-season").input_value() == "319"
           else s.page.locator("#f-season").input_value())
    s.note("physical: leaders listed", None if _ph_rows(s).count() > 0 else "no rows")
    s.note("physical: three leader tiles", None if s.page.locator("#ld-tiles .tile").count() == 3 else "tiles missing")
    big = s.page.locator("#ld-tiles .tile .v").first.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
    s.note("physical: tile numbers large", None if big >= 22 else f"{big}px")
    s.note("physical: scatter drawn", None if s.page.locator("#sc-plot svg circle").count() >= 3 else "no points")
    s.note("physical: squad rows", None if s.page.locator("#sq-body tr").count() > 0 else "no squad rows")
    s.note("physical: percentile colours in the squad table",
           None if s.page.locator("#sq-body .ph-pp").count() > 0 else "no percentile pills")


def physical_filters_back_forward(s, w):
    """position -> league -> metric: each in the URL; back x3 / forward restore; the URL reopens it."""
    s.goto(PH_PATH, check=False)
    if not _ph_ready(s):
        return s.note("physical: filters", skipped="page did not draw")
    start = s.snapshot()
    pos = _need(s, "Position")
    if pos is None:
        return
    s.step("physical: position = Winger", lambda p: pos.select_option(value="Winger", timeout=3000))
    s.note("physical: position in the URL", None if "position=Winger" in s.page.url else s.page.url)
    s.note("physical: title follows the position", None if "Wingers" in s.page.inner_text("#ld-sub") else s.page.inner_text("#ld-sub"))
    lg = _need(s, "League")
    if lg is not None:
        _pick_other(s, lg, "physical: another league")
    met = _need(s, "Metric")
    if met is not None:
        s.step("physical: metric = Sprints", lambda p: met.select_option(value="sprint_count_p90", timeout=3000))
        s.note("physical: metric in the URL", None if "metric=sprint_count_p90" in s.page.url else s.page.url)
        s.note("physical: value column follows the metric", None if "Sprints" in s.page.inner_text("#ld-head") else s.page.inner_text("#ld-head"))
    mid = s.snapshot()
    url = s.page.url
    for i in range(3):
        s.step(f"physical: back {i + 1}", lambda p: p.go_back())
    back = s.snapshot()
    s.note("physical: back restores the first view", None if back["controls"] == start["controls"] else
           f"{start['controls']} -> {back['controls']}")
    for i in range(3):
        s.step(f"physical: forward {i + 1}", lambda p: p.go_forward())
    s.note("physical: forward restores", None if s.snapshot()["controls"] == mid["controls"] else "controls differ")
    fresh = s.page.context.new_page()
    try:
        fresh.goto(url, wait_until="load")
        fresh.wait_for_load_state("networkidle", timeout=8000)
        same = fresh.locator("#f-metric").input_value() == "sprint_count_p90" and \
            fresh.locator("#f-position").input_value() == "Winger"
    finally:
        fresh.close()
    s.note("physical: the URL reopens the same view", None if same else url)


def physical_no_data_season(s, w):
    """2024/25: one line, no tables, no league/position filters."""
    s.goto(PH_PATH, check=False)
    sea = _need(s, "Season")
    if sea is None:
        return
    s.step("physical: season 2024/25", lambda p: sea.select_option(value="317", timeout=3000))
    s.note("physical: no-data line", None if s.page.inner_text("#ph-empty").strip() == "No physical data for 2024/25." else
           s.page.inner_text("#ph-empty"))
    s.note("physical: nothing else drawn", None if s.page.locator("#ph-main").is_hidden() and
           s.page.locator("#w-league").is_hidden() else "tables or filters still shown")
    s.step("physical: season 2025/26", lambda p: sea.select_option(value="318", timeout=3000))
    s.note("physical: 2025/26 draws", None if _ph_rows(s).count() > 0 else "no rows")


def physical_thin_pool(s, w):
    """A league-position pool below 10: listed by name, no rank or percentile, the note says why
    (PL2 Wingers 2026/27, 8). PL2 Central Mids: rated against all midfielders -- tagged,
    percentiles, no rank."""
    s.goto(PH_PATH + "?season=319&league=903&position=Central+Mid", check=True, desc="physical: midfield pool")
    if _ph_ready(s):
        tag = s.page.locator("#ld-tag")
        s.note("physical: midfield-pool tag", None if tag.is_visible()
               and tag.inner_text() == "Rated against all midfielders" else "no tag")
        s.note("physical: midfield pool shows percentiles, no rank",
               None if "Percentile" in s.page.inner_text("#ld-head") and s.page.locator("#ld-tiles").is_hidden()
               else s.page.inner_text("#ld-head"))
    s.goto(PH_PATH + "?season=319&league=903&position=Winger", check=True, desc="physical: thin pool")
    if not _ph_ready(s):
        return s.note("physical: thin pool", skipped="page did not draw")
    t = s.page.locator("#ld-thin")
    s.note("physical: thin note", None if t.is_visible() and t.inner_text().startswith("Not rated: only") else "no note")
    s.note("physical: no Percentile column", None if "Percentile" not in s.page.inner_text("#ld-head") else "percentiles shown")
    s.note("physical: no tiles", None if s.page.locator("#ld-tiles").is_hidden() else "tiles shown")


def physical_show_all_and_orient(s, w):
    """Show all lists the whole pool (in the URL); Orient players are highlighted."""
    s.goto(PH_PATH + "?season=318&league=4&position=Centre+Back", check=False)
    if not _ph_ready(s):
        return s.note("physical: show all", skipped="page did not draw")
    before = _ph_rows(s).count()
    more = s.page.locator("#ld-more")
    if more.is_hidden():
        return s.note("physical: show all", skipped="pool fits in the top list")
    s.step("physical: Show all", lambda p: more.click(timeout=3000))
    after = _ph_rows(s).count()
    s.note("physical: more rows", None if after > before else f"{before} -> {after}")
    s.note("physical: show all in the URL", None if "all=1" in s.page.url else s.page.url)
    s.note("physical: Orient rows highlighted", None if s.page.locator("#ld-body tr.me").count() > 0 else "no Orient row")
    s.shot("show_all", w, full=True)


def physical_scatter_axes(s, w):
    """Changing an axis redraws the scatter (its medians and named dots come from the API) and is in the URL."""
    s.goto(PH_PATH, check=False)
    if not _ph_ready(s):
        return s.note("physical: scatter", skipped="page did not draw")
    x = _need(s, "Across")
    if x is None:
        return
    s.step("physical: scatter across = Distance", lambda p: x.select_option(value="distance_p90", timeout=3000))
    s.note("physical: axis label", None if "Distance (m)" in s.page.inner_text("#sc-plot") else "label not redrawn")
    s.note("physical: axis in the URL", None if "x=distance_p90" in s.page.url else s.page.url)
    s.note("physical: Orient points", None if s.page.locator("#sc-plot circle.orient").count() > 0 else "none highlighted")


def physical_squad_sort(s, w):
    """A squad header sorts highest first, then lowest, then back to the squad order."""
    s.goto(PH_PATH, check=False)
    if not _ph_ready(s):
        return s.note("physical: squad sort", skipped="page did not draw")
    b = s.page.locator("#sq-head [data-sort=top5_psv99_kmh]")
    s.step("physical: sort squad by Top speed", lambda p: b.click(timeout=3000))
    col = 1 + s.page.evaluate("() => [...document.querySelectorAll('#sq-head th')].findIndex("
                              "th => th.querySelector('[data-sort=top5_psv99_kmh]'))")
    vals = [v.split()[0] if v.strip() else "—" for v in s.page.locator(f"#sq-body tr td:nth-child({col}) .ph-v").all_inner_texts()]
    nums = [float(v) for v in vals if v != "—"]
    s.note("physical: Top speed highest first", None if nums == sorted(nums, reverse=True) else vals[:6])
    s.note("physical: sort in the URL", None if "sort=top5_psv99_kmh" in s.page.url else s.page.url)
    s.step("physical: sort squad lowest first", lambda p: s.page.locator("#sq-head [data-sort=top5_psv99_kmh]").click(timeout=3000))
    s.note("physical: dir in the URL", None if "dir=asc" in s.page.url else s.page.url)


def physical_name_opens_card(s, w):
    s.goto(PH_PATH, check=False)
    if not _ph_ready(s):
        return s.note("physical: name link", skipped="page did not draw")
    link = s.page.locator("#ld-body a.plink").first
    if not link.count():
        return s.note("physical: name link", skipped="no openable card")
    _go_card(s, "physical: a name opens his card with a way back", lambda: link.click(timeout=3000))
    try:
        s.page.wait_for_function("() => document.querySelector('#back')?.getAttribute('href')?.startsWith('/physical')", timeout=4000)
        s.step("physical: card ← Back", lambda p: s.page.locator("#back").click(timeout=3000), expect_nav=True)
    except Exception as e:
        return s.note("physical: card ← Back", f"back link not set: {str(e)[:80]}")
    s.note("physical: ← Back returns", None if urlparse(s.page.url).path == PH_PATH else s.page.url)


def physical_layout_widths(s, w):
    """Nothing overflows at any width, with the whole pool listed."""
    for width in s.widths:
        s.page.set_viewport_size({"width": width, "height": 900})
        s.goto(PH_PATH + "?season=318&league=4&position=Centre+Back&all=1", check=True,
               desc=f"physical: layout @{width}")
        s.shot("layout", width, full=True)
    s.page.set_viewport_size({"width": w, "height": 900})


# -- Remembered settings (owner 2026-11-13) ----------------------------------------------------
# Every list page reopens its last settings when reached by the nav (a bare URL); a URL that says
# anything wins and becomes the remembered one. s.goto() forgets them first (web_check.Session),
# so only these scenarios see a remembered page.

def _nav_round_trip(s, label, path, away="/glossary"):
    s.step(f"{label}: away by the nav", lambda p: p.locator(f"nav a[href='{away}']").click(timeout=3000), expect_nav=True)
    s.step(f"{label}: back by the nav", lambda p: p.locator(f"nav a[href='{path}']").click(timeout=3000), expect_nav=True)


def _wait_js(s, js, arg=None, timeout=8000):
    try:
        s.page.wait_for_function(js, arg=arg, timeout=timeout)
        return True
    except Exception:
        return False


_VALUE_IS = "([sel, want]) => document.querySelector(sel) && document.querySelector(sel).value === want"


def _other_option(s, sel):
    """First option of a select that is neither the current one nor 'All'."""
    return s.page.evaluate("""sel => { const e = document.querySelector(sel);
        return [...e.options].map(o => o.value).find(v => v !== e.value && v !== 'All' && v !== '') || null; }""", sel)


def _remembers_select(s, label, path, sel, want, explicit_want, *, ready, gone=(), param="position"):
    """Set `sel` to `want` on `path`, away and back by the nav: restored (the URL too, without
    any `gone` param). Then `?<param>=<explicit_want>` wins and becomes the remembered one."""
    ok = _wait_js(s, _VALUE_IS, [sel, want])
    s.note(f"{label}: choice restored after the nav", None if ok else
           f"{sel} = {s.page.locator(sel).input_value()!r}, want {want!r}")
    left = [g for g in gone if g in s.page.url]
    s.note(f"{label}: one-off params not restored", None if not left else s.page.url)
    s.goto(path + "?" + urlencode({param: explicit_want}), check=False)
    ready()
    ok = _wait_js(s, _VALUE_IS, [sel, explicit_want])
    s.note(f"{label}: explicit URL wins", None if ok else f"{sel} = {s.page.locator(sel).input_value()!r}")
    _nav_round_trip(s, label, path)
    ok = _wait_js(s, _VALUE_IS, [sel, explicit_want])
    s.note(f"{label}: explicit URL becomes the remembered one", None if ok else
           f"{sel} = {s.page.locator(sel).input_value()!r}")


def players_form_filter(s, w):
    """Owner 2026-11-30 (N32 item 4): a form tick narrows the ranked list (season rank kept,
    a Form column) and opens "In form, not ranked yet"."""
    s.goto("/players?season=319&position=Winger&league=Scottish%20Premiership", check=False)
    try:
        s.page.locator("#pl-body tr").first.wait_for(timeout=10000)
    except Exception:                                   # noqa: BLE001
        return s.note("players: form filter", skipped="no list here")
    if not s.page.locator("#more").is_visible():
        s.step("players: More filters", lambda p: p.locator("#more-btn").click(timeout=3000))
    box = s.page.locator('#form-ticks input[value="f5"]')
    if box.is_disabled():
        return s.note("players: form filter", skipped="not the season being played here")
    s.step("players: tick 3+ of last 5", lambda p: box.check(timeout=3000))
    s.page.wait_for_timeout(1200)
    heads = s.page.locator("#pl-head th").all_inner_texts()
    s.note("players: Form column with a form filter", None if any("Form" in h for h in heads) else str(heads))
    s.note("players: In form, not ranked yet shown", None if s.page.locator("#form-unranked").is_visible() else "hidden")
    s.note("players: form filter in the address", None if "form=f5" in s.page.url else s.page.url)
    s.step("players: untick", lambda p: box.uncheck(timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("players: second list hidden without a form filter", None if s.page.locator("#form-unranked").is_hidden() else "still shown")


def players_remembers(s, w):
    s.goto("/players", check=False)
    if not _wait_js(s, "() => document.querySelectorAll('#f-position option').length > 1"):
        return s.note("players: remembered", skipped="no positions")
    s.step("players: position = Winger", lambda p: p.locator("#f-position").select_option(value="Winger", timeout=3000))
    _nav_round_trip(s, "players", "/players")
    s.note("players: URL restored", None if "position=Winger" in s.page.url else s.page.url)
    _remembers_select(s, "players", "/players", "#f-position", "Winger", "Full Back",
                      ready=lambda: _wait_js(s, "() => document.querySelectorAll('#f-position option').length > 1"))


def physical_remembers(s, w):
    s.goto(PH_PATH, check=False)
    if not _ph_ready(s):
        return s.note("physical: remembered", skipped="page did not draw")
    s.step("physical: position = Winger", lambda p: p.locator("#f-position").select_option(value="Winger", timeout=3000))
    s.step("physical: Performance view", lambda p: p.locator("#sq-view button[data-view=perf]").click(timeout=3000))
    _nav_round_trip(s, "physical", PH_PATH)
    _ph_ready(s)
    s.note("physical: URL restored", None if "position=Winger" in s.page.url and "view=perf" in s.page.url else s.page.url)
    s.note("physical: view restored", None if _wait_js(s, "() => !document.querySelector('#sq-perf').hidden") else "Physical view shown")
    _remembers_select(s, "physical", PH_PATH, "#f-position", "Winger", "Centre Back", ready=lambda: _ph_ready(s))
    s.note("physical: explicit URL drops the old view", None if "view=perf" not in s.page.url else s.page.url)


def squads_remembers(s, w):
    s.goto("/squads", check=False)
    if not _wait_js(s, "() => document.querySelectorAll('#f-position option').length > 2"):
        return s.note("squads: remembered", skipped="no positions")
    want = _other_option(s, "#f-position")
    s.step(f"squads: position = {want}", lambda p: p.locator("#f-position").select_option(value=want, timeout=3000))
    _wait_js(s, "w => new URLSearchParams(location.search).get('position') === w", want)
    _nav_round_trip(s, "squads", "/squads")
    other = s.page.evaluate("""w => [...document.querySelectorAll('#f-position option')].map(o => o.value)
        .find(v => v !== w && v !== 'All') || null""", want)
    _remembers_select(s, "squads", "/squads", "#f-position", want, other,
                      ready=lambda: _wait_js(s, "() => document.querySelectorAll('#f-position option').length > 2"))


def scout_remembers(s, w):
    s.goto(SR_PATH, check=False)
    if not _sr_ready(s):
        return s.note("scout reports: remembered", skipped="page did not draw")
    s.step("scout reports: Verdict = Sign", lambda p: p.locator("#f-verdict").select_option(value="Sign", timeout=3000))
    row = _sr_rows(s).first
    if row.count():
        s.step("scout reports: open a report", lambda p: row.locator("td").nth(0).click(timeout=3000))
    _nav_round_trip(s, "scout reports", SR_PATH)
    _sr_ready(s)
    s.note("scout reports: URL restored", None if "verdict=Sign" in s.page.url else s.page.url)
    other = _wait_js(s, "() => document.querySelectorAll('#f-verdict option').length > 2") and \
        s.page.evaluate("() => [...document.querySelectorAll('#f-verdict option')].map(o => o.value).find(v => v !== 'Sign' && v !== 'All')")
    _remembers_select(s, "scout reports", SR_PATH, "#f-verdict", "Sign", other or "Sign", ready=lambda: _sr_ready(s),
                      gone=("open=",), param="verdict")


def watchlist_remembers(s, w):
    """Filters are remembered by the nav link; the open row is not; an explicit URL wins."""
    s.goto(WL_PATH, check=False)
    if not _wl_ready(s):
        return s.note("watchlist: remembered", skipped="watchlist empty")
    s.step("watchlist: Owner Unassigned", lambda p: p.select_option("#f-owner", "none", timeout=3000))
    row = _wl_rows(s).first
    if row.count():
        s.step("watchlist: open a row", lambda p: row.locator("td").nth(1).click(timeout=3000))
    url = s.page.url
    _nav_round_trip(s, "watchlist", WL_PATH)
    s.note("watchlist: filter restored", None if "owner=none" in s.page.url else f"{url} -> {s.page.url}")
    s.note("watchlist: open row not restored", None if "open=" not in s.page.url else s.page.url)
    s.goto(WL_PATH + "?stage=Watching", check=False)
    _wl_ready(s)
    s.note("watchlist: explicit URL wins", None if "owner=" not in s.page.url else s.page.url)
    s.goto(WL_PATH, check=False)


def report_remembers(s, w):
    """The season is remembered (not the player)."""
    s.goto(REPORT_BASE, check=False)
    _report_ready(s)
    s.step("report: season = 2026/27", lambda p: p.locator("#rp-season").select_option(value="319", timeout=3000))
    _nav_round_trip(s, "report", "/report")
    s.note("report: season restored, not the player",
           None if "season=319" in s.page.url and "player=" not in s.page.url else s.page.url)
    _remembers_select(s, "report", "/report", "#rp-season", "319", "318",
                      ready=lambda: _wait_js(s, "() => document.querySelectorAll('#rp-season option').length > 1"),
                      gone=("player=", "position="), param="season")


def club_vs_league_remembers(s, w):
    s.goto("/club-vs-league", check=False)
    ready = lambda: _wait_js(s, "() => document.querySelectorAll('#cv-group option').length > 1")
    if not ready():
        return s.note("club vs league: remembered", skipped="no positions")
    want = _other_option(s, "#cv-group")
    s.step(f"club vs league: position = {want}", lambda p: p.locator("#cv-group").select_option(value=want, timeout=3000))
    _nav_round_trip(s, "club vs league", "/club-vs-league")
    s.note("club vs league: URL restored", None if "group=" in s.page.url else s.page.url)
    other = s.page.evaluate("""w => [...document.querySelectorAll('#cv-group option')].map(o => o.value)
        .find(v => v !== w && v !== '') || null""", want)
    _remembers_select(s, "club vs league", "/club-vs-league", "#cv-group", want, other, ready=ready,
                      gone=("back=",), param="group")


def club_vs_league_gc_one_decimal(s, w):
    """Owner 2026-11-23: the Gap closed mini table shows RAW values in each measure's unit and
    every row adds up on the numbers shown (Gap = Top 6 - Ours, Target - Ours); Share closed =
    (Target - Ours) / Gap kept between 0% and 100%; the total keeps the whole %."""
    s.goto("/club-vs-league?group=Full+Back", check=False)
    if not _wait_js(s, "() => document.querySelector('#cv-how-gc table.cv-gx')", timeout=15000):
        return s.note("club vs league: raw-value mini table", skipped="no example for Full Back")
    s.step("club vs league: open How this is worked out", lambda p: p.locator("#cv-how summary").click(timeout=3000))
    rows = s.page.evaluate("""() => [...document.querySelectorAll('#cv-how-gc table.cv-gx tbody tr:not(.cv-gx-more)')]
        .map(tr => [...tr.querySelectorAll('td.n')].map(td => td.innerText.trim()))""")
    bad = []
    num = lambda t: float(re.sub(r"[^\d.\-]", "", t.split()[0].replace("−", "-")))      # noqa: E731
    for r in rows:
        if len(r) != 6 or not re.fullmatch(r"\d+% ?(\(capped\))?", r[5]):
            bad.append(r)
            continue
        o, t6, g, tg, d = map(num, r[:5])
        tol = max(0.011, 0.006 * max(abs(t6), abs(tg), 1))           # each figure rounded on its own
        share = min(max(d / g, 0.0), 1.0) if g else 0.0
        if abs(g - (t6 - o)) > tol or abs(d - (tg - o)) > tol or abs(int(r[5].split("%")[0]) - share * 100) > 3:
            bad.append(r)
    s.note("club vs league: raw-value mini table rows add up", None if rows and not bad else str(bad or rows)[:200])
    total = s.page.locator("#cv-how-gc").inner_text()
    s.note("club vs league: total keeps the whole %", None if re.search(r"= \d+%", total) else total[-200:])


# -- Physical: Find a player lists the plotted players (owner 2026-11-13) ----------------------

def physical_find_lists_players(s, w):
    """Clicking the empty box lists the plotted players (name · club, A-Z); typing narrows it;
    picking one rings and names him on the chart."""
    s.goto(PH_PATH + "?season=319&league=4&position=Centre+Back", check=False)
    if not _ph_ready(s):
        return s.note("physical: find list", skipped="page did not draw")
    items = s.page.locator("#find-results button")
    s.step("physical: click the empty find box", lambda p: p.locator("#f-find").click(timeout=3000))
    s.note("physical: empty box lists players", None if s.page.locator("#find-results:not([hidden])").count()
           and items.count() >= 5 else f"{items.count()} listed")
    names = [t.split(" · ")[0].strip() for t in items.all_inner_texts()]
    s.note("physical: list sorted by name", None if names == sorted(names, key=str.lower) else str(names[:5]))
    plotted = s.page.locator("#sc-plot .pt:not(.t5s)").count()
    s.note("physical: one row per plotted player", None if items.count() == plotted else f"{items.count()} vs {plotted} dots")
    s.note("physical: list scrolls", None if s.page.locator("#find-results").evaluate(
        "e => getComputedStyle(e).overflowY") in ("auto", "scroll") else "no scroll")
    if items.count() < 3:
        return
    target = names[2]
    probe = target[:3]
    s.step("physical: type to narrow", lambda p: p.locator("#f-find").fill(probe, timeout=3000))
    left = [t.split(" · ")[0] for t in items.all_inner_texts()]
    s.note("physical: typing filters the list", None if left and all(probe.lower() in n.lower() for n in left)
           and len(left) <= len(names) else str(left[:5]))
    s.step("physical: clear", lambda p: p.locator("#f-find").fill("", timeout=3000))
    s.step("physical: click the box again", lambda p: p.locator("#f-find").click(timeout=3000))
    s.step("physical: pick a player", lambda p: items.nth(2).click(timeout=3000))
    s.note("physical: box holds his name", None if s.page.locator("#f-find").input_value() == target
           else s.page.locator("#f-find").input_value())
    s.note("physical: list closes", None if s.page.locator("#find-results[hidden]").count() else "still open")
    found = s.page.locator("#sc-plot text.ptl.found").all_text_contents()
    s.note("physical: picked player ringed and named", None if s.page.locator("#sc-plot circle.ring").count() >= 1
           and target in found else f"found labels {found}")


_COMMON = {"exercise": True, "scenarios": []}

def similar_search(s, w):
    """Owner 2026-11-20: Similar players in the nav opens with a player search; a pick opens his
    list on the same page."""
    s.goto("/similar", check=True, desc="similar: search page")
    s.note("similar: in the nav, highlighted",
           None if s.page.locator('nav a[href="/similar"].on').count() else "not highlighted")
    box = s.page.locator("#sim-search")
    s.step("similar: type a name", lambda p: box.fill("Wellens", timeout=3000))
    btn = s.page.locator("#sim-results button").first
    try:
        btn.wait_for(timeout=8000)
    except Exception:
        return s.note("similar: search lists players", "no results")
    s.step("similar: pick the player", lambda p: btn.click(timeout=3000), expect_nav=True)
    s.note("similar: pick opens his page", None if "/similar/" in s.page.url else s.page.url)
    try:
        s.page.locator("#sim-list table.sim tbody tr").first.wait_for(timeout=10000)
        s.note("similar: his list loads", None)
    except Exception:
        s.note("similar: his list loads", "no rows")


def similar_page(s, w):
    """Similar players page (owner 2026-11-20): 10 rows, the first selected with its breakdown;
    another row selects it (URL match=); All leagues shows the League picker; Open in Compare
    carries both players; no horizontal overflow at 1280 / 1440."""
    s.goto("/similar/52123/4/319", check=True, desc="similar: Wellens")
    how = s.page.locator("#sim-how")
    s.note("similar: method dropdown closed by default",
           None if how.count() and how.get_attribute("open") is None else "missing or open")
    s.step("similar: open the method dropdown", lambda p: how.locator("summary").click(timeout=3000))
    s.page.wait_for_timeout(150)
    s.note("similar: method dropdown names his position and has 7 steps",
           None if how.locator("li").count() == 7 and "pair of wingers" not in how.inner_text()
           else how.inner_text()[:120])                     # Wellens is not a winger
    try:
        how.screenshot(path=str(s.out / f"similar_how_{w}.png"))
    except Exception as e:                                  # noqa: BLE001 -- screenshot only
        s.note("similar: method screenshot", f"failed: {e}")
    rows = s.page.locator("#sim-list table.sim tbody tr")
    try:
        rows.first.wait_for(timeout=10000)
        s.page.locator("#sim-break table.sim-b tbody tr").first.wait_for(timeout=8000)
    except Exception as e:
        return s.note("similar: list and breakdown load", str(e).splitlines()[0][:120])
    s.note("similar: lists 10", None if rows.count() == 10 else f"{rows.count()} rows")
    s.note("similar: first row selected", None if "target" in (rows.first.get_attribute("class") or "") else "not marked")
    sims = [t.strip() for t in s.page.locator("#sim-list table.sim tbody tr td.n b").all_inner_texts()]
    nums = [int(x) for x in sims if x.isdigit()]
    s.note("similar: % between 0 and 100, highest first",
           None if nums and all(0 <= v <= 100 for v in nums) and nums == sorted(nums, reverse=True) else str(sims))
    href = s.page.locator("#sim-compare").get_attribute("href") or ""
    s.note("similar: Open in Compare carries both players",
           None if re.search(r"^/compare\?.*a=52123-4.*b=\d+-\d+", href) else href)
    key = rows.nth(1).get_attribute("data-key")
    s.step("similar: pick the second row", lambda p: rows.nth(1).locator("td.sim-why a").click(timeout=3000))
    s.page.wait_for_timeout(800)
    s.note("similar: pick goes in the URL", None if key and f"match={key}" in s.page.url.replace("%2D", "-") else s.page.url)
    s.step("similar: All leagues",
           lambda p: p.locator('#sim-scope button[data-scope="all"]').click(timeout=3000))
    s.page.wait_for_timeout(1200)
    s.note("similar: League picker shown with All leagues",
           None if s.page.locator("#sim-league-wrap").is_visible() else "hidden")
    size = s.page.viewport_size
    for width in (1280, 1440):
        s.page.set_viewport_size({"width": width, "height": size["height"] if size else 900})
        s.page.wait_for_timeout(300)
        over = s.page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        s.note(f"similar: no page overflow @{width}", None if over <= 1 else f"{over}px")
    if size:
        s.page.set_viewport_size(size)



# ---- Fixtures (owner 2026-11-27, phase 5) ---------------------------------------------------
def _fx_ready(s):
    try:
        s.page.locator("#fx-list .fx-row, #fx-list .note").first.wait_for(timeout=12000)
        return s.page.locator("#fx-list .fx-row").count() > 0
    except Exception:                                   # noqa: BLE001
        return False


def fixtures_first_view(s, w):
    """Everything listed by default; seven views with counts; the busiest game open with its
    players, why, last 5, Overall and every scout report; nothing clipped."""
    s.goto("/fixtures", check=True, desc="fixtures: first view")
    if not _fx_ready(s):
        return s.note("fixtures: games", skipped="no fixtures in the next 7 days here")
    views = s.page.locator("#fx-views .fx-view").count()
    s.note("fixtures: seven views with counts", None if views == 7 else f"{views} views")
    st = s.page.inner_text("#fx-status")
    s.note("fixtures: nothing hidden by default", None if "hidden" not in st else st)
    s.note("fixtures: one game open on arrival", None if s.page.locator("tr.fx-open").count() == 1 else "none open")
    heads = s.page.locator("tr.fx-open table.fx-ps").first.locator("th").all_inner_texts()
    s.note("fixtures: player columns", None if heads[-5:] == ["Player", "Why watch", "Last 5 games", "Season Overall", "Scout reports"] and heads[:1] in (["Watch"], ["Player"]) else str(heads))
    # owner 2026-11-30 (N33): columns line up down the page; text ~15% larger
    lefts = s.page.evaluate("() => new Set([...document.querySelectorAll('#fx-list table.fx-t')].map(t => Math.round(t.querySelector('td.fx-counts')?.getBoundingClientRect().left || 0))).size")
    s.note("fixtures: game columns aligned across days", None if lefts <= 1 else f"{lefts} different column starts")
    fs = s.page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('td.fx-game')).fontSize)")
    s.note("fixtures: game text larger", None if fs >= 17 else f"{fs}px")
    tips = s.page.evaluate("() => [...document.querySelectorAll('.fx-why')].every(e => e.dataset.tip && e.dataset.tip.length > 10)")
    s.note("fixtures: every reason says what it means (hover)", None if tips else "a reason without a meaning")
    # owner 2026-11-27 (C): the seven views in one row, the filters on one line, from 1280 px
    if w >= 1280:
        rows = s.page.evaluate("() => new Set([...document.querySelectorAll('#fx-views .fx-view')].map(e => Math.round(e.getBoundingClientRect().top))).size")
        s.note(f"fixtures: views in one row @{w}", None if rows == 1 else f"{rows} rows")
        fr = s.page.evaluate("() => new Set([...document.querySelectorAll('.fx-bar > .f')].map(e => Math.round(e.getBoundingClientRect().top))).size")
        s.note(f"fixtures: filters on one line @{w}", None if fr == 1 else f"{fr} lines")
        cut = s.page.evaluate("() => [...document.querySelectorAll('#fx-views .fx-view i, #fx-views .fx-view span')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent)")
        s.note(f"fixtures: view names and lines not cut @{w}", None if not cut else str(cut))
    s.shot("fixtures_first_view", w, full=True)


def fixtures_views_and_filters(s, w):
    """A view narrows the list and says how many games it hides; Clear filters brings them back;
    a filter group applies to the same player."""
    s.goto("/fixtures", check=False)
    if not _fx_ready(s):
        return s.note("fixtures: filters", skipped="no fixtures here")
    total = s.page.locator("#fx-list .fx-row").count()
    s.step("fixtures: In form view", lambda p: p.locator('#fx-views [data-v="form"]').click(timeout=3000))
    st = s.page.inner_text("#fx-status")
    n = s.page.locator("#fx-list .fx-row").count()
    s.note("fixtures: a view shows how many games it hides", None if n == total or "hidden by filters" in st else st)
    s.step("fixtures: More filters", lambda p: p.locator("#fx-more summary").click(timeout=3000))
    # owner 2026-11-27: a definition shows at once on hover (the site's tooltip, not the browser's)
    lab = s.page.locator('[data-g="form"] label[data-tip]').last
    if lab.count():
        bb = lab.bounding_box()
        s.page.mouse.move(bb["x"] + 5, bb["y"] + bb["height"] / 2)
        s.page.mouse.move(bb["x"] + 8, bb["y"] + bb["height"] / 2)
        s.page.wait_for_timeout(120)
        tip = s.page.evaluate("() => { const t = document.querySelector('.tip'); return t && !t.hidden ? t.textContent : ''; }")
        s.note("fixtures: filter definition shows at once on hover", None if "200+ minutes" in tip else repr(tip))
    # owner 2026-12-04: one row per group, labels in one left column, options on one line
    geo = s.page.evaluate("""() => [...document.querySelectorAll('#fx-more .fx-frow')].filter(r => r.offsetParent).map(r => {
        const l = r.querySelector('.fx-lbl').getBoundingClientRect(), ch = [...r.querySelectorAll('.fx-chips label')].map(x => x.getBoundingClientRect().top);
        return [Math.round(l.left), ch.length ? Math.round(Math.max(...ch) - Math.min(...ch)) : 0, r.querySelector('.fx-lbl').textContent]; })""")
    s.note("fixtures: More filters labels in one column", None if geo and len({g[0] for g in geo}) == 1 else str(geo))
    if w >= 1280:
        s.note("fixtures: More filters options on one line", None if all(g[1] <= 4 for g in geo) else str([g for g in geo if g[1] > 4]))
    s.shot("fixtures_more_filters", w)
    # owner 2026-12-04 (N46): the IMPECT Form row is a filter like the others
    s.step("fixtures: IMPECT top 20% in 3+ of last 5", lambda p: p.locator('[data-g="iform"] label:has(input[value="i5"])').click(timeout=3000))
    s.note("fixtures: IMPECT form filter counted", None if "(1 on)" in s.page.inner_text("#fx-more-n") else s.page.inner_text("#fx-more-n"))
    s.step("fixtures: IMPECT filter off", lambda p: p.locator('[data-g="iform"] label:has(input[value="i5"])').click(timeout=3000))
    s.step("fixtures: U23", lambda p: p.locator('[data-g="age"] label:has(input[value="23"])').click(timeout=3000))
    s.note("fixtures: filter count shown", None if "(1 on)" in s.page.inner_text("#fx-more-n") else s.page.inner_text("#fx-more-n"))
    if s.page.locator("#fx-clear").count():
        s.step("fixtures: Clear filters", lambda p: p.locator("#fx-clear").click(timeout=3000))
    s.note("fixtures: Clear filters shows every game again", None if s.page.locator("#fx-list .fx-row").count() == total else "not all back")
    # owner 2026-11-27: one day
    s.step("fixtures: open Days", lambda p: p.locator("#fx-day-btn").click(timeout=3000))
    first_day = s.page.locator("#fx-day-list input").first
    if first_day.count():
        d = first_day.get_attribute("value")
        s.step("fixtures: tick the first day", lambda p: first_day.check(timeout=3000))
        n_day = s.page.locator("#fx-list .fx-day").count()
        s.note("fixtures: one day shows one day's games", None if n_day == 1 else f"{n_day} day headings")
        s.page.keyboard.press("Escape")
        if s.page.locator("#fx-clear").count():
            s.step("fixtures: Clear filters", lambda p: p.locator("#fx-clear").click(timeout=3000))
        s.note("fixtures: Clear resets Days", None if s.page.inner_text("#fx-day-btn") == "All days" else s.page.inner_text("#fx-day-btn"))
    # owner 2026-11-27: several regions at once
    s.step("fixtures: open Regions", lambda p: p.locator("#fx-region-btn").click(timeout=3000))
    boxes = s.page.locator("#fx-region-list input")
    if boxes.count() >= 2:
        s.step("fixtures: tick Scotland", lambda p: p.locator('#fx-region-list input[value="Scotland"]').check(timeout=3000))
        s.step("fixtures: tick London & South East", lambda p: p.locator('#fx-region-list input[value="London & South East"]').check(timeout=3000))
        s.note("fixtures: Regions shows two ticked", None if s.page.inner_text("#fx-region-btn") == "2 regions" else s.page.inner_text("#fx-region-btn"))
        # every game left is played in one of the two (or has no region: never hidden)
        wrong = s.page.evaluate("""() => [...document.querySelectorAll('#fx-list .fx-row .fx-where')].map(e => e.textContent)
            .filter(t => { const venue = (t.split(' · ')[1] || '').split(' / ')[0];
                           return !['Scotland', 'London & South East', 'Region unknown'].includes(venue); })""")
        s.note("fixtures: two regions show only their games", None if not wrong else str(wrong[:3]))
        s.page.keyboard.press("Escape")
        s.note("fixtures: Escape closes the list", None if s.page.locator("#fx-region-pop").is_hidden() else "still open")
        if s.page.locator("#fx-clear").count():
            s.step("fixtures: Clear filters", lambda p: p.locator("#fx-clear").click(timeout=3000))
        s.note("fixtures: Clear resets Regions", None if s.page.inner_text("#fx-region-btn") == "All regions" else s.page.inner_text("#fx-region-btn"))
    # owner 2026-11-27: a one-choice filter can be cleared by clicking it again
    s.step("fixtures: tick 2 matching players", lambda p: p.locator('[data-g="least"] label:has(input[value="2"])').click(timeout=3000))
    s.step("fixtures: untick 2 matching players", lambda p: p.locator('[data-g="least"] label:has(input[value="2"])').click(timeout=3000))
    s.note("fixtures: 'at least' can be cleared", None if not s.page.locator('[data-g="least"] input:checked').count() else "still ticked")
    s.step("fixtures: By scout", lambda p: p.locator('#fx-by [data-b="scout"]').click(timeout=3000))
    s.note("fixtures: By scout groups games by scout", None if s.page.locator("#fx-list .fx-scout-h").count() else "no scout groups")
    s.note("fixtures: By scout uses game rows", None if s.page.locator("#fx-list table.fx-bys tr.fx-row").count() else "no game rows")
    days = s.page.locator("#fx-list table.fx-bys tr.fx-row td.fx-time").first.inner_text() if s.page.locator("#fx-list table.fx-bys tr.fx-row").count() else ""
    s.note("fixtures: By scout rows show the day", None if "\n" in days else repr(days))
    if s.page.locator("#fx-list table.fx-bys tr.fx-row").count():
        s.step("fixtures: open a By scout game", lambda p: p.locator("#fx-list table.fx-bys tr.fx-row").first.click(timeout=3000))
        s.note("fixtures: a By scout game opens like By game", None if s.page.locator("#fx-list table.fx-bys tr.fx-open table.fx-ps").count() else "no player table")
    s.shot("fixtures_by_scout", w, full=True)
    s.step("fixtures: By player", lambda p: p.locator('#fx-by [data-b="player"]').click(timeout=3000))
    heads = s.page.locator("#fx-list table.fx-ps th").all_inner_texts()
    s.note("fixtures: By player lists each player's next game", None if "Next game" in heads else str(heads))
    s.shot("fixtures_by_player", w, full=True)


def fixtures_remembers(s, w):
    """Owner 2026-11-27: filters survive leaving Fixtures and coming back by the menu link."""
    s.goto("/fixtures", check=False)
    if not _fx_ready(s):
        return s.note("fixtures: remembers", skipped="no fixtures here")
    s.step("fixtures: Next 14 days", lambda p: p.locator('#fx-win [data-w="14"]').click(timeout=3000))
    _fx_ready(s)
    s.step("fixtures: In form view", lambda p: p.locator('#fx-views [data-v="form"]').click(timeout=3000))
    s.step("fixtures: More filters", lambda p: p.locator("#fx-more summary").click(timeout=3000))
    s.step("fixtures: U23", lambda p: p.locator('[data-g="age"] label:has(input[value="23"])').click(timeout=3000))
    s.step("fixtures: open Regions", lambda p: p.locator("#fx-region-btn").click(timeout=3000))
    s.step("fixtures: tick Scotland", lambda p: p.locator('#fx-region-list input[value="Scotland"]').check(timeout=3000))
    s.page.keyboard.press("Escape")
    url = s.page.url
    _nav_round_trip(s, "fixtures", "/fixtures")      # away and back by the menu links
    _fx_ready(s)
    s.page.wait_for_timeout(300)
    kept = s.page.evaluate("""() => [document.querySelector('#fx-win [aria-pressed="true"]')?.dataset.w,
        document.querySelector('#fx-views [aria-pressed="true"]')?.dataset.v,
        document.querySelector('[data-g="age"] input[value="23"]').checked,
        document.querySelector('#fx-region-btn').textContent]""")
    s.note("fixtures: filters kept after leaving and coming back", None if kept == ["14", "form", True, "Scotland"] else f"{kept} | before {url} | after {s.page.url}")
    if s.page.locator("#fx-clear").count():
        s.step("fixtures: Clear filters", lambda p: p.locator("#fx-clear").click(timeout=3000))
    s.step("fixtures: back to Next 7 days", lambda p: p.locator('#fx-win [data-w="7"]').click(timeout=3000))


def fixtures_player_link_and_past(s, w):
    """A player's name opens his page (and its back link returns here); Past games lists the
    games played with their scout reports; Excel downloads a workbook."""
    s.goto("/fixtures", check=False)
    if not _fx_ready(s):
        return s.note("fixtures: links", skipped="no fixtures here")
    href = s.page.evaluate("() => document.querySelector('tr.fx-open a.fx-pl')?.getAttribute('href') || ''")
    s.note("fixtures: player name links to his page", None if href.startswith("/player/") and "back=%2Ffixtures" in href else href)
    x = s.page.evaluate("() => document.querySelector('#fx-xl')?.href || ''")
    r = s.page.request.get(x) if x else None
    s.note("fixtures: Excel downloads a workbook", None if r is not None and r.status == 200 and r.body()[:2] == b"PK" else str(r.status if r else "no link"))
    # owner 2026-11-27: the Excel covers only what the filters show, split by region
    s.step("fixtures: In form view", lambda p: p.locator('#fx-views [data-v="form"]').click(timeout=3000))
    shown = s.page.locator("#fx-list .fx-row").count()
    x2 = s.page.evaluate("() => document.querySelector('#fx-xl')?.href || ''")
    r2 = s.page.request.get(x2) if x2 else None
    ok = r2 is not None and r2.status == 200 and r2.body()[:2] == b"PK"
    if ok:
        (s.out / "fixtures_in_form.xlsx").write_bytes(r2.body())
        import io
        import re as _re
        import zipfile
        (s.out / "fixtures_in_form.xlsx").write_bytes(r2.body())
        z = zipfile.ZipFile(io.BytesIO(r2.body()))
        sheets = _re.findall(r'<sheet [^>]*name="([^"]+)"', z.read("xl/workbook.xml").decode())
        strings = " ".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xml"))
        rows = sum(1 for n in _re.findall(r'<row r="(\d+)"', z.read("xl/worksheets/sheet1.xml").decode()) if int(n) >= 4)
        s.note("fixtures: Excel has only the filtered games", None if rows == shown else f"{rows} in Excel, {shown} shown")
        s.note("fixtures: Excel names the filters", None if "Filters: Next 7 days; In form" in strings else "filters line missing")
        s.note("fixtures: Excel has a sheet per region", None if sheets[0] == "Games" and len(sheets) >= 2 else str(sheets))
    else:
        s.note("fixtures: filtered Excel downloads", str(r2.status if r2 else "no link"))
    # owner 2026-12-07 (N65): Past games, then how far back (21 days: the local copy's games stop in Nov)
    s.step("fixtures: Past games", lambda p: p.locator('#fx-win [data-w="past7"]').click(timeout=3000))
    _fx_ready(s)
    s.note("fixtures: Past games offers 7 / 14 / 21 days", None if s.page.locator("#fx-days").is_visible()
           and s.page.locator("#fx-days button").all_inner_texts() == ["7 days", "14 days", "21 days"] else "days choice missing")
    s.step("fixtures: Past 21 days", lambda p: p.locator('#fx-days [data-d="past"]').click(timeout=3000))
    _fx_ready(s)
    summ = s.page.inner_text("#fx-summary")
    s.note("fixtures: summary says Past 21 days, covered, reports", None if summ.startswith("Past 21 days:") and "covered" in summ else summ)
    s.note("fixtures: past games listed", None if s.page.locator("#fx-list .fx-row").count() else "none")
    s.note("fixtures: past has no views", None if s.page.locator("#fx-views").is_hidden() else "views shown")
    key = s.page.inner_text("#fx-key")
    s.note("fixtures: past explains Standout, no Missed", None if key.startswith("Standout = a Top game") and "Missed" not in key else key)
    s.note("fixtures: no Missed anywhere (owner 2026-12-04)", None if "Missed" not in s.page.inner_text("#fx-list") else "Missed shown")
    # owner 2026-11-27 (option A): each played game says who covered it and who stood out
    cov = s.page.locator("#fx-list .fx-row .fx-who").all_inner_texts()
    s.note("fixtures: past games say who covered them", None if cov and all(t.startswith(("Covered by", "Assigned:", "Not covered")) for t in cov) else str(cov[:3]))
    first = s.page.locator("#fx-list .fx-row").first
    if first.count():
        s.step("fixtures: open a past game", lambda p: first.click(timeout=3000))
        subs = s.page.locator("tr.fx-open .fx-sub").all_inner_texts()
        s.note("fixtures: a past game shows reports and standouts", None if len(subs) == 2 and subs[1].startswith("Standouts") else str(subs))
    s.shot("fixtures_past", w, full=True)
    # owner 2026-12-04: By scout = the By game rows under each scout, opened the same way; a past
    # game under a scout shows his reports and the standouts not reported
    s.step("fixtures: past By scout", lambda p: p.locator('#fx-by [data-b="scout"]').click(timeout=3000))
    s.note("fixtures: past By scout uses game rows", None if s.page.locator("#fx-list table.fx-bys tr.fx-row").count() else "no game rows")
    # owner 2026-12-07 (N65): Covered only, OFF by default (nothing hidden without asking); on hides
    # the not-covered games
    groups = lambda: s.page.locator("#fx-list .fx-scout-h b").all_inner_texts()
    s.note("fixtures: Covered only is off by default", None if s.page.locator("#fx-cov").is_visible()
           and s.page.get_attribute("#fx-cov", "aria-checked") == "false" else "switch missing or on")
    s.note("fixtures: Covered only off shows Not covered", None if "Not covered" in groups() else str(groups()))
    s.step("fixtures: Covered only on", lambda p: p.locator("#fx-cov").click(timeout=3000))
    s.note("fixtures: Covered only on hides Not covered", None if s.page.get_attribute("#fx-cov", "aria-checked") == "true"
           and "Not covered" not in groups() else str(groups()))
    x3 = s.page.evaluate("() => document.querySelector('#fx-xl')?.href || ''")
    r3 = s.page.request.get(x3) if x3 else None
    if r3 is not None and r3.status == 200 and r3.body()[:2] == b"PK":
        import io
        import re as _re
        import zipfile
        (s.out / "fixtures_past_by_scout.xlsx").write_bytes(r3.body())
        z = zipfile.ZipFile(io.BytesIO(r3.body()))
        sheets = _re.findall(r'<sheet [^>]*name="([^"]+)"', z.read("xl/workbook.xml").decode())
        s.note("fixtures: past Excel has a Reports sheet", None if sheets[:2] == ["Games", "Reports"] else str(sheets))
    else:
        s.note("fixtures: past Excel downloads", str(r3.status if r3 else "no link"))
    s.step("fixtures: Covered only off again", lambda p: p.locator("#fx-cov").click(timeout=3000))
    first_scout = s.page.evaluate("() => { const h = document.querySelector('#fx-list .fx-scout-h b'); return h ? h.textContent : ''; }")
    if first_scout and first_scout != "Not covered":
        s.step("fixtures: open a scout's past game", lambda p: p.locator("#fx-list table.fx-bys").first.locator("tr.fx-row").first.click(timeout=3000))
        subs = [t.split(" (")[0] for t in s.page.locator("#fx-list table.fx-bys").first.locator("tr.fx-open .fx-sub").all_inner_texts()]
        s.note("fixtures: a scout's past game shows his reports and standouts not reported",
               None if subs == ["His reports from this game", "Standouts not reported"] else str(subs))
        heads = s.page.locator("#fx-list table.fx-bys").first.locator("tr.fx-open table.fx-ps").first.locator("th").all_inner_texts()
        s.note("fixtures: his reports show Verdict, Grade, Season and Game Overall", None
               if heads[:5] == ["Player", "Verdict", "Grade", "Season Overall", "Game Overall"] else str(heads))
        op = s.page.locator("#fx-list table.fx-bys").first.locator("tr.fx-open .fx-opn a").first
        oh = op.get_attribute("href") if op.count() else ""
        s.note("fixtures: Open report opens the full report", None if (oh or "").startswith("/scout-reports?open=") else str(oh))
    s.shot("fixtures_past_by_scout", w, full=True)
    s.step("fixtures: back to By game", lambda p: p.locator('#fx-by [data-b="game"]').click(timeout=3000))
    # owner 2026-12-04 (speed B): going back to a window already opened makes no new request
    reqs = []
    s.page.on("request", lambda r: reqs.append(r.url) if "/api/fixtures?" in r.url else None)
    s.step("fixtures: back to Next 7 days", lambda p: p.locator('#fx-win [data-w="7"]').click(timeout=3000))
    _fx_ready(s)
    s.step("fixtures: Past games again", lambda p: p.locator('#fx-win [data-w="past7"]').click(timeout=3000))
    _fx_ready(s)
    s.note("fixtures: windows kept, no reload on switching back", None if not reqs else str(reqs))
    s.step("fixtures: back to Next 7 days", lambda p: p.locator('#fx-win [data-w="7"]').click(timeout=3000))


def fixtures_scout_plan(s, w):
    """Owner 2026-11-30 (N33): assign a scout -> his priorities are pre-ticked; the Scout plan tab
    lists the game with its ticked players; the head of recruitment edits them there; one file
    per scout and one for all. The test assignment is removed at the end."""
    s.goto("/fixtures", check=False)
    if not _fx_ready(s):
        return s.note("fixtures: scout plan", skipped="no fixtures here")
    box = s.page.locator("tr.fx-row.open select.fx-assign").first
    if not box.count():
        return s.note("fixtures: scout plan", skipped="cannot assign here")
    key = box.get_attribute("data-as")
    prev = box.input_value()
    msg = lambda: s.page.evaluate("() => { const m = document.querySelector('#fx-msg'); return m && !m.hidden ? m.textContent : ''; }")
    # owner 2026-12-04: a greyed tick says why; every save says so
    grey = s.page.locator("tr.fx-open td.fx-wc[data-tip]").first
    if not prev and grey.count():
        s.step("fixtures: click a greyed tick", lambda p: grey.click(timeout=3000))
        s.note("fixtures: greyed tick says Assign a scout first", None if "Assign a scout first" in msg() else f"got {msg()!r}")
    # owner 2026-12-04 (N51): a drop-down of the report scouts, ending "Assign a new scout…"
    opts = box.locator("option").all_inner_texts()
    s.note("fixtures: scout drop-down ends Assign a new scout…",
           None if opts and opts[-1] == "Assign a new scout…" and len(opts) > 2 else str(opts[:4] + opts[-1:]))
    def new_scout(p, sel, name):
        sel.select_option("__new__")
        nb = p.locator(f'#fx-list input.fx-assign[data-as="{key}"]').first
        nb.fill(name); nb.press("Enter")
    s.step("fixtures: assign a test scout", lambda p: new_scout(p, box, "Harness Scout"))
    s.page.wait_for_timeout(800)
    s.note("fixtures: assigning says Saved", None if msg().startswith("Saved: Harness Scout assigned to") else f"got {msg()!r}")
    s.shot("fixtures_saved_msg", w)
    # owner 2026-12-04 (N47): Live or Video once assigned; a new assignment starts Live
    live = s.page.locator(f'#fx-list [data-how="{key}"][data-v="Live"]').first
    s.note("fixtures: a new assignment starts Live", None if live.count() and live.get_attribute("aria-pressed") == "true" else "Live not pressed")
    s.step("fixtures: choose Video", lambda p: p.locator(f'#fx-list [data-how="{key}"][data-v="Video"]').first.click(timeout=3000))
    s.page.wait_for_timeout(600)
    s.note("fixtures: Video says Saved", None if msg().endswith(", Video") else f"got {msg()!r}")
    s.shot("fixtures_live_video", w)
    on = s.page.locator("tr.fx-open .fx-wc input:not([disabled])").count()
    s.note("fixtures: Watch ticks open once a scout is assigned", None if on else "ticks still disabled")
    if not prev and on:
        t = s.page.locator("tr.fx-open .fx-wc input:not([disabled])").first
        was, dw = t.is_checked(), t.get_attribute("data-w")
        s.step("fixtures: tick a player", lambda p: t.click(timeout=3000))
        s.page.wait_for_timeout(600)
        want = "removed from Harness Scout's list" if was else "Saved: Harness Scout to watch"
        s.note("fixtures: ticking says Saved", None if want in msg() else f"got {msg()!r}")
        t2 = s.page.locator(f'tr.fx-open .fx-wc input[data-w="{dw}"]').first
        s.step("fixtures: tick back", lambda p: t2.click(timeout=3000))
        s.page.wait_for_timeout(600)
    s.step("fixtures: Scout plan tab", lambda p: p.locator('#fx-tabs [data-t="plan"]').click(timeout=3000))
    s.note("fixtures: Scout plan lists the game", None if s.page.locator(f'.fx-plan-g [data-as="{key}"]').count() else "game not in plan")
    s.page.select_option("#fx-ps", "Harness Scout")
    s.page.wait_for_timeout(200)
    href = s.page.evaluate("() => document.querySelector('#fx-plan-one')?.href || ''")
    r = s.page.request.get(href) if href else None
    s.note("fixtures: a scout's file downloads", None if r is not None and r.status == 200 and r.body()[:2] == b"PK" else str(r.status if r else "no link"))
    r2 = s.page.request.get(s.page.evaluate("() => document.querySelector('#fx-plan-all').href"))
    s.note("fixtures: all scouts file downloads", None if r2.status == 200 and r2.body()[:2] == b"PK" else str(r2.status))
    s.step("fixtures: Edit players", lambda p: p.locator(f'.fx-plan-g [data-pe="{key}"]').click(timeout=3000))
    s.note("fixtures: Edit players shows Watch ticks", None if s.page.locator(".fx-plan-g .fx-wc input").count() else "no ticks")
    s.shot("fixtures_scout_plan", w, full=True)
    # owner 2026-12-04 (N42): changing the scout in Scout plan says so; Unassign is one click
    pb = s.page.locator(f'.fx-plan-g [data-as="{key}"]')
    s.step("fixtures: change the scout in Scout plan", lambda p: new_scout(p, pb, "Harness Scout 2"))
    s.page.wait_for_timeout(800)
    s.note("fixtures: Scout plan change says Saved", None if msg().startswith("Saved: Harness Scout 2 assigned to") else f"got {msg()!r}")
    if not prev:
        s.step("fixtures: Unassign in Scout plan", lambda p: p.locator(f'.fx-plan-g [data-un="{key}"]').click(timeout=3000))
        s.page.wait_for_timeout(800)
        s.note("fixtures: Unassign says unassigned", None if msg().endswith("unassigned") else f"got {msg()!r}")
        s.note("fixtures: unassigned game leaves Scout plan", None if not s.page.locator(f'.fx-plan-g [data-as="{key}"]').count() else "still listed")
    else:   # put it back as it was
        pb = s.page.locator(f'.fx-plan-g [data-as="{key}"]')
        s.step("fixtures: put the scout back", lambda p: pb.select_option(prev))
        s.page.wait_for_timeout(800)
    s.step("fixtures: back to All games", lambda p: p.locator('#fx-tabs [data-t="all"]').click(timeout=3000))

def fixtures_add_remove(s, w):
    """Owner 2026-12-04 (N42): adding a game says Added; Remove asks first (Cancel keeps it);
    Remove says Removed; the open game stays open after a save. The test game is removed."""
    import datetime as _dt
    s.goto("/fixtures", check=False)
    if not _fx_ready(s):
        return s.note("fixtures: add and remove", skipped="no fixtures here")
    msg = lambda: s.page.evaluate("() => { const m = document.querySelector('#fx-msg'); return m && !m.hidden ? m.textContent : ''; }")
    day = (_dt.date.today() + _dt.timedelta(days=2)).isoformat()
    s.step("fixtures: open Add a game", lambda p: p.locator("#fx-add-open").click(timeout=3000))
    def fill(p):
        p.fill("#fx-add-date", day); p.fill("#fx-add-time", "15:00")
        p.fill("#fx-add-home", "Harness Home"); p.fill("#fx-add-away", "Harness Away")
        p.locator('#fx-add button[type="submit"]').click(timeout=3000)
    s.step("fixtures: add a test game", fill)
    s.page.wait_for_timeout(1500)
    s.note("fixtures: adding says Added", None if msg().startswith("Added: Harness Home v Harness Away") else f"got {msg()!r}")
    if s.page.locator("#fx-clear").count():    # earlier scenarios may leave filters on
        s.step("fixtures: clear filters", lambda p: p.locator("#fx-clear").click(timeout=3000))
    row = s.page.locator('tr.fx-row:has-text("Harness Home")').first
    if not row.count():
        return s.note("fixtures: added game listed", "not listed; remove it by hand")
    if "open" not in (row.get_attribute("class") or ""):
        s.step("fixtures: open the test game", lambda p: row.click(timeout=3000))
    # owner 2026-12-04 (option A): a pill on the row; one Leagues option lists every hand-added game
    wh = row.locator(".fx-where").inner_text()
    s.note("fixtures: grey line has no added-by-hand text", None if "added by hand" not in wh.lower() else f"got {wh!r}")
    s.note("fixtures: Added by hand pill on the row", None if row.locator(".fx-pill.hand").count() else "no pill")
    s.step("fixtures: open Leagues", lambda p: p.locator("#fx-lg-btn").click(timeout=3000))
    opt = s.page.locator('#fx-lg-list label:has(input[value="Added by hand"])')
    s.note("fixtures: Leagues lists Added by hand first", None if opt.count() and s.page.locator("#fx-lg-list label").first.inner_text().startswith("Added by hand") else "not first")
    if opt.count():
        s.step("fixtures: pick Added by hand", lambda p: opt.click(timeout=3000))
        n = s.page.locator("#fx-list tr.fx-row").count()
        s.note("fixtures: Added by hand shows only hand-added games", None if n and n == s.page.locator("#fx-list tr.fx-row .fx-pill.hand").count() else f"{n} rows")
        s.shot("fixtures_added_by_hand", w)
        s.step("fixtures: all leagues again", lambda p: p.locator('#fx-lg-pop [data-all="fx-lg"]').click(timeout=3000))
    s.page.keyboard.press("Escape"); s.page.mouse.click(5, 5)
    row = s.page.locator('tr.fx-row:has-text("Harness Home")').first
    if "open" not in (row.get_attribute("class") or ""):
        s.step("fixtures: open the test game again", lambda p: row.click(timeout=3000))
    s.step("fixtures: Remove this game", lambda p: p.locator("tr.fx-open [data-rm]").first.click(timeout=3000))
    ask = s.page.locator("tr.fx-open .fx-rmask").first
    s.note("fixtures: Remove asks first", None if ask.count() and "Remove Harness Home v Harness Away?" in ask.inner_text() else "no question")
    s.shot("fixtures_remove_ask", w)
    s.step("fixtures: Cancel", lambda p: p.locator("tr.fx-open [data-rmno]").first.click(timeout=3000))
    s.note("fixtures: Cancel keeps the game", None if s.page.locator('tr.fx-row:has-text("Harness Home")').count() else "game gone")
    hand = lambda: s.page.evaluate("() => [...document.querySelectorAll('#fx-list tr.fx-row')].filter(r => r.textContent.includes('Harness Home')).length")
    n0 = hand()
    s.step("fixtures: Remove this game again", lambda p: p.locator("tr.fx-open [data-rm]").first.click(timeout=3000))
    s.step("fixtures: confirm Remove", lambda p: p.locator("tr.fx-open [data-rmyes]").first.click(timeout=3000))
    s.page.wait_for_timeout(1500)
    s.note("fixtures: removing says Removed", None if msg().startswith("Removed: Harness Home v Harness Away") else f"got {msg()!r}")
    n1 = hand()
    s.note("fixtures: removed game gone", None if n1 == n0 - 1 else f"{n0} test games before, {n1} after")
    for _ in range(5):    # any test game an interrupted earlier run left behind
        left = s.page.locator('tr.fx-row:has-text("Harness Home")').first
        if not left.count():
            break
        if "open" not in (left.get_attribute("class") or ""):
            left.click(timeout=3000)
        s.page.locator("tr.fx-open [data-rm]").first.click(timeout=3000)
        s.page.locator("tr.fx-open [data-rmyes]").first.click(timeout=3000)
        s.page.wait_for_timeout(1500)
    s.note("fixtures: no Loading after a save", None if not s.page.locator('#fx-list:has-text("Loading…")').count() else "Loading shown")

PAGES = {
    "home": {"path": "/", "exercise": False, "scenarios": [home_first_view, nav_no_assess]},
    "players": {"path": "/players", "exercise": False, "scenarios": [
        players_first_view, players_layout_widths, players_more_reset, players_fits_card, players_exercise_controls, players_position_season_open_back,
        players_filter_open_back, players_leagues, players_chip_remove,
        players_search_other_position, players_clear_search, players_sort, players_money,
        players_metric_filters, players_scout_verdicts, players_download, players_history_and_url, players_remembers,
        players_form_filter]},
    "card": {"path": "/player/39154/5/318", "exercise": True, "scenarios": [
        card_no_assess, card_back_link, card_money_switch, card_rank_as, card_zones, card_squad_season,
        card_watchlist, card_radars, card_rated_tables, card_extra_tables, card_strengths_no_overlap, card_redesign,
        card_other_players, card_similar, card_generate_report, card_game_performances, card_game_performances_empty, card_unranked_player]},
    "compare": {"path": "/compare?season=318&position=Winger", "exercise": True, "scenarios": [
        compare_three_players_every_width, compare_defaults_fill_the_url,
        compare_position_season_back_forward, compare_pick_from_pool_list,
        compare_search_this_position_only, compare_none_in_c, compare_name_opens_card,
        compare_zones_and_money, compare_special_cases, compare_more_filters, compare_radars,
        compare_remembers_players, compare_download]},
    "report": {"path": REPORT_BASE, "exercise": True, "scenarios": [
        report_empty_state, report_cases, report_search_pick, report_scout_verdicts,
        report_empty_search_lists, report_form_live, report_downloads, report_download_fits,
        report_season_switch, report_history_and_url, report_layout_widths, report_radar,
        report_one_sheet, report_draft, report_remembers]},
    "squads": {"path": "/squads", "exercise": False, "scenarios": [
        squads_first_view, squads_markers, squads_layout_widths, squads_exercise_controls,
        squads_league_club, squads_club_search, squads_open_back, squads_views, squads_filters_url,
        squads_rating_sort, squads_thin_note, squads_row_message, squads_search,
        squads_scroll_draws_more, squads_download, squads_history_and_url,
        squads_remembers]},
    "scout-reports": {"path": "/scout-reports", "exercise": True, "scenarios": [
        scout_first_view, scout_filters_url, scout_squad_role, scout_search_and_age, scout_by_club, scout_tabs, scout_list_height, scout_open_report,
        scout_name_opens_card, scout_sort, scout_remembers]},
    "fixtures": {"path": "/fixtures", "exercise": False, "scenarios": [
        fixtures_first_view, fixtures_views_and_filters, fixtures_player_link_and_past, fixtures_remembers, fixtures_scout_plan, fixtures_add_remove]},
    "watchlist": {"path": "/watchlist", "exercise": True, "scenarios": [
        watchlist_first_view, watchlist_filters, watchlist_editor, watchlist_suggestions,
        watchlist_name_opens_card, watchlist_download, watchlist_remembers]},
    "physical": {"path": "/physical", "exercise": False, "scenarios": [
        physical_first_view, physical_exercise_controls, physical_layout_widths, physical_filters_back_forward,
        physical_no_data_season, physical_thin_pool, physical_show_all_and_orient,
        physical_scatter_axes, physical_squad_sort, physical_name_opens_card, physical_additions,
        physical_squad_download, physical_performance_view, physical_two_metrics,
        physical_reversed_axis, physical_min_minutes, physical_goalkeeper_row, physical_remembers,
        physical_find_lists_players, info_bar_dates]},
    "club-vs-league": {"path": "/club-vs-league", "exercise": True, "scenarios": [club_vs_league, club_vs_league_gap_closed, club_vs_league_pick_player, club_vs_league_phase_and_example, club_vs_league_sort_every_column, club_vs_league_remembers,
        club_vs_league_gc_one_decimal]},
    "similar": {"path": "/similar/52123/4/319", "exercise": True, "scenarios": [similar_page, similar_search]},
    "rating-reference": {"path": "/rating-reference", "exercise": True, "scenarios": [reference_rating]},
    "playing-styles": {"path": "/playing-styles", "exercise": True, "scenarios": [reference_styles]},
    "glossary": {"path": "/glossary", "exercise": True, "scenarios": [reference_glossary]},
    "users": {"path": "/users", "exercise": True, "scenarios": [users_first_view]},
}
