"""Home = the weekly briefing (owner 2026-12-04, N35 / N47 / N48; artifact "Home: Weekly
Briefing"). For everyone but scouts: the previous week's scouting -- games covered, every report
by match date, Sign verdicts, standouts not on our radar -- and the coming week's assigned games.
A scout sees only his own coming games.

Scout input and data are shown side by side, never combined: "Overall" is the season rating
(objective_composite), "Game Overall" the club per-game score, "grade" the scout's own
Performance Grade (A best, D lowest). Plain data in, plain data out (no database here)."""
from __future__ import annotations

import datetime as dt
import re

import pandas as pd

# the verdicts in the order the sheet uses; anything else follows
VERDICTS = ["Sign", "Monitor Priority", "Monitor", "Don't sign", "Unrealistic Player: Wages / Fee", "LOFC Player"]
GRADES = {"A": 0, "B": 1, "C": 2, "D": 3}
GROUPS = ["Goalkeepers", "Defenders", "Midfielders", "Forwards", "Other"]
PRIORITY = ("Sign", "Monitor Priority")


def previous_range(today: dt.date, weeks: int) -> tuple[dt.date, dt.date]:
    """The 7 (or 14) days before today: no gap and no overlap with the coming week, which
    starts today (Fixtures' Next 7 / 14 days)."""
    end = today - dt.timedelta(days=1)
    return end - dt.timedelta(days=7 * weeks - 1), end


def group_of(pos) -> str:
    """A position -- ours ("Centre Back") or the scout's code ("LCB") -- in four groups."""
    p = str(pos or "").split(" / ")[0].strip()
    if not p:
        return "Other"
    if re.search(r"Goalkeeper", p) or re.fullmatch(r"GK", p):
        return "Goalkeepers"
    if re.search(r"Back", p) or re.fullmatch(r"[LR]?(CB|B|WB)", p):
        return "Defenders"
    if re.search(r"Mid", p) or re.fullmatch(r"C?DM|CM|C?AM|[LR]M", p):
        return "Midfielders"
    if re.search(r"Forward|Winger", p) or re.fullmatch(r"[LR]W|CF|ST|SS", p):
        return "Forwards"
    return "Other"


def _day(v) -> str | None:
    return None if v is None or pd.isna(v) else str(pd.Timestamp(v).date())


def _pid(v) -> str | None:
    return None if v is None or pd.isna(v) else str(int(v))


def _scout_pos(v) -> str:
    if isinstance(v, (list, tuple)):
        return " / ".join(str(x) for x in v if x)
    return str(v or "")


def _vrank(v) -> int:
    return VERDICTS.index(v) if v in VERDICTS else len(VERDICTS)


def _grank(g) -> int:
    return GRADES.get(g, 9)


def match_of(game: dict, fixtures: list) -> dict | None:
    """The played match a covered game was: same date (a day either side, as Fixtures does) and
    both clubs, in order (the scout sheet's names differ from Impect's: `same_team`)."""
    from lofc.core.fixtures import same_team
    if not game.get("d"):
        return None
    day = dt.date.fromisoformat(game["d"])
    for m in fixtures:
        if abs((dt.date.fromisoformat(str(m["d"])[:10]) - day).days) <= 1 \
                and same_team(game["h"], m["h"]) and same_team(game["a"], m["a"]):
            return m
    return None


def previous(reports: pd.DataFrame, players: dict, game_pct: dict, stand: list, start: dt.date, end: dt.date,
             fixtures: list | None = None) -> dict:
    """The previous week. `reports`: scout_reports rows; `players`: player id (str) -> {ov, pos};
    `game_pct`: (match key, player id) -> his club per-game "better than %" in that game. Found
    through the match the game is linked to (a day either side), never the report's own date:
    a report dated a day off left whole games blank (owner 2026-12-07);
    `stand`: Top games by players off our radar ({pid, n, pos, lg, pct, d, h, a, key, ...});
    `fixtures`: the played matches ({key, d, h, a, hg, ag}), to link each covered game to its
    match for the day view (owner 2026-12-07, 7f): its score and the Top games in it."""
    a, b = str(start), str(end)
    rows = []
    linked: dict = {}           # (date, home, away) -> the match key, worked out once per game

    def key_of(d, h, aw):
        k = (d, h, aw)
        if k not in linked:
            m = match_of({"d": d, "h": h, "a": aw}, fixtures or []) if d else None
            linked[k] = m["key"] if m else None
        return linked[k]

    for x in reports.to_dict("records"):
        pid = _pid(x.get("player_id"))
        p = players.get(pid) or {}
        d = _day(x.get("fixture_date"))
        mk = key_of(d, x.get("home_team") or "", x.get("away_team") or "") if pid else None
        rows.append({"sid": str(x["submission_id"]), "s": x.get("scout") or "", "o": x.get("observation") or "",
                     "n": x.get("player_name") or "", "pid": pid, "club": x.get("club_name") or "",
                     "h": x.get("home_team") or "", "a": x.get("away_team") or "", "d": d, "sub": _day(x.get("submitted_at")),
                     "v": x.get("verdict"), "g": x.get("grade") or None,
                     "pos": p.get("pos") or _scout_pos(x.get("positions_played")),
                     "ov": p.get("ov"), "gm": game_pct.get((mk, int(pid))) if pid and mk else None})
    R = [r for r in rows if r["d"] and a <= r["d"] <= b]
    late = sum(1 for r in rows if r["d"] and r["d"] < a and r["sub"] and a <= r["sub"] <= b)

    games: dict = {}
    for r in sorted(R, key=lambda r: (r["d"], r["s"], r["h"])):
        g = games.setdefault((r["d"], r["h"], r["a"], r["s"]), {"d": r["d"], "h": r["h"], "a": r["a"], "s": r["s"],
                                                               "o": r["o"], "ps": []})
        g["ps"].append({"n": r["n"], "g": r["g"], "v": r["v"], "sid": r["sid"], "pos": r["pos"], "ov": r["ov"],
                        "gm": r["gm"], "club": r["club"]})
    G = list(games.values())
    for g in G:
        m = match_of(g, fixtures or [])
        g["key"] = m["key"] if m else None
        g["lg"] = m.get("lg") if m else None
        g["sc"] = f'{int(m["hg"])} : {int(m["ag"])}' if m and m.get("hg") is not None and m.get("ag") is not None \
            and not (pd.isna(m["hg"]) or pd.isna(m["ag"])) else None
    live = sum(1 for g in G if g["o"] == "Live")

    vc: dict = {}
    for r in R:
        if r["v"]:
            vc[r["v"]] = vc.get(r["v"], 0) + 1
    verdicts = [{"v": v, "n": n} for v, n in sorted(vc.items(), key=lambda kv: (_vrank(kv[0]), kv[0]))]

    # one card per player (owner 2026-12-04): his best grade, how many Sign reports, by whom
    cards: dict = {}
    for r in sorted((r for r in R if r["v"] == "Sign"), key=lambda r: (_grank(r["g"]), r["d"])):
        k = r["pid"] or f"{r['n'].lower()}|{r['club'].lower()}"
        c = cards.get(k)
        if c is None:
            cards[k] = c = {**r, "signs": 0, "scouts": set()}
        c["signs"] += 1
        c["scouts"].add(r["s"])
    hl = sorted(cards.values(), key=lambda c: (_grank(c["g"]), -c["signs"], -(c["ov"] or 0)))
    for c in hl:
        c["scouts"] = sorted(c["scouts"])

    groups: dict = {}
    for r in R:
        groups.setdefault(group_of(r["pos"]), []).append(r)
    by_pos = [{"group": k, "rows": sorted(groups[k], key=lambda r: (_vrank(r["v"]), _grank(r["g"]), r["n"]))}
              for k in GROUPS if k in groups]

    best: dict = {}
    for s in stand:
        if not (a <= s["d"] <= b):
            continue
        x = best.get(s["pid"])
        if x is None:
            best[s["pid"]] = x = {**s, "tops": 0, "best": -1}
        x["tops"] += 1
        if s["pct"] > x["best"]:
            x.update({k: s[k] for k in ("d", "h", "a")}, best=s["pct"])
    standouts = sorted(best.values(), key=lambda x: (-(x["tops"] > 1), -x["best"], x["n"]))
    for x in standouts:
        x.pop("pct", None)

    day_stand = sorted((x for x in stand if a <= x["d"] <= b), key=lambda x: (-x["pct"], x["n"]))

    return {"day_stand": day_stand, "start": a, "end": b, "figures": {"live": live, "video": len(G) - live, "reports": len(R),
                                              "sign": vc.get("Sign", 0)},
            "verdicts": verdicts, "late": late, "highlighted": hl, "games": G, "players": by_pos,
            "standouts": standouts}


def upcoming(games: list, players: dict) -> dict:
    """The coming week: ASSIGNED games only (owner 2026-12-04), each with its scout, Live or
    Video and who to watch -- the players ticked for him; before any ticks, the watchlist and
    Sign / Monitor Priority players of the two clubs."""
    out = []
    for g in games:
        if not g.get("scout"):
            continue
        ticked = [str(p) for p in g.get("watch") or []]
        if ticked:
            ps = [(pid, players[pid]) for pid in ticked if pid in players]
        else:
            ps = [(pid, p) for pid, p in players.items()
                  if p.get("sq") in (g.get("hs"), g.get("as")) and (p.get("watch") or p.get("pri"))]
        ps.sort(key=lambda t: (not t[1].get("watch"), not t[1].get("pri"), t[1].get("n") or ""))
        out.append({"key": g["key"], "at": g["at"], "home": g["home"], "away": g["away"], "lg": g.get("lg"),
                    "scout": g["scout"], "how": g.get("how"),
                    "p": [{"id": pid, "n": p.get("n"), "pos": p.get("pos"), "watch": p.get("watch"),
                           "v": next((r.get("v") for r in p.get("rep") or [] if r.get("v") in PRIORITY), None)}
                          for pid, p in ps]})
    live = sum(1 for g in out if g["how"] == "Live")
    video = sum(1 for g in out if g["how"] == "Video")
    return {"figures": {"assigned": len(out), "live": live, "video": video}, "games": out}
