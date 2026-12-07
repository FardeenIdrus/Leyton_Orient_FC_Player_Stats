"""Home = the weekly briefing (owner 2026-12-04, N35 / N47 / N48): the landing page after login.

    GET /                          the page
    GET /api/home?view=prev|next&weeks=1|2
        prev: the previous 7 / 14 days' scouting (not for scouts: 403)
        next: the coming 7 / 14 days' ASSIGNED games; a scout gets only his own

Built from the Fixtures data (`api.fixtures.build`) and the scout reports; assembled in
`core.home`. Scout input is shown beside the data, never combined with it."""
from __future__ import annotations

import datetime as dt

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse

from lofc.web.security import WebUser, current_user

router = APIRouter()
LONDON = "Europe/London"


def is_scout(user: WebUser) -> bool:
    return user.role == "scout"


def _today() -> dt.date:
    return pd.Timestamp.now(tz=LONDON).date()


def _reports(start: dt.date, end: dt.date) -> pd.DataFrame:
    """Reports on games in the range, and reports filed in it for earlier games."""
    from sqlalchemy import text
    from lofc.web.api import fixtures as fxa
    return pd.read_sql(text(
        "SELECT submission_id, scout, observation, player_name, player_id, club_name, home_team, away_team, "
        "fixture_date, submitted_at, verdict, grade, positions_played FROM scout_reports "
        "WHERE missing_since IS NULL AND ((fixture_date BETWEEN :a AND :b) OR (submitted_at BETWEEN :a AND :b))"),
        fxa._engine(), params={"a": start, "b": end})


def previous_data(weeks: int, user: WebUser, today: dt.date | None = None) -> dict:
    from lofc.core import home
    from lofc.web.api import fixtures as fxa
    today = today or _today()
    start, end = home.previous_range(today, weeks)
    data = fxa.build("past", user, full=True)
    P = data["players"]
    pct = {}            # (match key, player id) -> Game Overall: looked up through the linked match
    for g in data["games"]:
        for pid, v in (g.get("gp") or {}).items():
            pct[(g["key"], int(pid))] = v
    stand = []
    for g in data["games"]:
        for s in g.get("stand") or []:
            p = P.get(str(s["pid"]))
            if not p or p.get("watch") or p.get("seen"):       # off our radar only
                continue
            stand.append({"pid": s["pid"], "n": p["n"], "pos": p.get("pos"), "age": p.get("age"), "pct": s["pct"],
                          "d": str(g["at"])[:10], "h": g["home"], "a": g["away"], "lg": g["lg"], "key": g["key"],
                          "club": (data["squads"].get(str(p["sq"])) or {}).get("name"), "lgid": p.get("lg"),
                          "season": data["season"]})
    # the played matches, to link each covered game to its match for the day view (7f)
    fixtures = [{"key": g["key"], "d": str(g["at"])[:10], "h": g["home"], "a": g["away"],
                 "hg": g.get("hg"), "ag": g.get("ag"), "lg": g.get("lg")} for g in data["games"]]
    out = home.previous(_reports(start, end), P, pct, stand, start, end, fixtures=fixtures)
    out["season"] = data["season"]
    return out


def next_data(weeks: int, user: WebUser) -> dict:
    from lofc.core import home
    from lofc.web.api import fixtures as fxa
    data = fxa.build("14" if weeks == 2 else "7", user, full=not is_scout(user))
    out = home.upcoming(data["games"], data["players"])
    start, end = fxa.window("14" if weeks == 2 else "7", pd.Timestamp(data["now"]))
    out.update(start=str(start.date()), end=str((end - pd.Timedelta(seconds=1)).date()))
    return out


@router.get("/api/home")
async def home_json(view: str = "prev", weeks: int = 1, user: WebUser = Depends(current_user)):
    if view not in ("prev", "next") or weeks not in (1, 2):
        raise HTTPException(status_code=400, detail="view prev or next; weeks 1 or 2")
    if view == "prev" and is_scout(user):
        raise HTTPException(status_code=403, detail="Scouts see their own coming games.")
    fn = previous_data if view == "prev" else next_data
    out = await run_in_threadpool(fn, weeks, user)
    return JSONResponse({"view": view, "weeks": weeks, "scout": is_scout(user), "me": user.full_name, **out})


def mount(app, render, shell) -> None:
    app.include_router(router)

    @app.get("/", include_in_schema=False, response_class=HTMLResponse)
    async def root(request: Request, user: WebUser = Depends(current_user)):
        from lofc.web import pages
        page = pages.Page("home", "/", "Home", "")
        return render(request, "home.html", **shell(request, user, "home", page=page, scout=is_scout(user)))
