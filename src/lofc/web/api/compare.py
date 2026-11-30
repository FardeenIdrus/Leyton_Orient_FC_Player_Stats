"""The Compare page: page shell + JSON endpoints. Every figure and word comes from
`lofc.core.compare` (the same `compare_view` the Streamlit page draws) over the same frames;
this module only turns the URL into a request and the result into JSON.

    GET /compare?season=&position=&leagues=&rank_as=&money=&a=&b=&c=    page shell
    GET /api/compare?(same)        the comparison (slots resolved; defaults filled)
    GET /api/compare/pool?(same)   the picker's list: the filtered pool, ranked
    GET /api/compare/search?season=&position=&q=   typed search, that position only (C5)

Slots are "<player_id>-<competition_id>" in the season of `season`, or of `a_season` /
`b_season` / `c_season` when that slot has its own (owner 2026-11-20). Filters are the Players
page's (`players.Query`), so Compare picks from the same pool (`core.players_pool.build_pool`).
"""
from __future__ import annotations

import collections
import logging
import threading
import time

import pandas as pd
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response

from lofc.core import compare as C
from lofc.core import webcache
from lofc.web.security import WebUser, current_user

router = APIRouter()
log = logging.getLogger("lofc.web.compare")
SLOTS = ("a", "b", "c")
_RENAME = {"Overall": "Composite", "Overall trend": "Composite trend"}   # owner: "Composite"
_RATING_ROWS = {"Overall", "Performance", "Physical"}


def parse_key(v) -> tuple[int, int] | None:
    """"39154-5" -> (39154, 5); anything else -> None (a stale URL still opens)."""
    try:
        p, c = str(v).split("-")
        return (int(p), int(c)) if p.isdigit() and c.isdigit() else None
    except (TypeError, ValueError):
        return None


def slot_keys(params, page_season: int, seasons) -> dict[str, tuple[int, int, int] | None]:
    """{slot: (player, competition, season)}: a slot's own season (`a_season`=318) when it
    names one we hold, else the page season -- so every old URL opens as it did."""
    out = {}
    for s in SLOTS:
        key = parse_key(params.get(s))
        own = params.get(f"{s}_season")
        own = int(own) if own is not None and str(own).isdigit() else None
        sid = own if own in set(int(x) for x in seasons) else int(page_season)
        out[s] = None if key is None else (key[0], key[1], sid)
    return out


# --- version-keyed copies of the loaders Compare reads (webcache: kept until the data changes,
# never unpickled per hit; the Streamlit page keeps its own st.cache loaders) ----------------
@webcache.versioned(maxsize=8)
def _sc_pcts(season_id: int):
    from lofc.dashboard import loaders as L
    return L.load_scorecard_percentiles(season_id)


@webcache.versioned(maxsize=8)
def _metric_values(season_id: int):
    from lofc.dashboard import loaders as L
    return L.load_metric_values(season_id)


@webcache.versioned(maxsize=8)
def _prev(season_id: int):
    from lofc.dashboard import loaders as L
    return L.load_previous_ratings(season_id)


@webcache.versioned(maxsize=8)
def _styles(season_id: int):
    from lofc.dashboard import loaders as L
    return L.load_style_labels(season_id)


@webcache.versioned(maxsize=8)
def _history(season_id: int):
    from lofc.dashboard import compare_tables as ct
    return ct.load_rating_history(season_id)


@webcache.versioned(maxsize=8)
def _candidates(season_id: int):
    from lofc.dashboard import loaders as L
    return L.load_candidates(1.0, season_id)


@webcache.versioned(maxsize=2)
def _scout_rows() -> pd.DataFrame:
    """Every live scout verdict (the table is small): the same rows `compare_tables.
    load_scout_verdicts` reads, without its 60 s TTL (the version tracks scout_reports)."""
    from lofc.dashboard import loaders as L
    try:
        return pd.read_sql("SELECT player_id, verdict FROM scout_reports "
                           "WHERE missing_since IS NULL", L.get_engine())
    except Exception:                                     # noqa: BLE001
        return pd.DataFrame(columns=["player_id", "verdict"])


def _scouts(pids: tuple[int, ...]) -> pd.DataFrame:
    rows = _scout_rows()
    return rows[rows["player_id"].isin([int(p) for p in pids])]


def _index(season_id: int) -> pd.DataFrame:
    """The season-wide search index (every position and league), as the Players search."""
    from lofc.core import players_pool as pp
    from lofc.dashboard import loaders as L
    return pp._search_index_for(L.data_version(with_scorecards=True), int(season_id))


@webcache.versioned(maxsize=8)
def _lookup(season_id: int) -> dict:
    """`C.index_lookup` of the season's search index plus (player, competition) -> label, kept
    per season: rebuilding them took ~0.3 s of every uncached Compare answer."""
    idx = _index(season_id)
    look = C.index_lookup(idx)
    look["label_of"] = {(p, c): lbl for (p, c, _s), lbl in look["by_key"].items()}
    look["key_of"] = {v: k for k, v in look["label_of"].items()}
    # (position, player) -> his competitions this season: a slot's season options
    pos_of: dict = {}
    for pos, pid, cid in zip(idx["position_group"].tolist(), idx["player_id"].astype(int).tolist(),
                             idx["competition_id"].astype(int).tolist()):
        pos_of.setdefault((pos, pid), []).append(cid)
    look["pos_of"] = pos_of
    return look


@webcache.versioned(maxsize=64)
def _orient(position: str, season_id: int, exclude: tuple[int, ...] = ()):
    """Median percentiles of our current players at `position` RATED IN LEAGUE ONE that season
    (the line is only drawn beside League One players -- owner decision 2B, 2026-11-20: never
    mix leagues), leaving out every compared player who is ours (owner C1, 2026-11-09).
    N counts the players actually used."""
    from lofc.core import squad
    from lofc.core.club_vs_league import LEAGUE_ONE
    from lofc.dashboard import loaders as L
    sq = squad.squad()
    ours = squad._ours(position, season_id,
                       sq_all=sq[~sq["player_id"].astype(int).isin(list(exclude))])
    ours = [o for o in ours if o.competition_id == LEAGUE_ONE]
    return squad.median_pct(ours, squad._metric_cols(L.load_scorecard_percentiles(season_id)))


def _ours_among(pids) -> tuple[int, ...]:
    """The compared players who are current Leyton Orient players, sorted (the cache key)."""
    from lofc.core import squad
    ours = set(squad.squad()["player_id"].astype(int))
    return tuple(sorted({int(p) for p in pids} & ours))


def _zone_slice(row) -> pd.DataFrame:
    from lofc.core import detail_store
    return detail_store.player_rows(row, "zone.")


# --- payload ---------------------------------------------------------------------------------
def _seasons() -> list[int]:
    from lofc.dashboard import loaders as L
    return sorted((int(s) for s in L.available_seasons()), reverse=True)


def _season_options(pid: int, pos: str) -> list[dict]:
    from lofc.dashboard import loaders as L
    from lofc.dashboard import seasons as S
    names = L.competition_name_by_id()
    return C.season_options(pid, pos, {s: _lookup(s)["pos_of"] for s in _seasons()},
                            S.season_name_for, names.get)


def _season_tag(label: str, sid: int, page_sid: int) -> str:
    """A label from another season than the page's carries it: "…  ·  2025/26"."""
    from lofc.dashboard import seasons as S
    return label if sid == page_sid else f"{label}  ·  {S.season_name_for(sid)}"


class _Q:
    """The Players page's query, with the pool always built affordability-off: on Compare the
    money switch only adds the Market row, and the budget / wage gates only add flags to the
    pool (`constrain.filters.apply_gates`), never remove a player -- so the rows and defaults
    are the same, and the switch reuses the warm pool instead of building a new one."""
    def __init__(self, params):
        from lofc.web.api import players as players_api
        self._q = players_api.Query(params)
        self.money = self._q.money

    def filters(self):
        import dataclasses
        return dataclasses.replace(self._q.filters(), budget_eur=float("inf"), wage_multiplier=1.0)


def _filters(params):
    return _Q(params)


def _opening_pool(pool: pd.DataFrame, f) -> pd.DataFrame:
    """The pool league by league (owner 2026-11-20: no cross-league order): the opening picks
    and the picker list start with League One (or the first chosen league), in its own order."""
    from lofc.dashboard import loaders as L
    return C.league_grouped(pool, tuple(f.leagues), L.league_names())


def _table(rows: list[dict], withheld=()) -> list[dict]:
    """compare_tables.build_rows as JSON; the percentile text is Python's (as `table_html`).
    A not-rated player's column (`withheld`: indices) shows "—" where a percentile would be."""
    def pct_text(i, c):
        if c.get("pct") is not None:
            return f'P{c["pct"]:.0f}'
        return C.DASH if i in withheld and c.get("text") not in (None, C.DASH) else None
    return [{"metric": r["metric"], "label": r["label"], "tier": r.get("tier"),
             "cells": [{"text": c["text"], "pct": c["pct"], "pct_text": pct_text(i, c),
                        "cls": c["cls"] if c.get("cls") in ("best", "worst") else None}
                       for i, c in enumerate(r["cells"])]}
            for r in rows]


def _orient_line(orient, n: int, keys: list[str], position: str) -> dict | None:
    if not n:
        return None
    return {"values": [orient.get(m) for m in keys],
            "label": f"Leyton Orient median ({n}), {position}s"}


def compare_payload(params) -> dict:
    from lofc.core import players_pool as pp
    from lofc.core.card import clean, pool_tag, text_or, thin_pool_size
    from lofc.dashboard import compare_tables as ct
    from lofc.model.scorecard import peer_pool_scopes
    from lofc.dashboard import detail_section as ds
    from lofc.dashboard import loaders as L
    from lofc.dashboard import seasons as S
    from lofc.dashboard.labels import LABELS
    from lofc.model import club_framework as cf
    from lofc.web.api import players as players_api

    t0 = time.perf_counter()
    q = _filters(params)
    f = q.filters()
    sid, pos = f.season_id, f.position
    season_name = S.season_name_for(sid)
    out: dict = {
        "season": sid, "season_name": season_name, "position": pos,
        "title": f"{pos}s · {season_name}", "rank_as": f.archetype,
        "lens": None if f.archetype == cf.DEFAULT_ARCHETYPE else f.archetype,
        "money": q.money, "notice": None, "message": None,
        "slots": {s: None for s in SLOTS}, "players": []}

    idx = _index(sid)
    if idx.empty:
        out["message"] = {"level": "warn", "text": C.NO_PLAYERS}
        return out
    look = _lookup(sid)
    same_pos = look["by_position"].get(pos, [])
    if len(same_pos) < 2:
        out["message"] = {"level": "warn", "text": C.NEED_TWO}
        return out
    res = players_api.cached_pool(f)
    notice = pp.season_notice(res, f)
    out["notice"] = None if notice is None else {"level": notice[0], "text": notice[1]}

    # Slots as the Streamlit selectboxes: a URL slot of another position (or one we do not hold
    # in its season) falls back to its default; A and B default from the pool, League One (or
    # the first chosen league) first. Each slot may be in its own season (owner 2026-11-20).
    seasons = _seasons()
    keys: dict = {}
    for s, key in slot_keys(params, sid, seasons).items():
        if key is not None and key[1] in _lookup(key[2])["pos_of"].get((pos, key[0]), []):
            keys[s] = key
    state: dict = {f"cmp_{s}": _season_tag(_lookup(k[2])["label_of"][k[:2]], k[2], sid)
                   for s, k in keys.items()}
    state.setdefault("cmp_c", C.NONE_OPTION)
    C.fill_default_slots(state, C.default_candidates(_opening_pool(res.pool, f), idx, pos, look))
    key_of = look["key_of"]
    for s in ("a", "b"):
        if s not in keys and state[f"cmp_{s}"] in key_of:
            keys[s] = (*key_of[state[f"cmp_{s}"]], sid)
    for s in SLOTS:
        k = keys.get(s)
        out["slots"][s] = None if k is None else f"{k[0]}-{k[1]}"
    out["slot_seasons"] = {s: (keys[s][2] if s in keys and keys[s][2] != sid else None)
                           for s in SLOTS}
    out["slot_labels"] = {s: (state.get(f"cmp_{s}") if s in keys else None) for s in SLOTS}
    out["slot_options"] = {s: (C.safe(lambda k=keys[s]: _season_options(k[0], pos), [])
                               if s in keys else []) for s in SLOTS}

    chosen = list(dict.fromkeys(keys[s] for s in SLOTS if s in keys))
    if len(chosen) < 2:
        out["message"] = {"level": "info", "text": C.PICK_TWO}
        return out
    recs, reasons = [], []
    scorecards = lambda s: pp.scorecards(s, pos, cf.DEFAULT_ARCHETYPE)   # noqa: E731 (= load_scorecards)
    for key in chosen:
        row, reason = C.pick_row(key, res.pool, _candidates, scorecards, blank_unrated=True)
        recs.append(row)
        reasons.append(reason)
    if any(r is None for r in recs):
        out["message"] = {"level": "info", "text": C.NO_DATA}
        return out
    if len({r["position_group"] for r in recs}) > 1:
        out["message"] = {"level": "error", "text": C.NOT_LIKE}
        return out

    used = sorted({int(r["season_id"]) for r in recs})

    def by_season(fn):
        """One loader result, or one per season when the slots are in several."""
        return fn(used[0]) if len(used) == 1 else C.BySeason({x: fn(x) for x in used})

    ctx = by_season(lambda x: C.extras_context(
        tuple(int(r["player_id"]) for r in recs if int(r["season_id"]) == x), x, _styles,
        _history, _scouts, L.competition_name_by_id))
    # Not rated on a thin pool (owner 2026-11-16): no percentile shown as if real -- alone in a
    # pool every percentile is 50 by construction. The pool each was rated in: his position's,
    # or all midfielders of his league (the midfield fallback, tagged).
    thins = [thin_pool_size(reason, r.get("peer_count"), r.get("minutes"), r.get("competition_id"))
             for r, reason in zip(recs, reasons)]
    withheld = {i for i, n in enumerate(thins) if n is not None}
    scopes = {}
    for x in used:
        scopes.update(peer_pool_scopes(scorecards(x)))
    v = C.compare_view(recs, pos, f.archetype, q.money, by_season(_metric_values),
                       by_season(_sc_pcts), by_season(_prev), ctx, withheld=withheld,
                       uncolour_mixed=True)
    names = v["names"]
    many_seasons = len(used) > 1

    players, named_vs = [], []
    for i, (r, reason) in enumerate(zip(recs, reasons)):
        league = text_or(r.get("league"), C.DASH)
        thin = thins[i]
        scope = scopes.get((int(r["competition_id"]), int(r["season_id"]), pos))
        pid, cid, rsid = int(r["player_id"]), int(r["competition_id"]), int(r["season_id"])
        vs = C.vs_text(pos, league, thin, scope)
        if many_seasons:                 # the same league in two seasons is two pools
            vs = f"{vs} {S.season_name_for(rsid)}"
        named_vs.append((str(r["player_name"]), vs))
        club = text_or(r.get("team_name"), "")
        players.append({
            "player_id": pid, "competition_id": cid, "season_id": rsid, "key": f"{pid}-{cid}",
            "name": str(r["player_name"]), "header_name": names[i],
            "sub": club,
            "season_league": C.season_league(S.season_name_for(rsid),
                                             text_or(r.get("league"), None)),
            "href": f"/player/{pid}/{cid}/{rsid}",
            "not_rated": C.not_rated_caption(reason, r.get("peer_count"), r.get("minutes"),
                                             pos, league),
            "pool_tag": pool_tag(scope) if reason == "ok" else None,
            "vs": vs})
    out["players"] = players
    vs_line = C.vs_sub(named_vs)

    rows = v["rows"]
    out["summary"] = {
        "rows": [{"attribute": _RENAME.get(k, k),
                  "kind": "text" if k in C.TEXT_ROWS else "value",
                  "rating": k in _RATING_ROWS,
                  "cells": [{"text": str(r.get(k, C.DASH))} if k in C.TEXT_ROWS
                            else C.change_parts(str(r.get(k, C.DASH))) for r in rows]}
                 for k in C.summary_attributes(rows)],
        "caption": C.SUMMARY_CAPTION, "note": v["note"],
        "mixed_note": C.MIXED_NOTE if v["mixed"] else None}

    orient, n_orient = _orient(pos, sid, C.safe(
        lambda: _ours_among(int(r["player_id"]) for r in recs), ()))
    # Owner 2026-11-20: the Orient line only beside players all rated in League One in its
    # season (a not-rated player is not drawn, so he does not count).
    shown = [r for i, r in enumerate(recs) if i not in withheld]
    orient_note = None
    if n_orient and not C.orient_allowed(shown, sid):
        n_orient = 0
        orient_note = f"Orient median shown for {C.LEAGUE_ONE} {season_name} only."
    rad = v["radar"]
    out["perf_radar"] = {
        "heading": "Performance profile" + (f" · {f.archetype}" if v["lens"] else ""),
        "sub": f"High- and Mid-weight metrics · percentile vs {vs_line}",
        "axes": rad["axes"], "labels": [LABELS.get(m, m) for m in rad["axes"]],
        "traces": [{"name": n, "values": vals} for n, vals in rad["traces"]],
        "no_data": ("No percentiles for " + ", ".join(rad["no_data"]) + ".") if rad["no_data"] else None,
        # one line when the pools differ: the summary's MIXED_NOTE says it for the page
        "leagues_note": None,
        "orient": _orient_line(orient, n_orient, rad["axes"], pos),
        "orient_note": orient_note}
    ph = v["phys_radar"]
    out["phys_radar"] = None if not v["has_physical"] else {
        "heading": "Physical profile",
        "sub": f"Rated physical metrics · percentile vs {vs_line}",
        "axes": ph["axes"],
        "labels": [LABELS.get(C.PHYS_RADAR_LABEL[m], C.PHYS_RADAR_LABEL[m]) for m in ph["axes"]],
        "traces": [{"name": n, "values": vals} for n, vals in ph["traces"]],
        "no_data": C.no_physical_caption(ph["no_data"]) if ph["no_data"] else None,
        "orient": _orient_line(orient, n_orient, ph["axes"], pos)}
    out["perf_table"] = {"heading": v["perf_heading"].replace("Performance", "Performance · in the rating", 1),
                         "sub": f"Value · percentile vs {vs_line}"
                                + ("" if v["mixed"] else " · best green, worst red"),
                         "rows": _table(v["perf_rows"], withheld)}
    out["perf_other"] = {"rows": _table(v["other_rows"], withheld)}
    out["phys_table"] = None if not v["phys_rows"] else {
        "heading": "Physical · in the rating",
        "sub": f"SkillCorner · value · percentile vs {vs_line}",
        "rows": _table(v["phys_rows"], withheld)}
    out["phys_other"] = {"rows": _table(v["phys_more"], withheld)} if v["phys_rows"] else None

    zones = C.safe(lambda: C.zone_measures(recs, _zone_slice), {})
    out["zones"] = None if not zones else {
        "options": [{"key": fam, "label": ct.ZONE_FAMILY_LABELS[fam]} for fam in ct.ZONE_FAMILIES],
        "zones": [{"code": z, "name": ds.ZONE_NAMES[z]} for z in ct.ZONES],
        "measures": {fam: [None if cells is None else {
            code: {"text": text, "pct": None if pct is None or pd.isna(pct) else round(float(pct)),
                   "pct_text": None if pct is None or pd.isna(pct) else f"{ds.ordinal(pct)} percentile"}
            for code, (text, pct) in cells.items()} for cells in per]
            for fam, per in zones.items()},
        "any_missing": {fam: any(c is not None and ct.zone_missing(c) for c in per)
                        for fam, per in zones.items()},
        "caption": "Per 90 · colour = percentile vs his position in his own league"}
    out["ms"] = round((time.perf_counter() - t0) * 1000)
    return clean(out)


def pool_payload(params) -> dict:
    """The picker's list: the filtered pool league by league, League One (or the first chosen
    league) first, each in ranking order -- A/B default from its top (`_opening_pool`)."""
    from lofc.core.card import clean
    from lofc.web.api import players as players_api
    q = _filters(params)
    f = q.filters()
    label_of = _lookup(f.season_id)["label_of"]
    pool = _opening_pool(players_api.cached_pool(f).pool, f)
    out = []
    for r in pool.itertuples():
        key = (int(r.player_id), int(r.competition_id))
        if key not in label_of:
            continue
        comp = getattr(r, "objective_composite", None)
        out.append({"key": f"{key[0]}-{key[1]}", "label": label_of[key],
                    "composite": None if comp is None or pd.isna(comp) else f"{float(comp):.2f}"})
    return clean({"season": f.season_id, "position": f.position, "players": out})


def search_payload(params) -> dict:
    """Typed search in a slot (owner C5, 2026-11-09): players of the selected Position only,
    any league and outside the filters, as `players_pool.search` (same matching, same items).
    The page season's matches first; then players we hold only in other seasons, each in his
    latest (owner 2026-11-20), labelled with that season."""
    from lofc.core import players_pool as pp
    from lofc.web.api import players as players_api
    text = (params.get("q") or "").strip()
    if not text:
        return {"results": []}
    q = players_api.Query(params)
    page = int(q.season)
    out, seen = [], set()
    for sid in [page] + [x for x in _seasons() if x != page]:
        idx, look = _index(sid), _lookup(sid)
        before = set(seen)
        for label in pp.filter_labels(look["by_position"].get(q.position, []), text):
            if len(out) >= 30:
                break
            r = idx.iloc[look["row_of"][label]]
            pid = int(r["player_id"])
            if pid in before:
                continue
            seen.add(pid)
            out.append({"label": _season_tag(label, sid, page), "player_id": pid,
                        "competition_id": int(r["competition_id"]), "season_id": int(r["season_id"]),
                        "name": str(r["player_name"]), "position": str(r["position_group"]),
                        "league": None if pd.isna(r["league"]) else str(r["league"])})
    return {"results": out}


# Whole answers keyed by the exact query (back/forward and re-picks ask for the same one again),
# as the Players page: JSON bytes, keyed on web_data_version (scout reports included).
_answers: "collections.OrderedDict[tuple, bytes]" = collections.OrderedDict()
_lock = threading.Lock()
_CACHE_SIZE = 64


def _cached(kind: str, params, build) -> bytes:
    from lofc.dashboard import loaders as L
    key = (kind, L.web_data_version(), tuple(sorted(params.multi_items())))
    with _lock:
        hit = _answers.get(key)
        if hit is not None:
            _answers.move_to_end(key)
            return hit
    body = JSONResponse(build(params)).body
    with _lock:
        _answers[key] = body
        while len(_answers) > _CACHE_SIZE:
            _answers.popitem(last=False)
    return body


@router.get("/api/compare")
async def compare_json(request: Request, user: WebUser = Depends(current_user)):
    body = await run_in_threadpool(_cached, "compare", request.query_params, compare_payload)
    return Response(body, media_type="application/json")


@router.get("/api/compare/pool")
async def pool_json(request: Request, user: WebUser = Depends(current_user)):
    body = await run_in_threadpool(_cached, "pool", request.query_params, pool_payload)
    return Response(body, media_type="application/json")


@router.get("/api/compare/search")
async def search_json(request: Request, user: WebUser = Depends(current_user)):
    body = await run_in_threadpool(_cached, "search", request.query_params, search_payload)
    return Response(body, media_type="application/json")


def warm_compare() -> None:
    """Fill the loaders Compare reads for every season and draw the default comparison of
    each, so the first visit after a restart is warm. Never raises."""
    from starlette.datastructures import QueryParams
    from lofc.core import players_pool as pp
    from lofc.dashboard import loaders as L
    t0 = time.perf_counter()
    try:
        for sid in sorted(L.available_seasons(), reverse=True):
            for fn in (_sc_pcts, _metric_values, _prev, _styles, _history, _candidates):
                C.safe(lambda fn=fn: fn(sid), None)
            C.safe(lambda: _lookup(sid), None)
            for position in pp.POSITION_ORDER:
                C.safe(lambda p=position: _orient(p, sid), None)
            qp = QueryParams({"season": str(sid)})
            C.safe(lambda qp=qp: _cached("compare", qp, compare_payload), None)
            C.safe(lambda qp=qp: _cached("pool", qp, pool_payload), None)
        _scout_rows()
    except Exception:                                           # noqa: BLE001
        log.warning("compare warm-up failed", exc_info=True)
    import gc
    gc.collect()
    gc.freeze()
    logging.getLogger("lofc.web.warmup").warning("compare warm-up done in %.0f s",
                                                 time.perf_counter() - t0)


def mount(app, render, shell) -> None:
    """Register the API and the page shell. Called before the generic page loop."""
    app.include_router(router)
    from lofc.core import webcache
    # re-run after any data change (webcache.rewarm_on_change), not only at start-up
    webcache.register_warmup("compare", lambda: warm_compare())

    def warm() -> None:
        # After the Players and card warm-ups, never beside them (one heavy job at a time).
        def run() -> None:
            from lofc.web.api import players as players_api
            players_api.PLAYERS_WARM.wait(timeout=900)
            time.sleep(1)
            for _ in range(900):
                if not any(t.name == "lofc-card-warmup" and t.is_alive()
                           for t in threading.enumerate()):
                    break
                time.sleep(1)
            warm_compare()
        threading.Thread(target=run, name="lofc-compare-warmup", daemon=True).start()
    app.router.on_startup.append(warm)

    @app.get("/compare", response_class=HTMLResponse, name="page_compare")
    async def compare_page(request: Request, user: WebUser = Depends(current_user)):
        from lofc.web import pages
        return render(request, "compare.html", **shell(request, user, "compare",
                                                       page=pages.PAGES["compare"]))
