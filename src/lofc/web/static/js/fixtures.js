// Fixtures page (owner 2026-11-27, phase 5): which games to watch, which players in them, and
// why. Fetches /api/fixtures and draws it; every fact (form, rising, breaking through, ratings,
// reports) comes from the server -- this file only filters, orders and shows.
//   Nothing is hidden by default; a filter always says how many games it hides.
//   Filters in different groups must all be true of the SAME player; ticks in a group are
//   alternatives. Scout priorities are always listed inside an open game, filters or not.
import {api, esc, readState, writeState, rememberState, restoreState} from './common.js';

const $ = id => document.getElementById(id);
const PRI = ['Sign', 'Monitor Priority'];
const VIEWS = [
  // [key, name, short line on the tile, full meaning on hover, test]
  ['all', 'All games', 'every game', 'Every game in the window', () => true],
  ['pri', 'Scout priorities', 'Sign, MP or disagree', 'A player with a Sign or Monitor Priority report, or scouts who disagree about him', p => p.pri || p.dis],
  ['form', 'In form', 'top 20% in 3 of last 5', 'A player in the top 20% (better than 80% of games at his position in his league) in 3+ of his last 5 games, or 6+ of his last 10', p => p.f5 || p.f10],
  ['rise', 'Rising', 'last 5 up 20+ points', 'A player whose last 5 games average 20+ points above the 5 before', p => p.rise],
  ['br', 'Breaking through', 'U23, 2× minutes', 'An under-23 whose minutes doubled to 200+ over his club\'s last 5 games', p => p.br && p.br.on],
  ['ns', 'Not seen yet', '3.5+, never scouted', 'A player rated 3.5+ in his own league with no scout report', p => p.ns],
  ['watch', 'Watchlist', 'on the list', 'A player on the watchlist', p => !!p.watch],
];
let D = null, win = '7', view = 'all', by = 'game', tab = 'all', planScout = '';
// Past games (owner 2026-12-07, N65): 7, 14 or 21 days back ("past" = 21, as Home and old links);
// Covered only: By scout lists only the games a scout filed reports at (off by default, owner 2026-12-07)
const PAST_DAYS = {past7: 7, past14: 14, past: 21};
const isPast = w => w in PAST_DAYS;
const pastLabel = () => `Past ${PAST_DAYS[win]} days`;
let pastWin = 'past7', covOnly = false;
let bySq = {};                    // players by club, built once per load (speed)
// Leagues and Regions: tick any number; none ticked = all
const sel = {lg: new Set(), region: new Set(), day: new Set(), scout: new Set()};
const NOT_ASSIGNED = '__none';    // + Days (owner 2026-11-27)
const ANY = '__any';              // Any assigned (owner 2026-11-30, N33)
const dayKey = g => when(g.at).toLocaleDateString('en-CA', {timeZone: 'Europe/London'});        // YYYY-MM-DD, UK date
const open = new Set(), showAll = new Set();
const rmAsk = new Set();         // hand-added games whose Remove is waiting for a yes (owner 2026-12-04)
const planEdit = new Set();       // Scout plan games whose player list is open for editing

const when = s => new Date(s + (s.endsWith('Z') ? '' : 'Z'));
const day = d => d.toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long', timeZone: 'Europe/London'});
const dShort = d => d.toLocaleDateString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Europe/London'});
const hhmm = d => d.toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit', timeZone: 'Europe/London'});
const sDate = s => s ? new Date(s + 'T00:00:00Z').toLocaleDateString('en-GB', {day: 'numeric', month: 'short', timeZone: 'UTC'}) : '';
const club = n => String(n || '').replace(/\b(A?FC)\b/g, '').replace(/\s+/g, ' ').trim();
const ord = n => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'}[n % 10] || 'th'));
const lvl = p => p == null ? 'N' : p > 80 ? 'T' : p < 20 ? 'L' : 'A';
const sqName = id => (D.squads[String(id)] || {}).name;
// his player page, opened from Fixtures (the card's back link returns here)
const href = p => `/player/${encodeURIComponent(p.id)}/${p.lg}/${D.season}?back=${encodeURIComponent('/fixtures')}`;

// the IMPECT Form row (owner 2026-12-04, N46): the same three rules on Impect's IMPECT score
const IFORM = {i5: 'f5', i10: 'f10', irise: 'rise'};
function filt() {
  const g = n => [...document.querySelectorAll(`[data-g="${n}"] input:checked`)].map(i => i.value).filter(Boolean);
  return {verdict: g('verdict'), form: g('form'), iform: g('iform'), ov: +(g('ov')[0] || 0), age: +(g('age')[0] || 0), pos: g('pos'),
    watch: g('watch').length > 0, least: +(g('least')[0] || 1)};
}
const nOn = F => F.verdict.length + F.form.length + F.iform.length + (F.ov ? 1 : 0) + (F.age ? 1 : 0) + F.pos.length + (F.watch ? 1 : 0) + (F.least > 1 ? 1 : 0);
const playerFilterOn = F => view !== 'all' || nOn(F) - (F.least > 1 ? 1 : 0) > 0;
function playerOk(p, F, v = view) {
  if (!VIEWS.find(x => x[0] === v)[4](p)) return false;
  if (F.verdict.length && !F.verdict.some(x => x === 'disagree' ? p.dis : x === 'none' ? !p.seen : p.rep.some(r => r.v === x))) return false;
  if (F.form.length && !F.form.some(k => k === 'br' ? p.br && p.br.on : k === 'up' ? p.br && p.br.up : p[k])) return false;
  if (F.iform.length && !F.iform.some(k => p.im && p.im[IFORM[k]])) return false;
  if (F.ov && !(p.ov != null && p.ov >= F.ov)) return false;
  if (F.age && !(p.age != null && p.age < F.age)) return false;
  if (F.pos.length && !F.pos.includes(p.pos)) return false;
  if (F.watch && !p.watch) return false;
  return true;
}
// a player's reasons, strongest first (the Excel says the same: api/fixtures.why)
function why(p) {
  const w = [];
  // [class, label, what it means (hover)]
  if (p.watch) w.push(['pri', `Watchlist: ${p.watch}`, 'On the watchlist at this stage']);
  const pr = p.rep.find(r => PRI.includes(r.v));
  if (pr) w.push(['pri', pr.d ? `${pr.v} (${sDate(pr.d)})` : pr.v, 'A scout report with this verdict; every report is listed on the right']);
  if (p.dis) w.push(['dis', 'Scouts disagree', 'One report says Sign or Monitor Priority, another Don\'t sign']);
  if (p.f5) w.push(['form', `Top 20% in ${p.t5} of last 5 games`, 'Top 20% = better than 80% of games at his position in his league (club Overall per game, 20+ min)']);
  else if (p.f10) w.push(['form', `Top 20% in ${p.t10} of last 10 games`, 'Top 20% = better than 80% of games at his position in his league (club Overall per game, 20+ min)']);
  if (p.rise) w.push(['form', `Rising: ${p.rise_from}% → ${p.rise_to}% (last 5 games vs 5 before)`, `His average "better than %" over his last 5 games (${p.rise_to}%) against the 5 before (${p.rise_from}%): up ${p.rise_by} points`]);
  if (p.br && p.br.on) w.push(['br', `U23, minutes ${p.br.before} → ${p.br.after}`, `Breaking through: under 23, ${p.br.after} minutes in his club's last 5 games against ${p.br.before} in the 5 before`]);
  else if (p.br && p.br.up) w.push(['br', `Minutes up: ${p.br.before} → ${p.br.after}`, `${p.br.after} minutes in his club's last 5 games against ${p.br.before} in the 5 before (any age)`]);
  if (p.ns) w.push(['new', 'Never scouted, rated 3.5+', 'Season Overall 3.5+ in his own league and no scout report']);
  if (p.sug && p.sug.length) w.push(['mu', 'Possible scout report, not linked', 'A scout report that may be about him is not linked to him yet']);
  return w;
}
// Players are listed in a stated order (owner 2026-11-27; the Excel uses the same, api/fixtures._order):
// watchlist, Sign / Monitor Priority, scouts disagree, most reasons to watch, then season Overall.
const ORDER_LINE = 'Order: watchlist, Sign / Monitor Priority, scouts disagree, most reasons to watch, season Overall';
const byOrder = (a, b) => (!!b.watch - !!a.watch) || (!!b.pri - !!a.pri) || (!!b.dis - !!a.dis)
  || (why(b).length - why(a).length) || ((b.ov || 0) - (a.ov || 0));
const ticked = (g, p) => (g.watch || []).includes(String(p.id));
const isKey = (p, g) => p.pri || !!p.watch || ticked(g, p);
// Season Overall: ranked, or (under the ranking minutes, 180+) a score for the minutes he has
// played -- never a rank (owner 2026-11-30, N32 item 2)
const seasonOverall = p => p.ov != null ? `${p.ov.toFixed(2)}<div class="note">${ord(p.rk)} of ${p.of} at position</div>`
  : p.ovu != null ? `${p.ovu.toFixed(2)}<div class="note" data-tip="A score for the minutes he has played, against the ranked players at his position. Not ranked.">${p.ovu_min} min, not ranked</div>`
  : '<span class="note">not rated</span>';
const dots = (f, src) => f.length ? `<div class="fx-dots" aria-label="Last 5 games, ${src}">${f.slice(-5).map(x =>
  `<span class="fx-dot ${lvl(x)}" data-tip="${x == null ? 'Under 20 min: no rating' : `${src}: better than ${x}% of games at his position`}"></span>`).join('')}</div>` : '<span class="note">no game data</span>';
// owner 2026-12-04 (N46, option B): the club score and Impect's IMPECT score, one line each
const lastFive = p => (p.f.length || (p.fi || []).length)
  ? `<div class="fx-l5"><span class="fx-src">Overall</span>${dots(p.f, 'Overall')}</div><div class="fx-l5"><span class="fx-src">IMPECT</span>${dots(p.fi || [], 'IMPECT')}</div>`
  : '<span class="note">no game data</span>';

function gamesFor(F, v = view) {
  const q = $('fx-q').value.trim().toLowerCase();
  const on = v !== 'all' || nOn(F) - (F.least > 1 ? 1 : 0) > 0;
  return D.games.map(g => {
    const all = [...(bySq[g.hs] || []).map(p => ({...p, side: g.home})), ...(g.as === g.hs ? [] : (bySq[g.as] || []).map(p => ({...p, side: g.away})))];
    if (isPast(win)) {
      // a played game's players to show are its standouts (Top games), best game first
      const by = new Map(all.map(p => [String(p.id), p]));
      const st = (g.stand || []).map(x => by.has(String(x.pid)) ? {...by.get(String(x.pid)), gamePct: x.pct} : null).filter(Boolean);
      return {g, all, match: on ? st.filter(p => playerOk(p, F, 'all')) : st, on};
    }
    const match = (on ? all.filter(p => playerOk(p, F, v)) : all.filter(p => why(p).length))
      .sort(byOrder);
    return {g, all, match, on};
  }).filter(x => (!x.on || x.match.length >= F.least)
    && (!sel.lg.size || sel.lg.has(x.g.lg) || (sel.lg.has(HAND) && x.g.manual))
    && (!sel.day.size || sel.day.has(dayKey(x.g)))
    // where the game is played (the home club); a club with no region is never hidden
    && (!sel.region.size || sel.region.has(x.g.region[0] || x.g.region[1]) || (x.g.region[0] == null && x.g.region[1] == null))
    && (!q || `${x.g.home} ${x.g.away} ${x.all.map(p => p.n).join(' ')}`.toLowerCase().includes(q))
    && (!sel.scout.size || scoutsOf(x.g).some(n => sel.scout.has(n)) || (!scoutsOf(x.g).length && sel.scout.has(NOT_ASSIGNED))
         || (scoutsOf(x.g).length > 0 && sel.scout.has(ANY))));
}

// the filters in words, printed at the top of the Excel (what the scout was sent)
function filterWords(F) {
  const t = id => { const el = $(id); return el.value ? el.options ? el.options[el.selectedIndex].text : el.value : ''; };
  const lab = g => [...document.querySelectorAll(`[data-g="${g}"] input:checked`)].filter(i => i.value).map(i => i.parentElement.textContent.trim());
  const w = [view !== 'all' ? VIEWS.find(v => v[0] === view)[1] : '', ...lab('verdict'), ...lab('form'), ...lab('iform').map(x => 'IMPECT ' + x), ...lab('ov').map(x => 'Overall ' + x),
    ...lab('age'), ...lab('pos'), ...lab('watch'), F.least > 1 ? `at least ${F.least} matching players` : '',
    sel.day.size ? [...sel.day].sort().map(d => dShort(new Date(d + 'T12:00:00Z'))).join(', ') : '', sel.lg.size ? [...sel.lg].join(', ') : '', sel.region.size ? [...sel.region].join(', ') : '', sel.scout.size ? [...sel.scout].map(scoutLabel).join(', ') : '', $('fx-q').value ? `search "${$('fx-q').value}"` : ''];
  return [isPast(win) ? pastLabel() : `Next ${win} days`, ...w.filter(Boolean)].join('; ');
}

// ---- remembered settings (owner 2026-11-27): every filter lives in the address (shareable) and is
// remembered in this browser, so leaving Fixtures and coming back (the menu link) keeps them.
const SEP = '|';
const MORE = ['verdict', 'form', 'iform', 'ov', 'age', 'pos', 'watch', 'least'];
let pendingPos = new Set();
function saveState() {
  const ticks = g => [...document.querySelectorAll(`[data-g="${g}"] input:checked`)].map(i => i.value).join(SEP);
  const patch = {win: win === '7' ? '' : win, view: view === 'all' ? '' : view, by: by === 'game' ? '' : by,
    tab: tab === 'all' ? '' : tab, ps: planScout, cov: covOnly ? '1' : '',
    sort: $('fx-sort').value === 'time' ? '' : $('fx-sort').value, q: $('fx-q').value.trim(),
    lg: [...sel.lg].join(SEP), region: [...sel.region].join(SEP), day: [...sel.day].join(SEP), scout: [...sel.scout].join(SEP)};
  for (const g of MORE) patch[g] = g === 'pos' && !document.querySelector('#fx-pos input') ? [...pendingPos].join(SEP) : ticks(g);
  writeState(patch, {replace: true});
  rememberState('fixtures');
}
function applyState(st) {
  const list = k => (st[k] || '').split(SEP).filter(Boolean);
  win = ['7', '14', ...Object.keys(PAST_DAYS)].includes(st.win) ? st.win : '7';
  if (isPast(win)) pastWin = win;
  covOnly = st.cov === '1';
  view = VIEWS.some(v => v[0] === st.view) ? st.view : 'all';
  by = ['game', 'player', 'scout'].includes(st.by) ? st.by : 'game';
  tab = st.tab === 'plan' ? 'plan' : 'all';
  planScout = st.ps || '';
  $('fx-sort').value = st.sort === 'most' ? 'most' : 'time';
  $('fx-q').value = st.q || '';
  for (const k of ['lg', 'region', 'day', 'scout']) sel[k] = new Set(list(k));
  for (const g of MORE) {
    const on = new Set(list(g));
    if (g === 'pos') { pendingPos = on; continue; }
    for (const i of document.querySelectorAll(`[data-g="${g}"] input`)) i.checked = on.has(i.value);
  }
  if (MORE.some(g => list(g).length)) $('fx-more').open = true;
  winButtons();
  for (const x of $('fx-by').querySelectorAll('button')) x.setAttribute('aria-pressed', String(x.dataset.b === by));
}

// the window buttons: Past games is pressed for any of its 7 / 14 / 21 days
function winButtons() {
  for (const x of $('fx-win').querySelectorAll('button')) x.setAttribute('aria-pressed', String(x.dataset.w === win || (isPast(win) && isPast(x.dataset.w))));
  $('fx-days').hidden = !isPast(win);
  for (const x of $('fx-days').querySelectorAll('button')) x.setAttribute('aria-pressed', String(x.dataset.d === win));
}
function draw() {
  if (!D) return;
  saveState();
  const F = filt(), past = isPast(win);
  // the two tabs (owner 2026-11-30, N33); Scout plan is for coming games
  const t = past ? 'all' : tab, nPlan = D.games.filter(g => g.scout).length;
  $('fx-n-all').textContent = D.games.length;
  $('fx-n-plan').textContent = nPlan;
  $('fx-tabs').querySelector('[data-t="plan"]').hidden = past;
  for (const b of $('fx-tabs').querySelectorAll('[data-t]')) b.setAttribute('aria-selected', String(b.dataset.t === t));
  $('fx-filters').hidden = t === 'plan';
  $('fx-listbar').hidden = t === 'plan';
  $('fx-planbar').hidden = t !== 'plan';
  if (t === 'plan') { $('fx-key').hidden = true; return drawPlan(); }
  $('fx-more-n').textContent = nOn(F) ? `(${nOn(F)} on)` : '';
  $('fx-sec-views').hidden = past;
  // Past games: what Standout means, in one line (owner 2026-11-27; the missed-player label was removed 2026-12-04)
  $('fx-key').hidden = !past;
  $('fx-key').innerHTML = '<b>Standout</b> = a Top game here (better than 80% of games at his position).';
  if (!past) $('fx-views').innerHTML = VIEWS.map(([k, l, d, t]) => {
    const n = gamesFor(F, k).length;
    return `<button type="button" class="fx-view" data-v="${k}" aria-pressed="${k === view}" data-tip="${esc(t)}"><b>${n}</b><i>${esc(l)}</i><span>${esc(d)}</span></button>`;
  }).join('');
  const all = gamesFor(F, past ? 'all' : view);
  // Covered only (N65): By scout, past games -- the games with a scout report
  const cov = past && by === 'scout';
  $('fx-cov').hidden = !cov;
  $('fx-cov').classList.toggle('on', covOnly);
  $('fx-cov').setAttribute('aria-checked', String(covOnly));
  const rows = cov && covOnly ? all.filter(r => (r.g.reports || []).length) : all;
  const total = D.games.length, hidden = total - all.length, notCov = all.length - rows.length;
  const nRep = D.games.reduce((s, g) => s + (g.reports || []).length, 0);
  $('fx-summary').textContent = past
    ? `${pastLabel()}: ${total} games, ${D.games.filter(g => (g.reports || []).length).length} covered, ${nRep} scout report${nRep === 1 ? '' : 's'}`
    : `Next ${win} days: ${total} games`;
  const filtered = hidden || (view !== 'all' && !past) || nOn(F) || $('fx-q').value || sel.lg.size || sel.region.size || sel.day.size || sel.scout.size;
  $('fx-status').innerHTML = `<span>Showing <b>${rows.length}</b> of ${total} games${hidden ? `, <b>${hidden}</b> hidden by filters` : ''}${notCov ? `, <b>${notCov}</b> not covered hidden` : ''}</span>`
    + (filtered ? '<button type="button" class="fx-link" id="fx-clear">Clear filters</button>' : '');
  // the Excel covers exactly what is shown: these games, and (with a player filter on) these players
  const pids = !past && rows.length && rows[0].on ? [...new Set(rows.flatMap(r => r.match.map(p => p.id)))].join(',') : '';
  $('fx-xl').href = `/api/fixtures/xlsx?win=${win}&keys=${encodeURIComponent(rows.map(r => r.g.key).join(','))}`
    + (pids ? `&pids=${encodeURIComponent(pids)}` : '') + `&f=${encodeURIComponent(filterWords(F))}`;
  // Past games: By game or By scout (who went where); By player is for coming games
  $('fx-by').querySelector('[data-b="player"]').hidden = past;
  if (by === 'player' && !past) return drawPlayers(rows);
  if (by === 'scout') return drawScouts(rows);
  if (!rows.length) { $('fx-list').innerHTML = `<p class="note">${total ? 'No games match. Clear a filter to see more.' : 'No games in this window.'}</p>`; return; }
  rows.sort((a, b) => past ? when(b.g.at) - when(a.g.at) : when(a.g.at) - when(b.g.at));
  const days = [];
  for (const r of rows) { const d = day(when(r.g.at)); let x = days.find(y => y.d === d); if (!x) days.push(x = {d, rows: []}); x.rows.push(r); }
  if ($('fx-sort').value === 'most' && !past) for (const x of days) x.rows.sort((a, b) => b.match.length - a.match.length || when(a.g.at) - when(b.g.at));
  $('fx-list').innerHTML = days.map(x => `<div class="fx-day"><span>${esc(x.d)}</span><span>${x.rows.length} game${x.rows.length > 1 ? 's' : ''}</span></div>`
    + `<table class="fx-t">${GAME_COLS}<tbody>${x.rows.map(r => past ? pastRow(r) : gameRow(r)).join('')}</tbody></table>`).join('');
}
// the same column widths in every day's table, so the columns line up down the page
const GAME_COLS = '<colgroup><col class="c-time"><col class="c-game"><col class="c-sig"><col class="c-as"></colgroup>';

function counts(r) {
  const c = (cls, n, l) => n ? `<span class="fx-cnt ${cls}"><b>${n}</b> ${l}</span>` : '';
  const a = r.all, reps = a.reduce((s, p) => s + p.rep.length, 0);
  const chips = c('pri', a.filter(p => p.pri).length, 'Sign / MP') + c('dis', a.filter(p => p.dis).length, 'disagree')
    + c('form', a.filter(p => p.f5 || p.f10).length, 'in form') + c('form', a.filter(p => p.rise).length, 'rising')
    + c('br', a.filter(p => p.br && p.br.on).length, 'breaking through') + c('br', a.filter(p => p.br && p.br.up && !p.br.on).length, 'minutes up')
    + c('new', a.filter(p => p.ns).length, 'not seen');
  return (chips ? `<div class="fx-chiprow">${chips}</div>` : '')
    + `<div class="fx-reps">${reps ? `${reps} scout report${reps > 1 ? 's' : ''}` : 'No scout reports'}</div>`;
}
// The scout for a game (owner 2026-12-04, N51): a drop-down of the scouts on the scout reports,
// A-Z; the last option, "Assign a new scout…", opens a box to type a name (most scouts have no
// account). A name already on a game in this window is listed too, so it can be picked again.
// A scout login sees only his own games (D3): the server sends no other game's scout.
const nWatch = g => (g.watch || []).length;
const watchPill = g => g.scout ? `<span class="fx-pill w">${nWatch(g)} to watch</span>` : '';
function assignCell(g) {
  const name = g.scout;
  if (!D.can_assign) return name ? `<span class="fx-pill as">Your game</span>${howPill(g)}${watchPill(g)}` : '';
  return scoutBox(g) + unBtn(g) + howSeg(g) + watchPill(g);
}
// Live or Video (owner 2026-12-04, N47): chosen once a scout is assigned; a new one starts Live
const HOWS = ['Live', 'Video'];
const howSeg = g => g.scout ? `<span class="fx-how" role="group" aria-label="Live or Video">${HOWS.map(h =>
  `<button type="button" data-how="${esc(g.key)}" data-v="${h}" aria-pressed="${g.how === h}">${h}</button>`).join('')}</span>` : '';
const howPill = g => g.scout && g.how ? `<span class="fx-pill">${esc(g.how)}</span>` : '';
const NEW_SCOUT = '__new__';
function scoutNames() {
  const on = D.games.map(g => g.scout).filter(Boolean);
  const seen = new Map();
  for (const n of [...(D.report_scouts || []), ...on]) if (!seen.has(n.toLowerCase())) seen.set(n.toLowerCase(), n);
  return [...seen.values()].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
}
function scoutBox(g) {
  const cur = (g.scout || '').toLowerCase();
  return `<select class="ctl fx-assign" data-as="${esc(g.key)}" aria-label="Scout for ${esc(club(g.home))} v ${esc(club(g.away))}">`
    + (g.scout ? '' : '<option value="" selected>Assign a scout</option>')
    + scoutNames().map(n => `<option value="${esc(n)}"${n.toLowerCase() === cur ? ' selected' : ''}>${esc(n)}</option>`).join('')
    + `<option value="${NEW_SCOUT}">Assign a new scout…</option></select>`;
}
// "Assign a new scout…": the drop-down becomes a name box; Enter saves, Esc or an empty box goes back
function newScoutBox(sel) {
  const box = document.createElement('input');
  Object.assign(box, {className: 'ctl fx-assign', placeholder: "New scout's name", autocomplete: 'off', maxLength: 80});
  box.dataset.as = sel.dataset.as;
  box.setAttribute('aria-label', sel.getAttribute('aria-label'));
  sel.replaceWith(box);
  box.focus();
  box.addEventListener('keydown', e => { if (e.key === 'Escape') { box.value = ''; box.blur(); } });
  box.addEventListener('blur', () => { if (!box.value.trim()) draw(); });
}
// owner 2026-12-04 (N42): one click to take the scout off a game
const unBtn = g => g.scout ? `<button type="button" class="btn small fx-un" data-un="${esc(g.key)}">Unassign</button>` : '';
// the Watch column: ticked = his scout watches him (owner 2026-11-30, N33, D2). The head of
// recruitment ticks; a scout sees the ticks on his own games.
const showWatch = g => D.can_assign || !!g.scout;
// owner 2026-12-04: every save says so; a tick with no scout says why it is greyed out
const NEED_SCOUT = 'Assign a scout first';
let sayT;
function say(text, kind = 'ok') {                       // kind: ok | info | bad (bad stays until closed)
  const m = $('fx-msg'); clearTimeout(sayT);
  m.className = `fx-msg ${kind}`;
  m.innerHTML = `<span>${esc(text)}</span>` + (kind === 'bad' ? '<button type="button" class="fx-msg-x" aria-label="Close">×</button>' : '');
  m.hidden = false;
  if (kind !== 'bad') sayT = setTimeout(() => { m.hidden = true; }, 3000);
}
const gameName = g => `${club(g.home)} v ${club(g.away)}`;
function watchCell(g, p) {
  const on = ticked(g, p);
  if (!D.can_assign) return `<td class="fx-wc">${on ? '<span class="fx-tick" aria-label="To watch">✓</span>' : ''}</td>`;
  return `<td class="fx-wc"${g.scout ? '' : ` data-tip="${NEED_SCOUT}"`}><input type="checkbox" data-w="${esc(g.key)}|${esc(p.id)}" aria-label="Watch ${esc(p.n)}"`
    + `${on ? ' checked' : ''}${g.scout ? '' : ' disabled'}></td>`;
}
// games added by hand (owner 2026-12-04, option A): a pill on the row, and one Leagues option
// that lists them all whatever competition was typed; the grey line shows only the competition
const HAND = 'Added by hand';
const handPill = g => g.manual ? `<span class="fx-pill hand">${HAND}</span>` : '';
function where(g) {
  const reg = [...new Set(g.region.map(r => r || 'Region unknown'))].join(' / ');
  const lg = g.manual && g.lg === HAND ? '' : g.lg;
  return `${lg ? esc(lg) + ' · ' : ''}${esc(reg)}`;
}
const timeCell = (t, withDay) => `<td class="fx-time">${withDay ? `${esc(dShort(t))}<div class="note">${hhmm(t)}</div>` : hhmm(t)}</td>`;
function gameRow(r, withDay = false) {
  const g = r.g, o = open.has(g.key), t = when(g.at);
  const top = r.match.slice(0, 3).map(p => `<a class="fx-pl" href="${href(p)}"><b>${esc(p.n)}</b></a> ${esc((why(p)[0] || ['', p.pos])[1])}`).join(' · ');
  const more = r.match.length > 3 ? ` · +${r.match.length - 3} more` : '';
  let h = `<tr class="fx-row${o ? ' open' : ''}" data-k="${esc(g.key)}" tabindex="0" aria-expanded="${o}">`
    + timeCell(t, withDay)
    + `<td class="fx-game"><div><span class="fx-chev" aria-hidden="true">›</span><b>${esc(club(g.home))}</b> v <b>${esc(club(g.away))}</b></div>`
    + `<div class="fx-where">${where(g)}</div>`
    + `<div class="fx-who">${top ? (r.on ? 'Matching: ' : 'Watch: ') + top + more : 'No one flagged'}</div></td>`
    + `<td class="fx-counts">${counts(r) || (g.manual ? '' : '<span class="note">—</span>')}${handPill(g)}</td>`
    + `<td class="fx-assign-c">${assignCell(g)}</td></tr>`;
  if (o) h += `<tr class="fx-open"><td colspan="4"><div class="fx-panel">${gameBody(r)}</div></td></tr>`;
  return h;
}
function playerRow(p, out = false, next = null, g = null) {
  const w = why(p);
  const hist = p.rep.length ? p.rep.map(x => `<b>${esc(x.v || '—')}</b> ${esc(sDate(x.d))}${x.s ? ` (${esc(x.s)})` : ''}`).join('<br>') : '<span class="note">Never scouted</span>';
  const sug = (p.sug || []).map(s => `<div class="fx-sug">Possible report: <b>${esc(s.name)}</b>, ${esc(s.club)}, ${esc(s.v || '—')} ${esc(sDate(s.d))}`
    + (D.can_assign ? ` <button type="button" class="fx-link" data-link="${esc(s.sid)}" data-pid="${esc(p.id)}">Link</button>` : '') + '</div>').join('');
  return `<tr class="${out ? 'out' : ''}${g && ticked(g, p) ? ' on' : ''}">${g ? watchCell(g, p) : ''}<td class="fx-nm"><a href="${href(p)}" class="fx-pl"><b>${esc(p.n)}</b></a>`
    + `<div>${esc(club(p.side || sqName(p.sq)))} · ${esc(p.pos || '—')}${p.age != null ? ' · ' + p.age : ''}</div></td>`
    + `<td>${w.map(([c, t, d]) => `<span class="fx-why ${c}" data-tip="${esc(d)}">${esc(t)}</span>`).join('') || '<span class="note">—</span>'}${out ? '<div class="note">outside your filters</div>' : ''}</td>`
    + `<td>${lastFive(p)}</td>`
    + `<td>${seasonOverall(p)}</td>`
    + (next ? `<td>${next}</td>` : '') + `<td class="fx-hist">${hist}${sug}</td></tr>`;
}
// fixed column widths (colgroup + table-layout: fixed) so every player table lines up
const HEAD = (next, watch = false) => `<table class="fx-ps"><colgroup>${watch ? '<col class="c-w">' : ''}<col class="c-p"><col class="c-why"><col class="c-l5"><col class="c-ov">${next ? '<col class="c-next">' : ''}<col class="c-rep"></colgroup>`
  + `<thead><tr>${watch ? '<th class="fx-wc">Watch</th>' : ''}<th>Player</th><th>Why watch</th><th>Last 5 games</th><th>Season Overall</th>${next ? '<th>Next game</th>' : ''}<th>Scout reports</th></tr></thead><tbody>`;
// the scout line at the top of an open game: who goes, how many he watches
function panelHead(g) {
  if (D.can_assign) return `<div class="fx-ph">${g.scout ? `<span class="fx-pill as">${esc(g.scout)}</span>${watchPill(g)}<span class="note">Tick who he watches.</span>`
    : '<span class="note">Assign a scout above (any name), then tick who he watches.</span>'}</div>`;
  return g.scout ? `<div class="fx-ph"><span class="fx-pill as">Your game</span><span class="note">You watch the ${nWatch(g)} ticked player${nWatch(g) === 1 ? '' : 's'}.</span></div>` : '';
}
function gameBody(r) {
  const g = r.g, w = showWatch(g), row = (p, out) => playerRow(p, out, null, w ? g : null);
  const shown = new Set(r.match.map(p => p.id));
  const keyOut = r.all.filter(p => isKey(p, g) && !shown.has(p.id));
  let h = panelHead(g) + `<div class="fx-sub">${r.on ? 'Matching your filters' : 'Worth watching'} (${r.match.length})<span class="fx-ord">${ORDER_LINE}</span></div>`;
  h += r.match.length ? HEAD(false, w) + r.match.map(p => row(p)).join('') + '</tbody></table>' : '<p class="note">No one.</p>';
  if (keyOut.length) h += `<div class="fx-sub">Also in this game: scout priorities and watchlist (${keyOut.length})</div>${HEAD(false, w)}${keyOut.map(p => row(p, true)).join('')}</tbody></table>`;
  const rest = r.all.filter(p => !shown.has(p.id) && !isKey(p, g)).sort((a, b) => (b.ov || 0) - (a.ov || 0));
  if (showAll.has(r.g.key)) h += `<div class="fx-sub">Everyone else who has played for these clubs this season (${rest.length})</div>${HEAD(false, w)}${rest.map(p => row(p)).join('')}</tbody></table>`;
  else if (rest.length) h += `<p><button type="button" class="fx-link" data-all="${esc(r.g.key)}">Show the other ${rest.length} players</button></p>`;
  if (!r.all.length) h += '<p class="note">We hold no players for these clubs.</p>';
  if (r.g.manual && (D.can_assign || r.g.added_by === D.me)) {
    const id = esc(r.g.key.slice(2));
    h += rmAsk.has(id)
      ? `<p class="fx-rmask"><b>${esc(`Remove ${gameName(r.g)}?`)}</b> <button type="button" class="btn small danger" data-rmyes="${id}">Remove</button> <button type="button" class="btn small" data-rmno="${id}">Cancel</button></p>`
      : `<p><button type="button" class="fx-link" data-rm="${id}">Remove this game</button></p>`;
  }
  return h;
}
// Past games (owner 2026-11-27, option A): who covered each game, and who stood out in it --
// players with a Top game (club Overall better than 80% of games at his position, 20+ min).
// Owner 2026-12-04: no missed-player label -- a standout with no scout report at all says "Never scouted"
// (the same as the Never scouted filter). Who reported whom at a game is listed By scout.
const reportedAt = (p, g) => (g.reports || []).some(r => r.pid != null && String(r.pid) === String(p.id));
const NEVER_TIP = 'No scout report on him yet (any game)';
function coveredText(g) {
  if ((g.covered || []).length) return 'Covered by ' + g.covered.map(c => `${esc(c.name)} (${c.n} report${c.n > 1 ? 's' : ''})`).join(', ');
  if (g.scout) return `Assigned: ${esc(g.scout)}, no report yet`;
  return '<span class="note">Not covered</span>';
}
function pastRow(r, withDay = false, scout = null) {
  const g = r.g, o = open.has(g.key), n = (g.reports || []).length, nev = r.match.filter(p => !p.seen).length;
  const chips = (n ? `<span class="fx-cnt pri"><b>${n}</b> scout report${n > 1 ? 's' : ''}</span>` : '')
    + (r.match.length ? `<span class="fx-cnt form" data-tip="Standout = a Top game here (better than 80% of games at his position)."><b>${r.match.length}</b> ${r.on ? 'matching ' : ''}standout${r.match.length > 1 ? 's' : ''}</span>` : '')
    + (nev ? `<span class="fx-cnt new" data-tip="Standouts with no scout report on them yet (any game)"><b>${nev}</b> never scouted</span>` : '');
  let h = `<tr class="fx-row${o ? ' open' : ''}" data-k="${esc(g.key)}" tabindex="0" aria-expanded="${o}">${timeCell(when(g.at), withDay)}`
    + `<td class="fx-game"><div><span class="fx-chev" aria-hidden="true">›</span><b>${esc(club(g.home))}</b> v <b>${esc(club(g.away))}</b></div><div class="fx-where">${where(g)}</div>`
    + `<div class="fx-who">${coveredText(g)}</div></td>`
    + `<td class="fx-counts"><div class="fx-chiprow">${chips || '<span class="note">No report, no standout</span>'}</div>${handPill(g)}</td>`
    + `<td class="fx-assign-c">${n ? '<a href="/scout-reports" class="fx-link">Open Scout reports</a>' : ''}</td></tr>`;
  if (o) h += `<tr class="fx-open"><td colspan="4"><div class="fx-panel">${pastBody(r, scout)}</div></td></tr>`;
  return h;
}
function pastBody(r, scout = null) {
  const g = r.g;
  if (scout && scout !== NOT_ASSIGNED) return scoutPastBody(r, scout);
  let h = `<div class="fx-sub">Scout reports from this game (${(g.reports || []).length})</div>`;
  h += (g.reports || []).length ? '<table class="fx-ps"><colgroup><col class="c-p"><col class="c-ov"><col></colgroup><thead><tr><th>Player reported</th><th>Verdict</th><th>Scout</th></tr></thead><tbody>'
    + g.reports.map(x => `<tr><td class="fx-nm"><b>${esc(x.p)}</b></td><td>${esc(x.v || '—')}</td><td>${esc(x.s || '')}</td></tr>`).join('') + '</tbody></table>'
    : '<p class="note">No scout report for this game.</p>';
  h += `<div class="fx-sub">${r.on ? 'Standouts matching your filters' : 'Standouts: a Top game (better than 80% of games at his position)'} (${r.match.length})<span class="fx-ord">${ORDER_LINE}</span></div>`;
  if (!r.match.length) return h + '<p class="note">No one had a Top game here' + (r.on ? ' who matches your filters' : '') + '.</p>';
  return h + standoutTable(r.match);
}
function standoutTable(list) {
  return '<table class="fx-ps"><colgroup><col class="c-p"><col class="c-in"><col class="c-why"><col class="c-ov"><col class="c-rep"></colgroup><thead><tr><th>Player</th><th>In this game</th><th>Why watch</th><th>Season Overall</th><th>Scout reports</th></tr></thead><tbody>'
    + list.map(p => {
      const w = why(p).filter(x => x[0] !== 'new');     // "Never scouted" is shown once, beside the Top game
      return `<tr><td class="fx-nm"><a href="${href(p)}" class="fx-pl"><b>${esc(p.n)}</b></a><div>${esc(club(p.side))} · ${esc(p.pos || '—')}${p.age != null ? ' · ' + p.age : ''}</div></td>`
        + `<td><span class="fx-why form">Top game: ${p.gamePct}%</span>${!p.seen ? `<span class="fx-why new" data-tip="${NEVER_TIP}">Never scouted</span>` : ''}</td>`
        + `<td>${w.map(([c, t, d]) => `<span class="fx-why ${c}" data-tip="${esc(d)}">${esc(t)}</span>`).join('') || '<span class="note">—</span>'}</td>`
        + `<td>${seasonOverall(p)}</td>`
        + `<td class="fx-hist">${p.rep.length ? p.rep.map(x => `<b>${esc(x.v || '—')}</b> ${esc(sDate(x.d))}${x.s ? ` (${esc(x.s)})` : ''}`).join('<br>') : '<span class="note">Never scouted</span>'}</td></tr>`;
    }).join('') + '</tbody></table>';
}
function drawPlayers(rows) {
  const seen = new Map();
  for (const r of [...rows].sort((a, b) => when(a.g.at) - when(b.g.at)))
    for (const p of r.match) if (!seen.has(p.id)) seen.set(p.id, {p, g: r.g});
  const list = [...seen.values()].sort((a, b) => byOrder(a.p, b.p));
  if (!list.length) { $('fx-list').innerHTML = '<p class="note">No players match. Clear a filter to see more.</p>'; return; }
  $('fx-list').innerHTML = `<div class="tw">${HEAD(true)}${list.map(({p, g}) => {
    const t = when(g.at), home = p.sq === g.hs, as = g.scout;
    return playerRow(p, false, `${dShort(t)} ${hhmm(t)}<div class="note">${home ? 'v ' + esc(club(g.away)) : '@ ' + esc(club(g.home))}${as ? ' · ' + esc(as) : ''}</div>`);
  }).join('')}</tbody></table></div>`;
}

const scoutLabel = v => v === ANY ? (isPast(win) ? 'Any covered' : 'Any assigned') : v === NOT_ASSIGNED ? (isPast(win) ? 'Not covered' : 'Not assigned') : v;
// a game's scouts: the one assigned, and (past games) everyone who filed a report at it
const scoutsOf = g => [...new Set([g.scout, ...(g.covered || []).map(c => c.name)].filter(Boolean))];
// Scouts filter: every scout in this window, then "Not assigned" (past: "Not covered")
function scoutFilterList() {
  const names = [...new Set(D.games.flatMap(scoutsOf))].sort();
  for (const x of [...sel.scout]) if (x !== NOT_ASSIGNED && x !== ANY && !names.includes(x)) sel.scout.delete(x);
  const n = v => D.games.filter(g => v === NOT_ASSIGNED ? !scoutsOf(g).length : v === ANY ? scoutsOf(g).length : scoutsOf(g).includes(v)).length;
  // Any assigned first (owner 2026-11-30, N33), then each scout, then Not assigned
  $('fx-scout-list').innerHTML = [ANY, ...names, NOT_ASSIGNED].map(v =>
    `<label${v === ANY ? ' class="fx-any"' : ''}><input type="checkbox" value="${esc(v)}"${sel.scout.has(v) ? ' checked' : ''}>${esc(scoutLabel(v))} <span class="note">(${n(v)})</span></label>`).join('');
  if (typeof msLabels === 'function' && $('fx-scout-btn')) msLabels();
}
// By scout (owner 2026-12-04): each scout's games as the By game rows, opened the same way; the
// day is shown on each row. A past game opened under a scout shows his reports (verdict, season
// Overall, his "better than %" in that game) and the standouts nobody reported.
const OV_TIP = 'Season Overall in his own league';
const NOT_LINKED = '<span class="note" data-tip="Report not linked to a player yet">—</span>';
const ovCell = p => p.ov != null ? `<span data-tip="${OV_TIP}: ${ord(p.rk)} of ${p.of} at position">${p.ov.toFixed(2)}</span>`
  : p.ovu != null ? `<span class="note" data-tip="${p.ovu_min} min, not ranked">${p.ovu.toFixed(2)}*</span>`
  : '<span class="note" data-tip="Not rated">—</span>';
const pctCell = v => v == null ? '<span class="note" data-tip="No score: under 20 min or no game data">—</span>' : `${v}%`;
const playerOf = pid => pid != null && D.players[String(pid)] ? {...D.players[String(pid)], id: pid} : null;
function scoutPastBody(r, scout) {
  const g = r.g, mine = (g.reports || []).filter(x => x.s === scout);
  let h = `<div class="fx-sub">His reports from this game (${mine.length})</div>`;
  // owner 2026-12-07 (N65): Grade, Season Overall, Game Overall, and the full report one click away
  h += mine.length ? '<table class="fx-ps fx-his"><colgroup><col class="c-p"><col class="c-v"><col class="c-gr"><col class="c-num"><col class="c-num"><col class="c-open"></colgroup>'
    + '<thead><tr><th>Player</th><th>Verdict</th><th>Grade</th><th>Season Overall</th><th>Game Overall</th><th></th></tr></thead><tbody>'
    + mine.map(x => { const p = playerOf(x.pid);
        return `<tr><td class="fx-nm">${p ? `<a href="${href(p)}" class="fx-pl"><b>${esc(p.n)}</b></a><div>${esc(club(sqName(p.sq)))} · ${esc(p.pos || '—')}</div>` : `<b>${esc(x.p || '—')}</b>`}</td>`
          + `<td><b>${esc(x.v || '—')}</b></td>`
          + `<td>${x.grade ? `<span class="fx-gr ${esc(x.grade)}">${esc(x.grade)}</span>` : '<span class="note">—</span>'}</td>`
          + `<td class="num">${p ? ovCell(p) : NOT_LINKED}</td>`
          + `<td class="num" data-tip="This game: better than this % of games at his position (20+ min)">${p ? pctCell((g.gp || {})[String(x.pid)]) : NOT_LINKED}</td>`
          + `<td class="fx-opn">${x.sid ? `<a class="btn" href="/scout-reports?open=${encodeURIComponent(x.sid)}">Open report</a>` : ''}</td></tr>`; }).join('')
    + '</tbody></table>'
    : `<p class="note">${(g.reports || []).length ? 'No report from him at this game.' : 'No report from this game yet.'}</p>`;
  const rest = r.match.filter(p => !reportedAt(p, g));
  h += `<div class="fx-sub">Standouts not reported (${rest.length})<span class="fx-ord">${ORDER_LINE}</span></div>`;
  return h + (rest.length ? standoutTable(rest) : `<p class="note">${r.match.length ? 'Every standout was reported.' : 'No one had a Top game here.'}</p>`);
}
function drawScouts(rows) {
  if (!rows.length) { $('fx-list').innerHTML = '<p class="note">No games match. Clear a filter to see more.</p>'; return; }
  const groups = {};
  for (const r of rows) { const ns = scoutsOf(r.g); for (const n of (ns.length ? ns : [NOT_ASSIGNED])) (groups[n] ||= []).push(r); }
  const past = isPast(win);
  const keys = Object.keys(groups).filter(k => k !== NOT_ASSIGNED).sort().concat(groups[NOT_ASSIGNED] ? [NOT_ASSIGNED] : []);
  $('fx-list').innerHTML = keys.map(k => {
    const rs = groups[k].sort((a, b) => past ? when(b.g.at) - when(a.g.at) : when(a.g.at) - when(b.g.at));
    return `<div class="fx-scout-h"><b>${esc(k === NOT_ASSIGNED ? (past ? 'Not covered' : 'Not assigned') : k)}</b><span>${rs.length} game${rs.length > 1 ? 's' : ''}</span></div>`
      + `<table class="fx-t fx-bys">${GAME_COLS}<tbody>${rs.map(r => past ? pastRow(r, true, k) : gameRow(r, true)).join('')}</tbody></table>`;
  }).join('');
}
function fillSelects() {
  const list = (k, vals) => { $(`fx-${k}-list`).innerHTML = vals.map(v =>
    `<label><input type="checkbox" value="${esc(v)}"${sel[k].has(v) ? ' checked' : ''}>${esc(v)}</label>`).join(''); };
  scoutFilterList();
  list('lg', [...new Set(D.games.map(g => g.lg))].filter(v => v !== HAND).sort());
  const nHand = D.games.filter(g => g.manual).length;      // first, only when there is one
  if (!nHand) sel.lg.delete(HAND);
  else $('fx-lg-list').insertAdjacentHTML('afterbegin',
    `<label class="fx-any"><input type="checkbox" value="${HAND}"${sel.lg.has(HAND) ? ' checked' : ''}>${HAND} <span class="note">(${nHand})</span></label>`);
  list('region', D.regions);
  // the days in this window, with their number of games
  const days = {};
  for (const g of D.games) days[dayKey(g)] = (days[dayKey(g)] || 0) + 1;
  for (const d of [...sel.day]) if (!days[d]) sel.day.delete(d);
  $('fx-day-list').innerHTML = Object.keys(days).sort().map(d =>
    `<label><input type="checkbox" value="${d}"${sel.day.has(d) ? ' checked' : ''}>${esc(dShort(new Date(d + 'T12:00:00Z')))} <span class="note">(${days[d]} game${days[d] > 1 ? 's' : ''})</span></label>`).join('');
  msLabels();
  const posCur = new Set([...document.querySelectorAll('#fx-pos input:checked')].map(i => i.value).concat([...pendingPos]));
  pendingPos = new Set();
  $('fx-pos').innerHTML = [...new Set(Object.values(D.players).map(p => p.pos).filter(Boolean))].sort()
    .map(p => `<label><input type="checkbox" value="${esc(p)}"${posCur.has(p) ? ' checked' : ''}>${esc(p)}</label>`).join('');
  $('fx-clubs').innerHTML = D.clubs.map(c => `<option value="${esc(c.name)}">${esc(c.lg)}</option>`).join('');
}
// Each window is kept once loaded (owner 2026-12-04, speed B): switching back is instant. Any
// change (assign, tick, add, remove, link) clears the kept windows; they also expire after 5 min.
const kept = {}, KEEP_MS = 5 * 60 * 1000;
const forget = () => { for (const k of Object.keys(kept)) delete kept[k]; };
const write = (...a) => { forget(); return api(...a); };
const reload = () => load(true, true);   // after a save, in the background (owner 2026-12-04, N42)
async function load(fresh = false, quiet = false) {
  const w = win, k = kept[w];
  if (!fresh && k && Date.now() - k.t < KEEP_MS) D = k.d;
  else {
    if (!quiet) $('fx-list').innerHTML = '<p class="note">Loading…</p>';
    let d;
    try { d = await api(`/api/fixtures?win=${w}`); }
    catch (e) { if (w === win) $('fx-list').innerHTML = `<p class="note">Could not load the games (${esc(e.message)}).</p>`; return; }
    kept[w] = {d, t: Date.now()};
    if (w !== win) return;              // the user switched window while this one was loading
    D = d;
  }
  bySq = {};
  for (const [id, p] of Object.entries(D.players)) (bySq[p.sq] ||= []).push({...p, id});
  if (quiet) { fillSelects(); draw(); return; }   // after a save: keep open games open, no Loading…
  open.clear(); showAll.clear();
  fillSelects();
  if (!isPast(win)) { const r = gamesFor(filt()).sort((a, b) => b.match.length - a.match.length)[0]; if (r) open.add(r.g.key); }
  draw();
}

// ---- Scout plan (owner 2026-11-30, N33): the games given to a scout, by day, with the players
// he is to watch. The head of recruitment changes the scout and the players here; a scout sees
// his own games only (D3) and downloads his own file (D1).
const gamePlayers = g => [...(bySq[g.hs] || []).map(p => ({...p, side: g.home})),
  ...(g.as === g.hs ? [] : (bySq[g.as] || []).map(p => ({...p, side: g.away})))];
function drawPlan() {
  const mine = D.games.filter(g => g.scout);
  const names = [...new Set(mine.map(g => g.scout))].sort((a, b) => a.localeCompare(b));
  if (planScout && !names.includes(planScout)) planScout = '';
  $('fx-ps-wrap').hidden = !D.can_assign;
  $('fx-ps').innerHTML = `<option value="">All scouts (${mine.length} game${mine.length === 1 ? '' : 's'})</option>`
    + names.map(n => `<option value="${esc(n)}"${n === planScout ? ' selected' : ''}>${esc(n)} (${mine.filter(g => g.scout === n).length})</option>`).join('');
  const one = $('fx-plan-one'), all = $('fx-plan-all');
  all.hidden = !D.can_assign;
  all.href = `/api/fixtures/plans.xlsx?win=${win}`;
  one.classList.remove('off'); delete one.dataset.tip;
  if (!D.can_assign) { one.textContent = '⬇ Download my plan'; one.href = `/api/fixtures/plan.xlsx?win=${win}`; }
  else if (planScout) { one.textContent = `⬇ Download for ${planScout}`; one.href = `/api/fixtures/plan.xlsx?win=${win}&scout=${encodeURIComponent(planScout)}`; }
  else { one.textContent = '⬇ Download for a scout'; one.removeAttribute('href'); one.classList.add('off'); one.dataset.tip = 'Pick a scout first'; }
  $('fx-summary').textContent = D.can_assign ? `Next ${win} days: ${D.games.length} games, ${mine.length} assigned` : `Next ${win} days: your games only`;
  const gs = mine.filter(g => !planScout || g.scout === planScout).sort((a, b) => when(a.at) - when(b.at));
  if (!gs.length) {
    $('fx-list').innerHTML = `<p class="note fx-empty">${D.can_assign ? 'No games assigned in this window. Assign a scout to a game under All games.' : 'No games assigned to you in this window.'}</p>`;
    return;
  }
  const days = [];
  for (const g of gs) { const d = day(when(g.at)); let x = days.find(y => y.d === d); if (!x) days.push(x = {d, g: []}); x.g.push(g); }
  $('fx-list').innerHTML = days.map(x => `<div class="fx-day"><span>${esc(x.d)}</span><span>${x.g.length} game${x.g.length > 1 ? 's' : ''}</span></div>`
    + x.g.map(planGame).join('')).join('');
}
function planGame(g) {
  const ps = gamePlayers(g), edit = D.can_assign && planEdit.has(g.key), t = when(g.at);
  const who = D.can_assign
    ? scoutBox(g)
    : `<span class="fx-pill as">Your game</span>${howPill(g)}`;
  const btn = D.can_assign ? `<button type="button" class="btn small${edit ? ' primary' : ''}" data-pe="${esc(g.key)}">${edit ? 'Done' : 'Edit players'}</button>` : '';
  let body;
  if (edit) {
    const list = ps.filter(p => why(p).length || ticked(g, p)).sort(byOrder);
    const rest = ps.filter(p => !list.includes(p)).sort((a, b) => (b.ov || 0) - (a.ov || 0));
    const all = showAll.has('p:' + g.key) ? [...list, ...rest] : list;
    body = (all.length ? HEAD(false, true) + all.map(p => playerRow(p, false, null, g)).join('') + '</tbody></table>' : '<p class="note">No one flagged in this game.</p>')
      + (rest.length && !showAll.has('p:' + g.key) ? `<p><button type="button" class="fx-link" data-all="p:${esc(g.key)}">Show the other ${rest.length} players</button></p>` : '');
  } else {
    const list = ps.filter(p => ticked(g, p)).sort(byOrder);
    body = list.length ? HEAD() + list.map(p => playerRow(p)).join('') + '</tbody></table>'
      : `<p class="note">No players ticked yet.${D.can_assign ? ' Click Edit players.' : ''}</p>`;
  }
  return `<div class="fx-plan-g"><div class="fx-plan-h"><div class="fx-time">${hhmm(t)}</div>`
    + `<div class="fx-plan-m"><div class="fx-match"><b>${esc(club(g.home))}</b> v <b>${esc(club(g.away))}</b> ${handPill(g)}</div><div class="fx-where">${where(g)}</div></div>`
    + `<div class="fx-plan-r">${who}${D.can_assign ? unBtn(g) + howSeg(g) : ''}${watchPill(g)}${btn}</div></div><div class="fx-plan-b">${body}</div></div>`;
}

// ---- wiring ----
const toggle = k => { open.has(k) ? open.delete(k) : open.add(k); draw(); };
$('fx-list').addEventListener('click', async e => {
  const a = e.target.closest('[data-all]'); if (a) { showAll.add(a.dataset.all); draw(); return; }
  const pe = e.target.closest('[data-pe]');
  if (pe) { const k = pe.dataset.pe; planEdit.has(k) ? planEdit.delete(k) : planEdit.add(k); draw(); return; }
  const l = e.target.closest('[data-link]');
  if (l) {
    l.disabled = true;
    const pl = D.players[l.dataset.pid];
    try { await write('/api/fixtures/link', {json: {submission_id: l.dataset.link, player_id: +l.dataset.pid}}); }
    catch { l.disabled = false; say('Not saved. Try again.', 'bad'); return; }
    say(`Linked: report to ${pl ? pl.n : 'player'}`); await reload(); return;
  }
  const rm = e.target.closest('[data-rm]');
  if (rm) { rmAsk.add(rm.dataset.rm); draw(); return; }
  const no = e.target.closest('[data-rmno]');
  if (no) { rmAsk.delete(no.dataset.rmno); draw(); return; }
  const yes = e.target.closest('[data-rmyes]');
  if (yes) {
    const id = yes.dataset.rmyes, g = D.games.find(x => x.key.slice(2) === id);
    yes.disabled = true;
    try { await write(`/api/fixtures/games/${id}/remove`, {json: {}}); }
    catch { yes.disabled = false; say('Not saved. Try again.', 'bad'); return; }
    rmAsk.delete(id); say(`Removed: ${g ? gameName(g) : 'the game'}`); await reload(); return;
  }
  const hw = e.target.closest('[data-how]');
  if (hw) {
    const g = D.games.find(x => x.key === hw.dataset.how), how = hw.dataset.v;
    if (!g || g.how === how) return;
    try { await write('/api/fixtures/how', {json: {key: g.key, how}}); } catch { say('Not saved. Try again.', 'bad'); return; }
    g.how = how; draw(); say(`Saved: ${gameName(g)}, ${how}`);
    return;
  }
  const un = e.target.closest('[data-un]');
  if (un) { await assign(un.dataset.un, ''); return; }
  if (D.can_assign && e.target.closest('td.fx-wc[data-tip]')) { say(NEED_SCOUT, 'info'); return; }
  if (e.target.closest('select,a,button,input')) return;
  const tr = e.target.closest('tr.fx-row'); if (tr) toggle(tr.dataset.k);
});
$('fx-list').addEventListener('keydown', e => {
  const tr = e.target.closest && e.target.closest('tr.fx-row');
  if (tr && e.target === tr && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggle(tr.dataset.k); }
});
$('fx-list').addEventListener('change', async e => {
  // a Watch tick: this game's scout watches (or no longer watches) this player
  const w = e.target.closest('[data-w]');
  if (w) {
    const [k, pid] = w.dataset.w.split('|'), g = D.games.find(x => x.key === k);
    const p = gamePlayers(g).find(x => String(x.id) === pid), nm = p ? p.n : 'Player';
    try {
      await write('/api/fixtures/watch', {json: {key: k, player_id: +pid, on: w.checked}});
      g.watch = w.checked ? [...new Set([...(g.watch || []), pid])] : (g.watch || []).filter(x => x !== pid);
    } catch { w.checked = !w.checked; say('Not saved. Try again.', 'bad'); return; }
    draw();
    say(w.checked ? `Saved: ${g.scout} to watch ${nm}` : `Saved: ${nm} removed from ${g.scout}'s list`);
    return;
  }
  const s = e.target.closest('[data-as]'); if (!s) return;
  if (s.value === NEW_SCOUT) { newScoutBox(s); return; }
  if (!s.value.trim()) return;                                    // Unassign is its own button
  await assign(s.dataset.as, s.value.trim(), s);
});
// assign (or, with no name, unassign) a scout. Two saves: the name, then -- for a new scout -- the
// game's Sign / Monitor Priority players ticked (D2). If only the second fails the scout is still
// assigned, and the message says so (owner 2026-12-04, N42).
async function assign(key, name, box = null) {
  const g = D.games.find(x => x.key === key);
  try { await write('/api/fixtures/assign', {json: {key, name}}); }
  catch { if (box) box.value = g.scout || ''; say('Not saved. Try again.', 'bad'); return; }
  g.how = name ? (g.how || 'Live') : null;
  g.scout = name || null;
  g.assigned = (D.users.find(u => u.name.toLowerCase() === name.toLowerCase()) || {}).id ?? null;
  let msg = name ? `Saved: ${name} assigned to ${gameName(g)}` : `Saved: ${gameName(g)} unassigned`, bad = false;
  if (!name) g.watch = [];                                          // unassigned: his list goes too
  else if (!nWatch(g)) {                                            // D2: scout priorities pre-ticked
    const pri = gamePlayers(g).filter(p => p.pri).map(p => String(p.id));
    if (pri.length) {
      try {
        await write('/api/fixtures/watch/set', {json: {key, player_ids: pri.map(Number)}});
        g.watch = pri; msg += ` · ${pri.length} Sign / MP player${pri.length === 1 ? '' : 's'} ticked`;
      } catch { msg += '. Players not ticked: tick them below.'; bad = true; }
    }
  }
  scoutFilterList();
  draw();
  say(msg, bad ? 'bad' : 'ok');
  const again = document.querySelector(`#fx-list [data-as="${CSS.escape(key)}"]`);
  if (again) { again.classList.add('saved'); setTimeout(() => again.classList.remove('saved'), 900); }
}
$('fx-msg').addEventListener('click', e => { if (e.target.closest('.fx-msg-x')) $('fx-msg').hidden = true; });
$('fx-tabs').addEventListener('click', e => { const b = e.target.closest('[data-t]'); if (b) { tab = b.dataset.t; draw(); } });
$('fx-ps').addEventListener('change', () => { planScout = $('fx-ps').value; draw(); });
$('fx-views').addEventListener('click', e => { const b = e.target.closest('[data-v]'); if (b) { view = b.dataset.v; draw(); } });
$('fx-win').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return;
  const w = isPast(b.dataset.w) ? (isPast(win) ? win : pastWin) : b.dataset.w;   // Past games: the last days chosen
  if (w === win) return;
  win = w; winButtons(); sel.day.clear(); load(); });
$('fx-days').addEventListener('click', e => { const b = e.target.closest('button'); if (!b || b.dataset.d === win) return;
  win = pastWin = b.dataset.d; winButtons(); sel.day.clear(); load(); });
$('fx-cov').addEventListener('click', () => { covOnly = !covOnly; draw(); });
$('fx-by').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; by = b.dataset.b;
  for (const x of $('fx-by').querySelectorAll('button')) x.setAttribute('aria-pressed', String(x === b)); draw(); });
$('fx-filters').addEventListener('input', e => { if (e.target.closest('#fx-more,#fx-q')) draw(); });
// one-choice groups (Overall, Age, At least): ticking one clears the others; click it again to clear
$('fx-more').addEventListener('change', e => {
  const grp = e.target.closest('[data-one]');
  if (grp && e.target.checked) for (const i of grp.querySelectorAll('input')) if (i !== e.target) i.checked = false;
});
// the two tick lists
function msLabels() {
  const lab = (k, all, many) => { const n = sel[k].size;
    $(`fx-${k}-btn`).textContent = !n ? all : n === 1 ? [...sel[k]][0] : `${n} ${many}`; };
  lab('lg', 'All UK & Irish', 'leagues'); lab('region', 'All regions', 'regions');
  const sn = sel.scout.size;
  $('fx-scout-btn').textContent = !sn ? 'All games' : sn === 1 ? scoutLabel([...sel.scout][0]) : `${sn} scouts`;
  const n = sel.day.size;
  $('fx-day-btn').textContent = !n ? 'All days' : n === 1 ? dShort(new Date([...sel.day][0] + 'T12:00:00Z')) : `${n} days`;
}
const pops = ['fx-day', 'fx-lg', 'fx-region', 'fx-scout'];
const closePops = except => { for (const id of pops) if (id !== except) { $(`${id}-pop`).hidden = true; $(`${id}-btn`).setAttribute('aria-expanded', 'false'); } };
for (const id of pops) $(`${id}-btn`).addEventListener('click', () => {
  const pop = $(`${id}-pop`), open = pop.hidden;
  closePops(id); pop.hidden = !open; $(`${id}-btn`).setAttribute('aria-expanded', String(open));
});
document.addEventListener('click', e => { if (!e.target.closest('.fx-popwrap')) closePops(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closePops(); });
$('fx-filters').addEventListener('change', e => {
  const list = e.target.closest('[data-ms]'); if (!list) return;
  const k = list.dataset.ms;
  sel[k] = new Set([...list.querySelectorAll('input:checked')].map(i => i.value));
  msLabels(); draw();
});
$('fx-filters').addEventListener('click', e => {
  const b = e.target.closest('[data-all]'); if (!b || !b.closest('.fx-pop')) return;
  const k = b.dataset.all.slice(3);
  sel[k].clear(); for (const i of $(`${b.dataset.all}-list`).querySelectorAll('input')) i.checked = false;
  msLabels(); draw();
});
$('fx-sort').addEventListener('change', draw);
$('fx-status').addEventListener('click', e => {
  if (e.target.id !== 'fx-clear') return;
  view = 'all';
  $('fx-q').value = '';
  sel.lg.clear(); sel.region.clear(); sel.day.clear(); sel.scout.clear(); fillSelects();
  for (const i of document.querySelectorAll('#fx-more input')) i.checked = false;
  draw();
});
// add a game by hand
const clubId = name => (D.clubs.find(c => c.name === name) || {}).id ?? null;
$('fx-add-open').addEventListener('click', () => { $('fx-add').hidden = false; $('fx-add-date').focus(); });
$('fx-add-cancel').addEventListener('click', () => { $('fx-add').hidden = true; });
$('fx-add').addEventListener('submit', async e => {
  e.preventDefault();
  const home = $('fx-add-home').value.trim(), away = $('fx-add-away').value.trim();
  try {
    const r = await write('/api/fixtures/games', {json: {date: $('fx-add-date').value, time: $('fx-add-time').value, competition: $('fx-add-comp').value,
      home: {name: home, id: clubId(home)}, away: {name: away, id: clubId(away)}}});
    $('fx-add').reset(); $('fx-add').hidden = true;
    await reload();
    const g = D.games.find(x => x.key === r.key), t = g ? when(g.at) : null;
    const seen = g && gamesFor(filt()).some(x => x.g.key === g.key);
    say(`Added: ${home} v ${away}${t ? `, ${dShort(t)} ${hhmm(t)}` : ''}` + (seen ? '' : ' · Not in this view: change the window or clear filters'));
  } catch (err) { $('fx-add-msg').textContent = (err.body && err.body.detail) || 'Could not add the game.'; }
});
// a bare /fixtures (the menu link) reopens the last settings; a full address wins
restoreState('fixtures');
applyState(readState());
load();
