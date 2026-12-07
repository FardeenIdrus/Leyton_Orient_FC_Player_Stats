// Home = the weekly briefing (owner 2026-12-04, N35 / N47 / N48; redesigned 2026-12-07, N54:
// artifact "Home redesign mockup"). Staff: the previous week (games covered, reports, Sign verdicts, standouts not on
// our radar) and the coming week's assigned games; a scout: his own coming games. Every fact comes
// from /api/home; this file only draws. Scout grade and our data are shown side by side, never
// combined.
import {api, esc, readState, writeState} from './common.js';

const $ = id => document.getElementById(id);
const root = $('v-home');
const SCOUT = root.dataset.scout === '1';
const st0 = readState();
let wk = SCOUT ? 'next' : (st0.view === 'next' ? 'next' : 'prev');
let rg = st0.weeks === '2' ? 2 : 1;
let fPos = '', fLg = '', fDay = '';
const cache = new Map();

// ---- formatting ----------------------------------------------------------------------------
const club = n => String(n || '').replace(/\b(A?FC)\b/g, '').replace(/\s+/g, ' ').trim();
const ud = s => new Date(String(s).slice(0, 10) + 'T12:00:00Z');
const fmt = (s, o) => ud(s).toLocaleDateString('en-GB', {...o, timeZone: 'UTC'});
const dl = s => fmt(s, {weekday: 'short', day: 'numeric', month: 'short'});
const span = (a, b) => `${fmt(a, {weekday: 'short', day: 'numeric', month: 'short'})} – ${fmt(b, {weekday: 'short', day: 'numeric', month: 'long'})}`;
const hm = s => new Date(s + 'Z').toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit', timeZone: 'Europe/London'});
const ukDay = s => new Date(s + 'Z').toLocaleDateString('en-CA', {timeZone: 'Europe/London'});
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const VS = [['Sign', 'Sign', '--v-sign'], ['Monitor Priority', 'MP', '--v-mp'], ['Monitor', 'Mon', '--v-mon'],
  ["Don't sign", 'No', '--v-no'], ['Unrealistic Player: Wages / Fee', 'Un', '--v-un'], ['LOFC Player', 'Un', '--v-un']];
const vrow = v => VS.find(x => x[0] === v) || [v, 'Un', '--v-un'];
const vshort = v => v === 'Unrealistic Player: Wages / Fee' ? 'Unrealistic (wages / fee)' : v;
const vpill = v => v ? `<span class="hm-vp ${vrow(v)[1]}">${esc(vshort(v))}</span>` : '';
const GRADE_TIP = "Scout's Performance Grade for this game (A best, D lowest)";
// Owner 2026-12-07 (7e): the per-game column, named Game Overall
const GAME_TIP = "Our Overall in this game: better than X% of his position's games in his league (20+ min)";
const grade = g => g ? `<span class="hm-gr ${esc(g)}" data-tip="${GRADE_TIP}">${esc(g)}</span>` : '';
const ov = v => v != null ? Number(v).toFixed(2) : '<span class="hm-mute" data-tip="Not in our data, or not rated">—</span>';
const gm = v => v != null ? `${v}%` : '<span class="hm-mute" data-tip="No score for that game (under 20 min or no game data)">—</span>';
const report = sid => `/scout-reports?open=${encodeURIComponent(sid)}`;

// ---- the week board (N54, owner 2026-12-07; artifact "Home redesign mockup") ----------------
// Wine masthead: title, dates and figures; the verdict split; then one column per day with its
// games. A day is a button. Previous: the day view below (7f); Upcoming: only that day's games. Again: the whole range.
const iso = x => x.toISOString().slice(0, 10);
function daysOf(d) {
  const out = [];
  for (let x = ud(d.start), end = ud(d.end); x <= end; x = new Date(x.getTime() + 864e5)) out.push(iso(x));
  return out;
}
const gameDay = g => wk === 'prev' ? String(g.d).slice(0, 10) : ukDay(g.at);
function board(d, title, figs, extra = '', dates = null) {
  const games = d.games, days = daysOf(d);
  const strip = days.map(day => {
    const gs = games.filter(g => gameDay(g) === day);
    const reps = gs.reduce((a, g) => a + (g.ps ? g.ps.length : 0), 0);
    const chips = gs.map(g => {
      const how = wk === 'prev' ? g.o : g.how, h = wk === 'prev' ? g.h : g.home, a = wk === 'prev' ? g.a : g.away;
      return `<span class="hm-chip ${esc(how || '')}" title="${esc(club(h))} v ${esc(club(a))}">${esc(club(h))} v ${esc(club(a))}</span>`;
    }).join('');
    const foot = !gs.length ? 'No games' : wk === 'prev' ? plural(reps, 'report') : plural(gs.length, 'game');
    return `<button type="button" class="hm-dcol${gs.length ? '' : ' none'}" data-day="${day}" aria-pressed="${fDay === day}"${gs.length ? '' : ' disabled'}>
      <span class="hm-dw">${esc(fmt(day, {weekday: 'short'}))}</span><span class="hm-dn">${esc(fmt(day, {day: 'numeric'}))}</span>${chips}<span class="hm-dr">${foot}</span></button>`;
  }).join('');
  return `<section class="hm-mast"><div class="hm-head"><div><h1>${esc(title)}</h1><div class="hm-dates">${esc(dates || span(d.start, d.end))}</div></div>
      <div class="hm-figs" style="grid-template-columns:repeat(${figs.length},minmax(0,1fr))">${figs.map(([n, l, c]) => `<div class="hm-fig${c ? ' ' + c : ''}"><b>${n}</b><span>${esc(l)}</span></div>`).join('')}</div>
      ${extra}</div>
    <div class="hm-week" role="group" aria-label="Days" style="--hm-cols:${Math.ceil(days.length / (days.length > 8 ? 2 : 1))}">${strip}</div>
    <div class="hm-legend"><span><i></i>Live</span><span><i class="v"></i>Video</span><span>${fDay ? `Click the day again, or ${rg === 1 ? 'Show the whole week' : 'Show both weeks'}, to go back` : wk === 'prev' ? 'Click a day for its games, reports and standouts' : 'Click a day for its games'}</span></div></section>`;
}
function dayLine(d) {
  const shown = d.games.filter(g => !fDay || gameDay(g) === fDay).length;
  return fDay ? `<span class="hm-filt">Showing ${shown} of ${plural(d.games.length, 'game')}, ${esc(fmt(fDay, {weekday: 'short', day: 'numeric', month: 'short'}))} <button type="button" data-clear>Show the whole week</button></span>` : '';
}
const shownDay = g => !fDay || gameDay(g) === fDay;

// ---- previous week -------------------------------------------------------------------------
function prev(d) {
  if (fDay) return dayView(d);
  const F = d.figures, n = F.reports;
  const split = n ? `<div class="hm-vb"><div class="hm-track" role="img" aria-label="Scout verdicts">${d.verdicts.map(x => `<i style="width:${x.n / n * 100}%;background:var(${vrow(x.v)[2]})"></i>`).join('')}</div>
      <div class="hm-vk">${d.verdicts.map(x => `<span><i style="background:var(${vrow(x.v)[2]})"></i>${esc(vshort(x.v))} <b>${x.n}</b> (${Math.round(x.n / n * 100)}%)</span>`).join('')}</div></div>` : '';
  const late = d.late ? `<div class="hm-late">+ ${plural(d.late, 'report')} filed in this range for earlier games <a class="btn small" href="/scout-reports">See them</a></div>` : '';
  const inR = d.standouts;
  const poss = [...new Set(inR.map(s => s.pos).filter(Boolean))].sort(), lgs = [...new Set(inR.map(s => s.lg).filter(Boolean))].sort();
  const S = inR.filter(s => (!fPos || s.pos === fPos) && (!fLg || s.lg === fLg));
  return board(d, rg === 1 ? 'Previous week' : 'Previous 2 weeks',
      [[F.live, 'Live games'], [F.video, 'Video games'], [n, 'Player reports'], [F.sign, 'Sign verdicts', 'sign']], split + late)
    + `<section class="card hm-card"><div class="hm-sh"><h2>Highlighted players</h2><span class="hm-sub">Every Sign verdict, one row per player, best grade first</span></div>
      ${d.highlighted.length ? `<ul class="hm-sheet">${d.highlighted.map(r => `<li>
        <div class="hm-shirt ${esc(r.g || 'none')}" data-tip="${GRADE_TIP}">${esc(r.g || '—')}</div>
        <div><div class="hm-nm">${esc(r.n)} ${vpill(r.v)}${r.signs > 1 ? ` <span class="hm-mute">${r.signs} Sign reports</span>` : ''}</div><div class="hm-ps">${esc(r.pos || '—')}, ${esc(club(r.club))}</div></div>
        <div class="hm-stat"><b>${ov(r.ov)}</b><span>Season Overall</span></div>
        <div class="hm-stat" data-tip="${GAME_TIP}"><b>${gm(r.gm)}</b><span>Game Overall</span></div>
        <div class="hm-stat"><b>${esc(r.g || '—')}</b><span>Scout grade</span></div>
        <div class="hm-who"><b>${esc(r.scouts.join(', '))}</b>, ${esc(r.o)}, ${esc(dl(r.d))}<br>${esc(club(r.h))} v ${esc(club(r.a))}</div>
        <div class="hm-act"><a class="btn small" href="${report(r.sid)}">Open report</a></div></li>`).join('')}</ul>`
        : '<p class="hm-empty">No Sign verdict in this range.</p>'}
    </section>
    <section class="card hm-card"><div class="hm-sh"><h2>Games covered</h2>${dayLine(d) || `<span class="hm-sub">${plural(d.games.length, 'game')}, players reported with the scout's grade</span>`}</div>
      ${d.games.length ? `<ul class="hm-fx">${d.games.map(g => `<li${shownDay(g) ? '' : ' hidden'}><div class="hm-stub"><b>${fmt(g.d, {day: 'numeric'})}</b><span>${fmt(g.d, {weekday: 'short'})}</span></div>
        <div class="hm-game"><div class="hm-match">${g.o ? `<span class="hm-ty ${esc(g.o)}">${esc(g.o)}</span>` : ''}${esc(club(g.h))}<span class="hm-v">v</span>${esc(club(g.a))}</div><div class="hm-wh">${esc(dl(g.d))}</div></div>
        <div class="hm-who">${esc(g.s)}<div class="hm-wh">${plural(g.ps.length, 'report')}</div></div>
        <div class="hm-pl">${g.ps.map(p => `<a class="hm-pp" href="${report(p.sid)}">${esc(p.n)} ${grade(p.g)}</a>`).join('')}</div></li>`).join('')}</ul>`
        : '<p class="hm-empty">No games covered in this range.</p>'}
    </section>
    <section class="card hm-card"><div class="hm-sh"><h2>Players reported</h2><span class="hm-sub">By position. Overall = our data; grade = the scout's</span></div>
      ${d.players.length ? `<table class="hm-tab"><thead><tr><th>Player</th><th>Position</th><th>Verdict</th><th>Grade</th><th class="num">Season Overall</th><th class="num" data-tip="${GAME_TIP}">Game Overall</th><th class="sc">Scout</th><th>Game</th></tr></thead><tbody>
      ${d.players.map(G => `<tr class="grp"><td colspan="8">${esc(G.group)} · ${G.rows.length}</td></tr>` + G.rows.map(r =>
        `<tr><td><a href="${report(r.sid)}"><b>${esc(r.n)}</b></a><div class="hm-wh">${esc(club(r.club))}</div></td><td>${esc(r.pos || '—')}</td><td>${vpill(r.v)}</td><td>${grade(r.g)}</td>
          <td class="num">${ov(r.ov)}</td><td class="num">${gm(r.gm)}</td><td class="sc">${esc(r.s)}</td><td>${esc(club(r.h))} v ${esc(club(r.a))}<div class="hm-wh">${esc(dl(r.d))}</div></td></tr>`).join('')).join('')}</tbody></table>`
        : '<p class="hm-empty">No reports in this range.</p>'}
    </section>
    <section class="card hm-card hm-noprint"><div class="hm-sh"><h2>Standouts not on our radar</h2>
        <div class="hm-gap"><select class="ctl" id="hm-pos" aria-label="Position"><option value="">All positions</option>${poss.map(p => `<option${p === fPos ? ' selected' : ''}>${esc(p)}</option>`).join('')}</select>
        <select class="ctl" id="hm-lg" aria-label="League"><option value="">All leagues</option>${lgs.map(p => `<option${p === fLg ? ' selected' : ''}>${esc(p)}</option>`).join('')}</select></div></div>
      <div class="hm-sub hm-lead">A Top game in this range (better than 80% of games at his position in his league, 20+ min); not on the watchlist, never scouted. Players with 2 or more Top games are listed first.</div>
      ${S.length ? `<ol class="hm-sl">${S.map(s => `<li><span class="hm-rk"></span><span><a href="/player/${encodeURIComponent(s.pid)}/${s.lgid}/${s.season}?back=%2F"><b>${esc(s.n)}</b></a>${s.tops > 1 ? `<span class="hm-rep">${s.tops} Top games</span>` : ''}<div class="hm-wh">${esc(s.pos || '—')}${s.age != null ? ' · ' + s.age : ''} · ${esc(club(s.club))} · ${esc(club(s.h))} v ${esc(club(s.a))}, ${esc(dl(s.d))}</div></span><span class="hm-top">${s.best}%</span></li>`).join('')}</ol>
        <p class="hm-note">${plural(S.length, 'player')}, best first.</p>` : `<p class="hm-empty">No Top game by a player off our radar in this range${fPos || fLg ? ' for this position and league' : ''}.</p>`}
    </section>`;
}

// ---- one day of the previous week (owner 2026-12-07, 7f; artifact "Home mockup: day view") -----
// The week stays the default. A clicked day answers "what did we learn that day?": each covered
// game once (its score, scouts, the players reported with Season + Game Overall, then anyone in
// that game with a Top game who is off our radar), then the Top games in games nobody covered.
// Highlighted and Players reported are left out: every report and Sign is in the game blocks.
const playerUrl = s => `/player/${encodeURIComponent(s.pid)}/${s.lgid}/${s.season}?back=%2F`;
function dayView(d) {
  const day = fDay, G = d.games.filter(g => gameDay(g) === day), M = new Map();
  for (const g of G) {
    const k = g.key || `${g.d}|${g.h}|${g.a}`;
    if (!M.has(k)) M.set(k, {...g, scouts: [], hows: new Set(), rows: []});
    const x = M.get(k);
    x.scouts.push(g.s); if (g.o) x.hows.add(g.o);
    x.rows.push(...g.ps.map(p => ({...p, s: g.s})));
  }
  const games = [...M.values()], live = G.filter(g => g.o === 'Live').length;
  const reps = games.reduce((a, x) => a + x.rows.length, 0), sign = games.reduce((a, x) => a + x.rows.filter(r => r.v === 'Sign').length, 0);
  const all = d.day_stand || [], covered = new Set(games.map(x => x.key).filter(Boolean));
  const elsewhere = all.filter(s => s.d === day && !covered.has(s.key));
  const wd = fmt(day, {weekday: 'long'});
  const block = x => {
    const many = x.scouts.length > 1, st = all.filter(s => x.key && s.key === x.key), sg = x.rows.filter(r => r.v === 'Sign').length;
    return `<div class="hm-gb"><div class="hm-match">${[...x.hows].map(h => `<span class="hm-ty ${esc(h)}">${esc(h)}</span>`).join('')}${esc(club(x.h))}<span class="hm-v">${esc(x.sc || 'v')}</span>${esc(club(x.a))}</div>
      <div class="hm-wh">${x.lg ? esc(x.lg) + ' · ' : ''}${many ? 'Scouts' : 'Scout'} <b class="hm-ink">${esc(x.scouts.join(', '))}</b> · ${plural(x.rows.length, 'report')}${sg ? `, ${sg} Sign` : ''}</div>
      <table class="hm-tab"><colgroup class="hm-gbcols"><col class="c-pl"><col class="c-pos"><col class="c-v"><col class="c-g"><col class="c-so"><col class="c-go"><col class="c-act"></colgroup>
      <thead><tr><th>Player</th><th>Position</th><th>Verdict</th><th>Grade</th><th class="num">Season Overall</th><th class="num" data-tip="${GAME_TIP}">Game Overall</th><th></th></tr></thead><tbody>
      ${x.rows.map(r => `<tr><td><a href="${report(r.sid)}"><b>${esc(r.n)}</b></a><div class="hm-wh">${esc(club(r.club))}${many ? ' · ' + esc(r.s) : ''}</div></td><td>${esc(r.pos || '—')}</td><td>${vpill(r.v)}</td><td>${grade(r.g)}</td>
        <td class="num">${ov(r.ov)}</td><td class="num">${gm(r.gm)}</td><td class="hm-act"><a class="btn small" href="${report(r.sid)}">Open report</a></td></tr>`).join('')}</tbody></table>
      ${st.length ? `<div class="hm-also"><span class="hm-alsol">Top game, not on our radar</span>${st.map(s => `<a class="hm-pp nv" href="${playerUrl(s)}"><b>${esc(s.n)}</b>&nbsp;${esc(s.pos || '—')}${s.age != null ? ', ' + s.age : ''}, ${esc(club(s.club))}<span class="hm-topsm">${s.pct}%</span></a>`).join('')}</div>` : ''}</div>`;
  };
  return board(d, wd, [[games.length, 'Games'], [live, 'Live'], [G.length - live, 'Video'], [reps, 'Player reports'], [sign, 'Sign verdicts', 'sign']],
      `<div class="hm-dayback"><span>Showing one day</span><button type="button" data-clear>${rg === 1 ? 'Show the whole week' : 'Show both weeks'}</button></div>`,
      fmt(day, {day: 'numeric', month: 'short', year: 'numeric'}))
    + `<section class="card hm-card hm-days"><div class="hm-sh"><h2>${esc(wd)}, game by game</h2><span class="hm-sub">${plural(games.length, 'game')} covered, ${plural(reps, 'report')}</span></div>
      ${games.map(block).join('')}</section>
    <section class="card hm-card hm-noprint"><div class="hm-sh"><h2>Top games elsewhere on ${esc(wd)}</h2><span class="hm-sub">Games nobody covered; players not on our radar</span></div>
      ${elsewhere.length ? `<ol class="hm-sl">${elsewhere.map(s => `<li><span class="hm-rk"></span><span><a href="${playerUrl(s)}"><b>${esc(s.n)}</b></a><div class="hm-wh">${esc(s.pos || '—')}${s.age != null ? ' · ' + s.age : ''} · ${esc(club(s.club))} · ${esc(club(s.h))} v ${esc(club(s.a))}</div></span><span class="hm-top">${s.pct}%</span></li>`).join('')}</ol>`
        : `<p class="hm-empty">No Top game elsewhere on ${esc(wd)} by a player off our radar.</p>`}
    </section>`;
}

// ---- coming week -----------------------------------------------------------------------------
function next(d) {
  const F = d.figures;
  const title = SCOUT ? 'Your games' : rg === 1 ? 'Upcoming week' : 'Upcoming 2 weeks';
  return board(d, title, [[F.assigned, SCOUT ? 'Your games' : 'Assigned games'], [F.live, 'Live'], [F.video, 'Video']])
    + `<section class="card hm-card"><div class="hm-sh"><h2>Fixtures</h2>${dayLine(d)}<a class="btn" href="/fixtures">Open Fixtures</a></div>
      ${d.games.length ? `<ul class="hm-fx">${d.games.map(g => `<li${shownDay(g) ? '' : ' hidden'}><div class="hm-stub hm-ko"><b>${esc(hm(g.at))}</b><span>${esc(fmt(ukDay(g.at), {weekday: 'short', day: 'numeric'}))}</span></div>
          <div class="hm-game"><div class="hm-match">${g.how ? `<span class="hm-ty ${esc(g.how)}">${esc(g.how)}</span>` : ''}${esc(club(g.home))}<span class="hm-v">v</span>${esc(club(g.away))}</div><div class="hm-wh">${esc(g.lg || '')}</div></div>
          <div class="hm-who">${esc(g.scout)}</div>
          <div class="hm-pl">${g.p.map(p => `<span class="hm-pp nv">${esc(p.n)} <span class="hm-mute">${esc(p.pos || '')}</span>${p.v ? ' ' + vpill(p.v) : p.watch ? ' <span class="hm-vp W">Watchlist</span>' : ''}</span>`).join('') || '<span class="hm-mute">No players chosen yet</span>'}</div></li>`).join('')}</ul>`
        : `<p class="hm-empty">${SCOUT ? 'No games assigned to you.' : 'No games assigned yet.'}</p>`}
    </section>`;
}

// ---- loading and drawing -----------------------------------------------------------------------
async function data() {
  const k = `${wk}|${rg}`;
  if (!cache.has(k)) cache.set(k, api(`/api/home?view=${wk}&weeks=${rg}`).catch(e => { cache.delete(k); throw e; }));
  return cache.get(k);
}
async function draw() {
  for (const [id, a, v] of [['hm-wk', 'w', wk], ['hm-rg', 'r', String(rg)]])
    for (const b of $(id).querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset[a] === v));
  const box = $('hm-view'), want = `${wk}|${rg}`;
  if (!SCOUT) writeState({view: wk === 'next' ? 'next' : '', weeks: rg === 2 ? '2' : ''}, {replace: true});
  try {
    const d = await data();
    if (want !== `${wk}|${rg}`) return;
    box.innerHTML = wk === 'prev' ? prev(d) : next(d);
  } catch (e) {
    if (want === `${wk}|${rg}`) box.innerHTML = `<p class="hm-empty">Could not load the briefing (${esc(e.message)}).</p>`;
  }
}
$('hm-wk').addEventListener('click', e => { const b = e.target.closest('[data-w]'); if (b) { wk = b.dataset.w; fDay = ''; draw(); } });
$('hm-rg').addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) { rg = +b.dataset.r; fPos = fLg = fDay = ''; draw(); } });
$('hm-view').addEventListener('click', e => {
  const day = e.target.closest('[data-day]');
  if (day && !day.disabled) { fDay = fDay === day.dataset.day ? '' : day.dataset.day; draw(); return; }
  if (e.target.closest('[data-clear]')) { fDay = ''; draw(); }
});
$('hm-view').addEventListener('change', e => {
  if (e.target.id === 'hm-pos') { fPos = e.target.value; draw(); }
  if (e.target.id === 'hm-lg') { fLg = e.target.value; draw(); }
});
$('hm-pdf').addEventListener('click', () => window.print());
draw();
