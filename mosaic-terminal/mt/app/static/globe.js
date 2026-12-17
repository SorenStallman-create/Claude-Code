// Globe view: dependency-free canvas orthographic globe. Companies at HQ, size = market cap (log, capped), arcs = competitor / supplier / customer.
// Encoding never relies on colour alone: competitor = dashed + "⇄", supply = solid with direction chevrons + "→"; sizes are labelled.
import { COMPANIES, LAND, AS_OF, REGIONS, holdersOf } from './globe-data.js';
import { esc, num, deltaPct, $, clamp } from './util.js';
import { reduced } from './motion.js';
import { onTheme } from './theme.js';

const D2R = Math.PI / 180;
const GROUPS = [['all', 'All', null], ['semis', 'Semis', ['Semis', 'Foundry', 'Memory']], ['equip', 'Equipment', ['Equipment', 'EDA']], ['big', 'Tech', ['Big tech', 'Software', 'Hardware', 'Internet']],
  ['fin', 'Finance', ['Banks', 'Insurance', 'Financials']], ['health', 'Health', ['Health']], ['energy', 'Energy', ['Energy', 'Utilities']], ['cons', 'Consumer', ['Consumer', 'Retail', 'Autos']],
  ['comm', 'Media', ['Media', 'Telecom']], ['ind', 'Industrial', ['Industrials', 'Aerospace', 'Materials', 'Real estate']]];
// Colour-blind safe palette: blue = supply, orange = competitor / similar. Never red/green. Shape carries the meaning too (solid + chevrons vs dashed + glyph).
const BLUE = '70,140,230', ORANGE = '240,150,40';
const CAP_LINKS = Math.max(1, +new URLSearchParams(typeof location === 'undefined' ? '' : location.search).get('glcap') || 8), WAVE_MS = 200, STEP_MS = 30, FADE_MS = 280, CHUNK = 160; // links shown per relation, wave spacing, in-wave spacing, fade length, companies per load chunk
const easeOut = (u) => 1 - (1 - clamp(u, 0, 1)) ** 3;
const CURATED = 'curated, check before relying';
if (typeof document !== 'undefined' && !document.getElementById('gl-style')) {
  const el = document.createElement('style'); el.id = 'gl-style';
  el.textContent = '@keyframes gl-in{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}.gl-in{animation:gl-in 280ms cubic-bezier(.2,.7,.2,1) both}.gl-v{font-size:10px;color:var(--dim);margin-left:6px;border:1px solid var(--hair);padding:0 4px;white-space:nowrap}.gl-vflag{font-weight:400;text-transform:none;letter-spacing:0;color:var(--dim);margin-left:6px}.gl-more{margin:4px 0 2px 4px}.gl-bl{display:inline-block;width:10px;height:0;border-top:2px solid rgb(70,140,230);vertical-align:middle}.gl-or{display:inline-block;width:10px;height:0;border-top:2px dashed rgb(240,150,40);vertical-align:middle}@media (prefers-reduced-motion:reduce){.gl-in{animation:none}}';
  document.head.appendChild(el);
}
const MINI_GROUPS = 5; // the Overview board shows only the first few filters
const CAP_MIN = 1, CAP_MAX = 4000, ZMAX = 14; // $B: log scale clamps here so mega-caps cannot swamp the rest
const capR = (cap) => 2 + 11 * clamp((Math.log(cap) - Math.log(CAP_MIN)) / (Math.log(CAP_MAX) - Math.log(CAP_MIN)), 0, 1);
const capTxt = (c) => (c.capEst ? 'n/a' : '≈ ' + fmtCap(c.cap));
const fmtCap = (b) => (b >= 1000 ? '$' + num(b / 1000, 1) + 'T' : b >= 1 ? '$' + num(b, 0) + 'B' : '$' + num(b * 1000, 0) + 'M');

function landCells() {
  const bin = atob(LAND.b64), out = [];
  for (let i = 0; i < LAND.w * LAND.h; i++) if ((bin.charCodeAt(i >> 3) >> (7 - (i & 7))) & 1) out.push([90 - ((i / LAND.w | 0) + .5) * 2, -180 + ((i % LAND.w) + .5) * 2]);
  return out;
}
// Fan out HQs that share (nearly) the same spot, e.g. every New York company, on a small spiral so each stays clickable. Offsets are display-only
// (a few tenths of a degree per ring). Uses a grid so 1,600 companies stay cheap.
function spread(list) {
  const seen = new Set(), grid = new Map(), CELL = 0.6, gk = (la, lo) => Math.floor(la / CELL) + ',' + Math.floor(lo / CELL);
  for (const c of list) { c.dl = c.lat; c.dn = c.lon; if (c.lat != null) { const k = gk(c.lat, c.lon); (grid.get(k) || grid.set(k, []).get(k)).push(c); } }
  for (const c of list) {
    if (c.lat == null || seen.has(c.sym)) continue;
    const i0 = Math.floor(c.lat / CELL), j0 = Math.floor(c.lon / CELL), near = [];
    for (let i = i0 - 1; i <= i0 + 1; i++) for (let j = j0 - 1; j <= j0 + 1; j++) for (const o of grid.get(i + ',' + j) || []) if (!seen.has(o.sym) && Math.hypot(o.lat - c.lat, (o.lon - c.lon) * Math.cos(c.lat * D2R)) < CELL) near.push(o);
    if (near.length < 2) continue;
    const la = near.reduce((s, o) => s + o.lat, 0) / near.length, lo = near.reduce((s, o) => s + o.lon, 0) / near.length;
    near.sort((a, b) => b.cap - a.cap).forEach((o, k) => { const r = k ? 0.34 * Math.sqrt(k + .4) : 0, a = k * 2.4; o.dl = la + r * Math.sin(a); o.dn = lo + r * Math.cos(a) / Math.cos(la * D2R); seen.add(o.sym); });
  }
}

// mini: compact variant for the Overview board. Supply links only (competitor arcs appear for the selected company), details float over the globe,
// no history writes, keys only act while the canvas has focus, mark = Set of symbols to ring (watchlist / holdings).
export function mountGlobe(root, { onChart, fetchQuote, fetchCompany, fetchGroups, fetchBatch, fetchLinks, initial, mini = false, mark = null }) {
  // Progressive load: the copy is made once and fan-out offsets are computed once, then companies join ALL in chunks (hand-curated seed first, then by
  // market cap) from idle time / rAF, so the first paint draws the important names and the globe fills in without blocking.
  const FULL = COMPANIES.map((c) => ({ ...c })); spread(FULL);
  const ALL = [], BY = new Map(), nbr = new Map(), edges = [], sim = new Set(), ek = (a, b) => (a < b ? a + '|' + b : b + '|' + a);
  const LV = new Map(); // link record by key: 'c|a|b' (undirected, sorted) or 's|supplier|customer'
  const lk = (t, a, b) => (t === 'c' ? 'c|' + ek(a, b) : 's|' + a + '|' + b);
  const admit = (c) => { ALL.push(c); BY.set(c.sym, c); nbr.set(c.sym, { c: [], sup: [], cus: [] }); };
  let pending = [...FULL].sort((a, b) => (b.seed ? 1 : 0) - (a.seed ? 1 : 0) || b.cap - a.cap);
  for (const c of pending.splice(0, 80)) admit(c); // first paint: the 36 seed names plus the largest world caps
  const link = (L) => { // only links between companies already loaded; the rest attach when their chunk lands
    if (!BY.has(L.a) || !BY.has(L.b) || LV.has(lk(L.t, L.a, L.b))) return;
    LV.set(lk(L.t, L.a, L.b), L);
    if (L.t === 'c') { nbr.get(L.a).c.push(L.b); nbr.get(L.b).c.push(L.a); edges.push({ a: L.a, b: L.b, t: 'c' }); } else { nbr.get(L.a).cus.push(L.b); nbr.get(L.b).sup.push(L.a); edges.push({ a: L.a, b: L.b, t: 's' }); }
  };
  const LK = [], DATA = { filings: {}, named: {}, stats: null, built: '' }; // LK: sourced links only, filled when the precomputed file arrives
  const linkOf = (t, a, b) => LV.get(lk(t, a, b));
  let pumpId = 0, pumpIdle = false;
  const flush = () => { while (pending.length) { const c = pending.shift(); admit(c); } LK.forEach(link); ord = null; };
  const pumpOnce = () => { pumpId = 0; if (!alive || !pending.length) return; for (const c of pending.splice(0, CHUNK)) admit(c); LK.forEach(link); st.dirty = true; if (!st.sel) { const m = $('#gl-count', side); if (m) m.textContent = ALL.length + (pending.length ? ' of ' + (ALL.length + pending.length) + ' loaded' : ' companies'); } root.dataset.glLoaded = String(ALL.length); schedPump(); };
  const schedPump = () => { if (!pending.length || pumpId) return; if (window.requestIdleCallback) { pumpIdle = true; pumpId = requestIdleCallback(pumpOnce, { timeout: 120 }); } else { pumpIdle = false; pumpId = requestAnimationFrame(pumpOnce); } };
  const respread = () => { flush(); spread(ALL); };
  root.dataset.glLoaded = String(ALL.length); root.dataset.glTotal = String(FULL.length);
  const land = landCells();
  const st = { lon: -100, lat: 22, k: 1, sel: null, hov: null, grp: 'all', q: '', auto: !reduced(), vx: 0, vy: 0, dirty: true, drag: null, anim: null, web: null, more: new Set(), rev: null };
  const grpBar = `<div class="seg" id="gl-grp" role="group" aria-label="Filter">${GROUPS.slice(0, mini ? MINI_GROUPS : GROUPS.length).map(([id, l]) => `<button type="button" data-g="${id}" aria-pressed="${id === 'all'}">${l}</button>`).join('')}</div>`;
  const keyFull = `<div class="gl-key" aria-label="Legend"><span><svg width="34" height="8" aria-hidden="true"><line x1="0" y1="4" x2="34" y2="4" stroke="rgb(240,150,40)" stroke-width="1.8" stroke-dasharray="4 3"/></svg> ⇄ Competitor or similar stock (orange, dashed)</span><span><svg width="34" height="8" aria-hidden="true"><line x1="0" y1="4" x2="34" y2="4" stroke="rgb(70,140,230)" stroke-width="1.8"/><path d="M22 1l5 3-5 3" fill="none" stroke="rgb(70,140,230)" stroke-width="1.4"/></svg> → Supplies to (blue, solid)</span><span><svg width="30" height="16" aria-hidden="true"><circle cx="5" cy="11" r="3.5" fill="currentColor"/><circle cx="21" cy="8" r="8" fill="none" stroke="currentColor" stroke-width="1.5"/></svg> Size = market cap (approximate), log scale, ${fmtCap(CAP_MIN)} to ${fmtCap(CAP_MAX)}</span><span><svg width="22" height="16" aria-hidden="true"><circle cx="11" cy="8" r="7" fill="none" stroke="currentColor" stroke-width="1.5"/><text x="11" y="11" text-anchor="middle" font-size="8" fill="currentColor">12</text></svg> Ring with a number = companies grouped, click or zoom to split</span></div>`;
  const keyMini = `<div class="gl-key" aria-label="Legend"><span><svg width="28" height="8" aria-hidden="true"><line x1="0" y1="4" x2="28" y2="4" stroke="rgb(70,140,230)" stroke-width="1.8"/><path d="M17 1l5 3-5 3" fill="none" stroke="rgb(70,140,230)" stroke-width="1.4"/></svg> → Supplies to</span><span><svg width="26" height="14" aria-hidden="true"><circle cx="4" cy="9" r="3" fill="currentColor"/><circle cx="17" cy="7" r="6" fill="none" stroke="currentColor" stroke-width="1.4"/></svg> HQ, size = cap · ring = group</span>${mark ? '<span><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="3" fill="currentColor"/><rect x="1.5" y="1.5" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.3" transform="rotate(45 7 7)"/></svg> Watchlist or held</span>' : ''}</div>`;
  root.innerHTML = mini
    ? `<div class="gl gl-mini"><div class="gl-stage" id="gl-stage"><canvas id="gl-cv" tabindex="0" role="application" aria-label="Interactive globe of company headquarters and supply links. Arrow keys rotate, plus and minus zoom, Escape clears."></canvas>
    <div class="gl-tip" id="gl-tip" hidden></div>
    <div class="gl-bar">${grpBar}<button class="btn sm" id="gl-auto" type="button" aria-pressed="${st.auto}">Spin</button></div>${keyMini}
    <aside class="gl-side" id="gl-side" aria-live="polite" hidden></aside></div></div>`
    : `<div class="gl"><div class="gl-stage" id="gl-stage"><canvas id="gl-cv" tabindex="0" role="application" aria-label="Interactive globe of companies. Arrow keys rotate, plus and minus zoom, Enter opens the first match, Escape clears."></canvas>
    <div class="gl-tip" id="gl-tip" hidden></div>
    <div class="gl-bar">${grpBar}
      <button class="btn" id="gl-auto" type="button" aria-pressed="${st.auto}">Spin</button><button class="btn" id="gl-reset" type="button">Reset <kbd>0</kbd></button></div>
    ${keyFull}</div>
    <aside class="gl-side" id="gl-side" aria-live="polite"></aside></div>`;
  const cv = $('#gl-cv', root), ctx = cv.getContext('2d'), stage = $('#gl-stage', root), tip = $('#gl-tip', root), side = $('#gl-side', root);
  let W = 0, H = 0, dpr = 1, col = {};
  const readCol = () => { const s = getComputedStyle(root); const g = (n) => s.getPropertyValue(n).trim(); col = { text: g('--text'), rgb: g('--text-rgb') || '239,231,214', muted: g('--muted'), dim: g('--dim'), model: g('--model'), mrgb: g('--model-rgb') || '160,112,255', fill: g('--fill'), bg: g('--bg'), panel: g('--panel'), raised: g('--raised') }; st.dirty = true; };
  const resize = () => { const r = stage.getBoundingClientRect(); dpr = Math.min(window.devicePixelRatio || 1, 2); W = Math.max(mini ? 120 : 300, r.width); H = Math.max(mini ? 120 : 300, r.height); cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + 'px'; cv.style.height = H + 'px'; st.dirty = true; };

  // ---- projection
  const R = () => Math.min(W, H) * (mini ? 0.44 : 0.42) * st.k;
  const vec = (lat, lon) => {
    const p = lat * D2R, l = (lon - st.lon) * D2R, p0 = st.lat * D2R, cp = Math.cos(p);
    return [cp * Math.sin(l), Math.cos(p0) * Math.sin(p) - Math.sin(p0) * cp * Math.cos(l), Math.sin(p0) * Math.sin(p) + Math.cos(p0) * cp * Math.cos(l)];
  };
  const scr = (v, e = 1) => [W / 2 + v[0] * e * R(), H / 2 - v[1] * e * R()];
  const vis = (v, e = 1) => v[2] > 0 || v[0] * v[0] * e * e + v[1] * v[1] * e * e > 1;
  const inGroup = (c) => { const g = GROUPS.find((x) => x[0] === st.grp)[2]; return !g || g.includes(c.sector); };
  // Focus web: the company plus at most CAP_LINKS (largest caps first) per relation; "+N more" expands one relation. Reveal plan = waves over time:
  // wave 0 the company, wave 1 its direct suppliers and customers, wave 2 competitors / similar stocks, later waves = names the user expanded.
  const byCap = (l) => [...l].sort((a, b) => BY.get(b).cap - BY.get(a).cap);
  const rels = (sym) => { const n = nbr.get(sym); return { sup: byCap(n.sup), cus: byCap(n.cus), c: byCap(n.c) }; };
  const shownRels = (sym) => { const r = rels(sym), o = {}; for (const k of ['sup', 'cus', 'c']) o[k] = st.more.has(k) ? r[k] : r[k].slice(0, CAP_LINKS); return o; };
  const replan = (sym, restart) => { // (re)compute web + reveal times; names already revealed keep their time, so a late peer merge never flashes or restarts them
    if (!sym) { st.web = null; st.rev = null; return; }
    const o = shownRels(sym), now = performance.now(), prev = !restart && st.rev && st.rev.sym === sym ? st.rev : null, at = new Map(prev ? prev.at : []), t0 = prev ? prev.t0 : now;
    const base = prev ? Math.max(0, now - t0) : 0; let wave = prev ? prev.wave : 0, any = false;
    const put = (list, w) => { let j = 0; for (const x of list) if (!at.has(x)) { at.set(x, t0 + (reduced() ? 0 : w * WAVE_MS + Math.min(j++, 6) * STEP_MS + (prev ? base : 0))); any = true; } };
    if (!at.has(sym)) at.set(sym, t0);
    if (!prev) { put([...o.sup, ...o.cus].sort((a, b) => BY.get(b).cap - BY.get(a).cap), 1); put(o.c, 2); wave = 2; } else { wave++; put([...o.sup, ...o.cus], 0); put(o.c, 1); }
    st.web = new Set([sym, ...o.sup, ...o.cus, ...o.c]); st.rev = { sym, t0, at, wave };
  };
  const revA = (s) => { const r = st.rev; if (!r || reduced()) return 1; const t = r.at.get(s); return t == null ? 0 : easeOut((performance.now() - t) / FADE_MS); };
  const revDone = () => { const r = st.rev; if (!r || reduced()) return true; const now = performance.now(); for (const t of r.at.values()) if (now - t < FADE_MS) return false; return true; };
  const webOf = () => st.web;

  // ---- draw
  let nodes = [], ord = null, ordN = 0; // screen-space hit list; ord = companies sorted by cap (rebuilt when the set grows)
  function draw(t) {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    const r = R(), cx = W / 2, cy = H / 2, web = st.sel ? st.web : null, focus = (c) => !web || web.has(c.sym);
    // sphere: flat fill and a hairline rim (no gradients, per the app's colour rules)
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.fillStyle = col.panel; ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = `rgba(${col.rgb},.55)`; ctx.stroke();
    // graticule
    ctx.lineWidth = 1; ctx.strokeStyle = `rgba(${col.rgb},.09)`;
    for (let la = -60; la <= 60; la += 30) { ctx.beginPath(); let on = false; for (let lo = -180; lo <= 180; lo += 4) { const v = vec(la, lo); if (v[2] > 0) { const [x, y] = scr(v); on ? ctx.lineTo(x, y) : ctx.moveTo(x, y); on = true; } else on = false; } ctx.stroke(); }
    for (let lo = -180; lo < 180; lo += 30) { ctx.beginPath(); let on = false; for (let la = -90; la <= 90; la += 4) { const v = vec(la, lo); if (v[2] > 0) { const [x, y] = scr(v); on ? ctx.lineTo(x, y) : ctx.moveTo(x, y); on = true; } else on = false; } ctx.stroke(); }
    // land dots
    const ds = clamp(r / 190, 1.2, 8); ctx.fillStyle = `rgba(${col.rgb},.34)`;
    for (const [la, lo] of land) { const v = vec(la, lo); if (v[2] > 0.02) { const [x, y] = scr(v); ctx.fillRect(x - ds / 2, y - ds / 2, ds, ds); } }
    // arcs
    const flow = !reduced() && web;
    for (const e of edges) {
      const A = BY.get(e.a), B = BY.get(e.b); if (A.lat == null || B.lat == null) continue; const hot = web && (e.a === st.sel || e.b === st.sel), dimEdge = web && !hot;
      if (!inGroup(A) && !inGroup(B)) continue;
      if (mini && e.t === 'c' && !hot) continue;
      if (web && hot && !(web.has(e.a) && web.has(e.b))) continue; // a link beyond the "+N more" cap is not drawn until expanded
      const ra = web ? Math.min(revA(e.a), revA(e.b)) : 1; if (ra <= 0.01) continue;
      const va = vec(A.dl, A.dn), vb = vec(B.dl, B.dn), dot = clamp(va[0] * vb[0] + va[1] * vb[1] + va[2] * vb[2], -1, 1), om = Math.acos(dot);
      if (om < 1e-3) continue;
      const lift = 0.04 + 0.22 * (om / Math.PI), pts = [], N = 36;
      for (let i = 0; i <= N; i++) { const u = i / N, s0 = Math.sin((1 - u) * om) / Math.sin(om), s1 = Math.sin(u * om) / Math.sin(om), el = 1 + lift * Math.sin(Math.PI * u); const v = [s0 * va[0] + s1 * vb[0], s0 * va[1] + s1 * vb[1], s0 * va[2] + s1 * vb[2]]; pts.push({ v, el, p: scr(v, el), ok: vis(v, el) }); }
      const alpha = (dimEdge ? .05 : hot ? .95 : web ? .1 : .2) * (hot ? ra : 1), RGB = e.t === 's' ? BLUE : ORANGE;
      ctx.lineWidth = hot ? 1.8 : 1; ctx.strokeStyle = `rgba(${RGB},${alpha})`; ctx.setLineDash(e.t === 'c' ? [5, 4] : []);
      ctx.beginPath(); let on = false; for (const q of pts) { if (q.ok) { on ? ctx.lineTo(q.p[0], q.p[1]) : ctx.moveTo(q.p[0], q.p[1]); on = true; } else on = false; } ctx.stroke(); ctx.setLineDash([]);
      if (e.t === 's' && !dimEdge) { // direction chevrons travelling supplier -> customer; static mid chevron when motion is reduced
        const marks = hot && flow ? [((t / 2600) % 1), ((t / 2600 + .5) % 1)] : hot || !web ? [0.5] : [];
        for (const u of marks) { const i = clamp(Math.round(u * N), 1, N - 1), a = pts[i - 1], b = pts[i + 1]; if (!pts[i].ok || !a.ok || !b.ok) continue; const ang = Math.atan2(b.p[1] - a.p[1], b.p[0] - a.p[0]), [x, y] = pts[i].p; ctx.save(); ctx.translate(x, y); ctx.rotate(ang); ctx.strokeStyle = `rgba(${BLUE},${hot ? ra : .45})`; ctx.lineWidth = hot ? 2 : 1.2; ctx.beginPath(); ctx.moveTo(-3.5, -3.5); ctx.lineTo(1.5, 0); ctx.lineTo(-3.5, 3.5); ctx.stroke(); ctx.restore(); }
      }
    }
    // nodes: level of detail. Zoomed out, companies that land in the same screen cell collapse into a numbered ring (region hub count);
    // zooming splits them. The selection, hover, its web and marked (watchlist / held) companies are never grouped.
    nodes = [];
    if (!ord || ordN !== ALL.length) { ord = [...ALL].sort((a, b) => a.cap - b.cap); ordN = ALL.length; }
    const kk = Math.pow(Math.min(st.k, 8), .45), cs = 34 * clamp((4 - st.k) / 3, 0, 1), cell = cs < 14 ? 0 : cs, grid = new Map(), solo = [];
    ctx.globalAlpha = 1;
    for (const c of ord) {
      if (c.lat == null) continue; const v = vec(c.dl, c.dn); if (v[2] <= 0.03) continue;
      const [x, y] = scr(v); if (x < -30 || y < -30 || x > W + 30 || y > H + 30) continue;
      const g = inGroup(c), inWeb = !!web && web.has(c.sym), f = g && focus(c);
      if (!g && !inWeb) continue;
      if (!f) { ctx.fillStyle = `rgba(${col.rgb},.16)`; ctx.fillRect(x - 1, y - 1, 2, 2); continue; } // out of focus: faint dot, not clickable
      if (!cell || c.sym === st.sel || c.sym === st.hov || inWeb || (mark && mark.has(c.sym))) { solo.push({ c, x, y }); continue; }
      const k = Math.floor(x / cell) + ',' + Math.floor(y / cell); (grid.get(k) || grid.set(k, []).get(k)).push({ c, x, y });
    }
    for (const m of grid.values()) {
      if (m.length === 1) { solo.push(m[0]); continue; }
      const x = m.reduce((s, q) => s + q.x, 0) / m.length, y = m.reduce((s, q) => s + q.y, 0) / m.length, r = clamp(5 + 2 * Math.log2(m.length), 7, 15);
      m.sort((a, b) => b.c.cap - a.c.cap); nodes.push({ cl: m.map((q) => q.c), x, y, r, f: true });
      ctx.globalAlpha = web ? .35 : 1; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fillStyle = `rgba(${col.rgb},.2)`; ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = `rgba(${col.rgb},.8)`; ctx.stroke();
      ctx.fillStyle = `rgba(${col.rgb},.95)`; ctx.font = '600 10px "Geist Mono", ui-monospace, monospace'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(String(m.length), x, y + .5); ctx.textAlign = 'left'; ctx.globalAlpha = 1;
    }
    for (const { c, x, y } of solo) {
      const rad = capR(c.cap) * kk, isSel = c.sym === st.sel, isHov = c.sym === st.hov, ra = web && web.has(c.sym) ? revA(c.sym) : 1;
      if (ra <= 0.02) continue; // not revealed yet: neither drawn nor clickable
      if (ra > .3) nodes.push({ c, x, y, r: rad, f: true });
      ctx.globalAlpha = ra;
      ctx.beginPath(); ctx.arc(x, y, rad, 0, 7); ctx.fillStyle = isSel ? col.model : `rgba(${col.rgb},.88)`; ctx.fill();
      ctx.lineWidth = rad > 3 ? 2 : 1; ctx.strokeStyle = col.bg; ctx.stroke();
      if (mark && mark.has(c.sym)) { const m = rad + 4; ctx.save(); ctx.translate(x, y); ctx.rotate(Math.PI / 4); ctx.lineWidth = 1.4; ctx.strokeStyle = col.model; ctx.strokeRect(-m * .75, -m * .75, m * 1.5, m * 1.5); ctx.restore(); }
      if (isSel || isHov) { ctx.beginPath(); ctx.arc(x, y, rad + 4, 0, 7); ctx.lineWidth = 1.5; ctx.strokeStyle = isSel ? col.model : col.text; ctx.stroke(); }
      ctx.globalAlpha = 1;
    }
    // labels: selected, hovered, its web, then the largest caps in view; skip collisions and stop at a budget so 1,600 names stay readable
    ctx.font = `600 ${mini ? 10 : 11}px "Geist Mono", ui-monospace, monospace`; ctx.textBaseline = 'middle';
    const top5 = mini ? new Set([...ALL].sort((a, b) => b.cap - a.cap).slice(0, 5).map((c) => c.sym)) : null; // mini globe: only the five largest caps carry a label
    const budget = mini ? 8 : Math.round(12 + 14 * Math.min(st.k, 6)), boxes = [], prio = nodes.filter((n) => !n.cl).sort((a, b) => (b.c.sym === st.sel) - (a.c.sym === st.sel) || (b.c.sym === st.hov) - (a.c.sym === st.hov) || (web && web.has(b.c.sym)) - (web && web.has(a.c.sym)) || b.c.cap - a.c.cap);
    let tried = 0;
    for (const n of prio) {
      const must = n.c.sym === st.sel || n.c.sym === st.hov || (web && web.has(n.c.sym));
      if (!must && (boxes.length >= budget || ++tried > 300)) break;
      if (mini ? !must && !top5.has(n.c.sym) : !must && st.k < 1.25 && n.c.cap < 200) continue;
      const w = ctx.measureText(n.c.sym).width + 6, bx = { x: n.x + n.r + 5, y: n.y - 8, w, h: 16 };
      if (!must && boxes.some((q) => bx.x < q.x + q.w && bx.x + bx.w > q.x && bx.y < q.y + q.h && bx.y + bx.h > q.y)) continue;
      boxes.push(bx); ctx.globalAlpha = web && web.has(n.c.sym) ? revA(n.c.sym) : 1; ctx.fillStyle = `rgba(${col.rgb},.9)`; ctx.fillText(n.c.sym, bx.x + 2, n.y + .5); ctx.globalAlpha = 1;
    }
  }

  // ---- loop
  let raf = 0, last = 0, alive = true;
  function frame(t) {
    if (!alive) return; raf = requestAnimationFrame(frame);
    const dt = Math.min(50, t - last); last = t;
    if (st.anim) { const a = st.anim, u = Math.min(1, (t - a.t0) / a.ms), e = 1 - (1 - u) ** 3; st.lon = a.lon0 + a.dlon * e; st.lat = a.lat0 + a.dlat * e; st.k = a.k0 + (a.k1 - a.k0) * e; if (u >= 1) st.anim = null; st.dirty = true; }
    else if (!st.drag && (Math.abs(st.vx) > .01 || Math.abs(st.vy) > .01)) { st.lon += st.vx; st.lat = clamp(st.lat + st.vy, -80, 80); st.vx *= .93; st.vy *= .93; st.dirty = true; }
    else if (st.auto && !st.drag && !st.sel && !document.hidden) { st.lon += dt * 0.006; st.dirty = true; }
    const animating = !!(st.sel && !reduced()); // flowing chevrons redraw every frame while a company is focused; the reveal fades ride on the same loop
    if (st.dirty || animating) { st.dirty = false; draw(t); }
  }
  const flyTo = (lat, lon, k) => { let dl = ((lon - st.lon + 540) % 360) - 180; if (reduced()) { st.lon += dl; st.lat = lat; st.k = k; st.dirty = true; return; } st.anim = { t0: performance.now(), ms: 650, lon0: st.lon, lat0: st.lat, k0: st.k, dlon: dl, dlat: lat - st.lat, k1: k }; st.vx = st.vy = 0; };

  // ---- side panel
  // t = link type ('c' | 's'), from = the other end for the link record; wave/j drive the staggered fade of the list rows (CSS animation, so a re-paint cancels it)
  const tierOf = (r) => (!r || r.tier === 'peer' ? '' : ((r.by || []).includes(st.sel) ? 'filing' : 'derived') + (r.conf === 'list' ? ' (list)' : ''));
  const whyOf = (r) => (!r ? '' : r.tier === 'peer' ? 'Peer, weaker: ' + r.src + '. No supply claim.' : r.conf === 'list' ? 'Named in a list in the filing (lower confidence, read the quote). ' + whyOf2(r) : whyOf2(r));
  const whyOf2 = (r) => (!r ? '' : r.tier === 'peer' ? 'Peer, weaker: ' + r.src + '. No supply claim.' : ((r.by || []).includes(st.sel) ? 'Disclosed in own filing: ' : 'Reported by ' + (r.by || []).join(', ') + ' (' ) + r.src + (((r.by || []).includes(st.sel)) ? '' : ')') + '. "' + (r.q || '') + '"');
  const row = (sym, glyph, word, rec, delay) => { const c = BY.get(sym), sm = word === 'competes' && st.sel && sim.has(ek(sym, st.sel)), tag = sm ? 'similar' : tierOf(rec), why = sm ? 'Same industry group, not a verified rival' : whyOf(rec);
    return `<li><button type="button" class="gl-row${delay != null ? ' gl-in' : ''}" data-s="${sym}"${delay != null && !reduced() ? ` style="animation-delay:${delay}ms"` : ''}><span class="gl-g" aria-hidden="true">${glyph}</span><b>${esc(sym)}</b><span class="gl-n">${esc(c.name)}</span><span class="gl-w">${sm ? 'similar' : word === 'competes' && rec && rec.tier === 'peer' ? 'peer' : word}${tag && !sm ? `<span class="gl-v" title="${esc(why)}">${tag}</span>` : ''}</span><span class="gl-c">${c.capEst ? 'n/a' : fmtCap(c.cap)}</span></button></li>`; };
  function paintSide() {
    const c = st.sel && BY.get(st.sel);
    if (!c) {
      const top = [...ALL].filter(inGroup).sort((a, b) => b.cap - a.cap).slice(0, 12);
      side.innerHTML = `<div class="ph"><span class="lbl">Companies</span><span class="meta dim" id="gl-count">${ALL.filter(inGroup).length}${pending.length ? ' of ' + (ALL.length + pending.length) + ' loaded' : ' companies'}</span></div><p class="gl-lead">Pick a company to light up its web: who it competes with, who supplies it and who it sells to. The idea is to read a stock the way large investors do, as a position in a supply chain.</p>
        <div class="gl-sub">Regions <span class="dim">click to fly there</span></div><ul class="gl-list">${REGIONS.map(([id, nm]) => [id, nm, regionOf(id)]).filter((r) => r[2].length).map(([id, nm, l]) => `<li><button type="button" class="gl-row" data-r="${id}"><span class="gl-g" aria-hidden="true"></span><b>${id}</b><span class="gl-n">${esc(nm)}</span><span class="gl-w"></span><span class="gl-c">${l.length}</span></button></li>`).join('')}</ul><div class="gl-sub">Largest</div><ul class="gl-list">${top.map((x) => row(x.sym, '', '')).join('')}</ul><div class="gl-foot dim">Drag to rotate, wheel to zoom, click a company. <kbd>/</kbd> search a company, industry (bank) or place (australia), arrows rotate, <kbd>+</kbd> <kbd>-</kbd> zoom, <kbd>Esc</kbd> clear.<br>Seed data (${AS_OF}): HQ cities and market caps are rounded approximations, not live. Links shown are only those found in SEC filings or same-industry peers, each with its source on hover. Companies sharing a city are fanned out slightly so each stays clickable; numbered rings group nearby ones until you zoom in.</div>`;
      return;
    }
    const hs = holdersOf(c), rank = [...ALL].filter((x) => !x.capEst).sort((a, b) => b.cap - a.cap).findIndex((x) => x.sym === c.sym) + 1;
    const all = rels(c.sym), shown = shownRels(c.sym), W0 = { sup: 1, cus: 1, c: 2 }, hasLinks = all.sup.length + all.cus.length + all.c.length > 0;
    const grp = (k, title, glyph, word, t) => { const full = all[k]; if (!full.length) return ''; const list = shown[k], hid = full.length - list.length;
      const rec = (o) => (k === 'sup' ? linkOf('s', o, c.sym) : k === 'cus' ? linkOf('s', c.sym, o) : linkOf('c', o, c.sym)), cur = k !== 'c' && list.some((o) => rec(o)), sm = list.some((o) => sim.has(ek(o, c.sym)));
      const flag = cur ? '<span class="gl-vflag">from SEC filings (hover a row for the quote)</span>' : k === 'c' && list.some((o) => rec(o) && rec(o).tier === 'peer') ? '<span class="gl-vflag">peers: same industry class, weaker, no supply claim</span>' : sm ? '<span class="gl-vflag">similar stocks, not verified rivals</span>' : '';
      return `<div class="gl-sub">${title} <span class="dim">${full.length}</span>${flag}</div><ul class="gl-list">${list.map((o, j) => row(o, glyph, word, rec(o), (W0[k] * WAVE_MS) + Math.min(j, 6) * STEP_MS)).join('')}${hid > 0 ? `<li><button type="button" class="btn sm gl-more" data-more="${k}" aria-expanded="false">+${hid} more</button></li>` : st.more.has(k) && full.length > CAP_LINKS ? `<li><button type="button" class="btn sm ghost gl-more" data-more="${k}" aria-expanded="true">Show fewer</button></li>` : ''}</ul>`; };
    const fl = DATA.filings[c.sym], nm = DATA.named[c.sym] || [], noSup = !(all.sup.length + all.cus.length);
    const why0 = !DATA.stats ? 'Links are still loading.' : !fl ? 'No SEC annual report is mapped to this ticker (typically a non-US listing), so no filing-based links exist.' : fl.s !== 'ok' ? 'No annual report (10-K, 20-F, 40-F) was readable for this ticker.' : 'Read ' + esc(fl.f) + ' filed ' + esc(fl.d) + ': it names no other globe company as a customer or supplier.';
    const none = (noSup ? `<div class="gl-foot dim"><b>No supply links on file for ${esc(c.sym)}.</b> ${why0} Nothing is guessed.${nm.length ? ' Names the filing lists are below.' : ''}</div>` : '') + (nm.length ? `<div class="gl-sub">Named in filing <span class="dim">${nm.length}</span><span class="gl-vflag">${esc(fl ? fl.f + ' filed ' + fl.d : '')}, not on the globe</span></div><ul class="gl-chips">${nm.map((x) => `<li title="${esc(x.rel === 'cus' ? 'customer / tenant' : 'supplier')}: ${esc(x.q)}">${esc(x.name)} <span class="dim">${x.rel === 'cus' ? 'customer' : 'supplier'}</span></li>`).join('')}</ul>` : '') + (all.c.length ? '' : `<div class="gl-foot dim">No industry peers on file either.</div>`);
    side.innerHTML = `<div class="ph"><span class="lbl">${esc(c.sector)}</span><button class="btn sm ghost" id="gl-clear" type="button">Clear <kbd>Esc</kbd></button></div>
      <h2 class="gl-h">${esc(c.name)} <span class="gl-t">${esc(c.sym)}</span></h2><p class="gl-lead">${esc(c.role)}</p>
      <dl class="gl-kv"><dt>HQ</dt><dd>${esc(c.city)}${c.hqSrc ? ` <span class="dim">${esc(c.hqSrc)}</span>` : ''}</dd><dt>Market cap</dt><dd>${capTxt(c)} <span class="dim">${c.capSrc ? esc(c.capSrc) + ' ' : ''}${c.capEst ? '' : '#' + rank + ' of ' + ALL.filter((x) => !x.capEst).length}</span></dd><dt>Price</dt><dd id="gl-px" class="dim">${c.us ? 'loading' : 'not tracked (non-US listing)'}</dd></dl>
      <div class="gl-act"><button class="btn sm" id="gl-chart" type="button" ${c.us ? '' : 'disabled'}>Open chart</button><button class="btn sm" id="gl-fc" type="button" ${c.us ? '' : 'disabled'}>Forecast</button></div>
      ${grp('sup', 'Suppliers', '←', 'supplies')}${grp('cus', 'Customers', '→', 'buys from')}${grp('c', 'Competitors', '⇄', 'competes')}${none}
      <div class="gl-sub">Institutions (13F) ${hs ? '' : ''}</div>${hs ? `<div class="gl-foot dim">Top holders are not loaded for ${esc(c.sym)}: a real 13F pull is not wired in this build, so none are guessed.</div>` : `<div class="gl-foot dim">Not applicable: shares trade outside the US, so 13F filings cover little or none of it.</div>`}
      <div class="gl-foot dim">HQ and market caps are approximate seed values (${AS_OF}). Supply links come only from SEC annual reports${DATA.built ? ' (built ' + esc(DATA.built) + ')' : ''}: a sentence naming the other company, quoted on hover. Peers are same-industry, weaker. Nothing is guessed.${fl && fl.u ? ` <a href="${esc(fl.u)}" target="_blank" rel="noopener">Open filing</a>` : ''}</div>`;
    $('#gl-clear', side).onclick = () => select(null);
    $('#gl-chart', side).onclick = () => onChart(c.sym, 'chart'); $('#gl-fc', side).onclick = () => onChart(c.sym, 'forecast');
    if (c.us && fetchQuote) fetchQuote(c.sym).then((q) => { const el = $('#gl-px', side); if (!el || st.sel !== c.sym) return; if (!q || q.price == null) { el.textContent = 'unavailable'; return; } el.className = ''; el.innerHTML = `${num(q.price, 2, { prefix: '$' })} ${deltaPct(q.change_pct, 2)}`; }).catch(() => { const el = $('#gl-px', side); if (el) el.textContent = 'unavailable'; });
  }
  const addCo = (p) => {
    if (pending.length) flush(); // a looked-up company may still be waiting in the load queue: admit the queue first so it is never duplicated
    let c = BY.get(p.sym);
    if (c) { if (c.dyn && p.name) Object.assign(c, { name: p.name, sector: p.sector || c.sector, city: p.city || c.city, lat: p.lat ?? c.lat, lon: p.lon ?? c.lon, capEst: !p.cap, cap: p.cap || c.cap, capSrc: p.cap_src, hqSrc: p.hq_src, note: p.note, diag: p.diag }); return c; }
    c = { sym: p.sym, name: p.name || p.sym, sector: p.sector || 'Other', city: p.city || '', lat: p.lat, lon: p.lon, cap: p.cap || 60, capEst: !p.cap, capSrc: p.cap_src, hqSrc: p.hq_src, note: p.note, diag: p.diag, role: (p.sector ? p.sector + '. ' : '') + 'Found by search; HQ from Wikidata/SEC, size from SEC shares times last price.', us: p.us !== false, dyn: true };
    admit(c); return c;
  };
  const addSim = (a, b) => { if (a === b || sim.has(ek(a, b)) || nbr.get(a).c.includes(b)) return; sim.add(ek(a, b)); nbr.get(a).c.push(b); nbr.get(b).c.push(a); edges.push({ a, b, t: 'c' }); LV.set(lk('c', a, b), { a, b, t: 'c', verified: false, basis: 'industry-group' }); };
  let loadSeq = 0;
  async function ensure(sym) {
    sym = String(sym || '').toUpperCase().trim(); if (!sym) return;
    if (pending.length && pending.some((c) => c.sym === sym)) flush();
    const have = BY.get(sym);
    if (have && (!have.dyn || have.full)) { select(sym); return; }   // seed companies and fully looked-up ones: nothing to fetch
    const my = ++loadSeq;
    if (have) { select(sym); } else { st.sel = null; replan(null); st.dirty = true; side.innerHTML = `<div class="ph"><span class="lbl">Searching</span></div><p class="gl-lead">Looking up ${esc(sym)}: name, HQ, market cap and industry peers. First lookup can take a few seconds.</p>`; }
    try {
      const d = await fetchCompany(sym); if (my !== loadSeq) return;
      const c = addCo(d.company); c.full = true;   // every company we focus gets its own full peer list, merged with the links it already has
      (d.peers || []).forEach((p) => { const o = addCo(p); if (p.sym !== sym) addSim(sym, o.sym); });
      respread(); st.dirty = true;
      if (c.lat == null) { st.sel = c.sym; paintSide(); side.insertAdjacentHTML('beforeend', '<div class="gl-foot dim">HQ location not found, so it cannot be drawn on the globe.</div>'); return; }
      if (st.sel === c.sym) { replan(c.sym, false); paintSide(); } else select(c.sym);
      if (!have) st.dirty = true;
      if ((d.warnings || []).length) side.insertAdjacentHTML('beforeend', `<div class="gl-foot dim">${d.warnings.map(esc).join('<br>')}</div>`);
      if (c.note) side.insertAdjacentHTML('beforeend', `<div class="gl-foot dim">${esc(c.note)}</div>`);
      if ((c.diag || []).some((x) => /SEC/.test(x))) side.insertAdjacentHTML('beforeend', '<div class="gl-foot dim">SEC lookup failed on this computer. In Terminal run <code>mosaic config contact YOUR_EMAIL</code> (sent only to sec.gov) to unlock exact HQ and market cap for most US companies.</div>');
    } catch (e) { if (my === loadSeq) { if (have) { side.insertAdjacentHTML('beforeend', `<div class="gl-foot dim">Could not load peers for ${esc(sym)}: ${esc(e.message || e)}</div>`); } else { side.innerHTML = `<div class="ph"><span class="lbl">Not found</span></div><p class="gl-lead">Could not add ${esc(sym)}: ${esc(e.message || e)}</p><button class="btn sm" id="gl-clear" type="button">Back</button>`; $('#gl-clear', side).onclick = () => select(null, false); } } }
  }
  let HUBS = [];
  if (fetchGroups) fetchGroups().then((d) => { HUBS = d.hubs || []; }).catch(() => {});
  async function spawn(kind, key, label) {
    if (!fetchBatch) return;
    const my = ++loadSeq; st.sel = null; replan(null); st.dirty = true;
    side.innerHTML = `<div class="ph"><span class="lbl">Adding</span></div><p class="gl-lead">Looking up companies for ${esc(label)}. Each one needs its own lookup, so this can take 10 to 20 seconds the first time.</p>`;
    try {
      const d = await fetchBatch(kind, key); if (my !== loadSeq) return;
      let fresh = 0; const shown = [];
      (d.companies || []).forEach((p) => { const had = BY.has(p.sym); const c = addCo(p); if (!had) fresh++; shown.push(c); });
      respread(); st.dirty = true;
      const nogeo = shown.filter((c) => c.lat == null).map((c) => c.sym);
      side.innerHTML = `<div class="ph"><span class="lbl">Added</span><button class="btn sm ghost" id="gl-clear" type="button">Done</button></div><h2 class="gl-h">${esc(label)}</h2>
        <p class="gl-lead">${fresh} new, ${shown.length - fresh} already on the globe. Click a company to see its competitors.${nogeo.length ? ' No HQ location found for ' + esc(nogeo.join(', ')) + ', so they are listed but not drawn.' : ''}</p>
        <ul class="gl-list">${shown.map((c) => row(c.sym, '', '')).join('')}</ul>${(d.warnings || []).length ? `<div class="gl-foot dim">${d.warnings.map(esc).join('<br>')}</div>` : ''}`;
      $('#gl-clear', side).onclick = () => select(null, false);
      if (kind === 'hub' && d.hub) flyTo(d.hub.lat, d.hub.lon, 2.2);
    } catch (e) { if (my === loadSeq) { side.innerHTML = `<div class="ph"><span class="lbl">Not added</span></div><p class="gl-lead">${esc(e.message || e)}</p><button class="btn sm" id="gl-clear" type="button">Back</button>`; $('#gl-clear', side).onclick = () => select(null, false); } }
  }
  // shift-click the globe: add the companies of the nearest hub (within 1500 km)
  const unproject = (px, py) => {
    const x = (px - W / 2) / R(), y = -(py - H / 2) / R(), r2 = x * x + y * y; if (r2 > 1) return null;
    const z = Math.sqrt(1 - r2), p0 = st.lat * D2R, lat = Math.asin(clamp(y * Math.cos(p0) + z * Math.sin(p0), -1, 1)) / D2R, lon = st.lon + Math.atan2(x, z * Math.cos(p0) - y * Math.sin(p0)) / D2R;
    return [lat, ((lon + 540) % 360) - 180];
  };
  const km = (a, b) => { const p1 = a[0] * D2R, p2 = b[0] * D2R, d = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((b[1] - a[1]) * D2R / 2) ** 2; return 6371 * 2 * Math.asin(Math.sqrt(d)); };
  function spawnAt(px, py) {
    const pt = unproject(px, py); if (!pt) return;
    const near = HUBS.map((h) => ({ h, d: km(pt, [h.lat, h.lon]) })).sort((a, b) => a.d - b.d)[0];
    if (near && near.d <= 1500) spawn('hub', near.h.id, near.h.name);
    else { side.insertAdjacentHTML('afterbegin', '<p class="gl-lead">No coverage hub within 1,500 km of that spot. Search a place name (for example Australia or London) in the box at the top.</p>'); }
  }
  const cycle = (dir) => {
    const web = st.sel ? [...nbr.get(st.sel).c, ...nbr.get(st.sel).sup, ...nbr.get(st.sel).cus] : [];
    const list = (web.length ? [...new Set([st.sel, ...web])] : ALL.filter(inGroup).sort((a, b) => b.cap - a.cap).map((c) => c.sym)).filter((s) => BY.get(s).lat != null);
    if (!list.length) return; const i = list.indexOf(st.sel); ensure(list[((i < 0 ? (dir > 0 ? -1 : 0) : i) + dir + list.length) % list.length]);
  };
  const onFocusEvt = (e) => ensure(e.detail && e.detail.sym);
  const onSpawnEvt = (e) => { const d = e.detail || {}; if (d.kind && d.key) spawn(d.kind, d.key, d.label || d.key); };
  window.addEventListener('mosaic:globe', onFocusEvt);
  window.addEventListener('mosaic:spawn', onSpawnEvt);
  function select(sym, fly = true) {
    st.sel = sym; st.hov = null; st.more = new Set(); replan(sym, true); paintSide(); st.dirty = true; side.scrollTop = 0; // a new focus replaces the plan: the old reveal is dropped, not finished
    if (mini) side.hidden = !sym; else history.replaceState(null, '', '#globe' + (sym ? '/' + sym : ''));
    if (sym && fly && BY.get(sym).lat != null) { const c = BY.get(sym); flyTo(c.dl, c.dn, Math.max(st.k, 1.3)); } else if (!sym && fly) flyTo(st.lat, st.lon, 1);
  }

  // ---- input
  const pick = (x, y) => { let best = null, bd = 1e9; for (const n of nodes) { const d = Math.hypot(n.x - x, n.y - y); if (d <= n.r + 5 && d < bd && (n.f || !st.sel)) { best = n; bd = d; } } return best; };
  const pos = (e) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  cv.addEventListener('pointerdown', (e) => { cv.setPointerCapture(e.pointerId); const [x, y] = pos(e); st.drag = { x, y, lon: st.lon, lat: st.lat, moved: 0, lx: x, ly: y }; st.anim = null; st.vx = st.vy = 0; });
  cv.addEventListener('pointermove', (e) => {
    const [x, y] = pos(e), d = st.drag;
    if (d) { const s = 0.28 / st.k; d.moved += Math.abs(x - d.lx) + Math.abs(y - d.ly); st.vx = -(x - d.lx) * s; st.vy = (y - d.ly) * s; st.lon = d.lon - (x - d.x) * s; st.lat = clamp(d.lat + (y - d.y) * s, -80, 80); d.lx = x; d.ly = y; st.dirty = true; tip.hidden = true; return; }
    const h = pick(x, y), s = h && h.c ? h.c.sym : null; cv.style.cursor = h ? 'pointer' : 'grab';
    if (s !== st.hov) { st.hov = s; st.dirty = true; }
    if (h && h.cl) { tip.hidden = false; tip.innerHTML = `<b>${h.cl.length} companies</b> · click to zoom<br><span class="dim">${h.cl.slice(0, 4).map((c) => esc(c.sym)).join(', ')}${h.cl.length > 4 ? ', ...' : ''}</span>`; tip.style.left = Math.min(x + 14, W - 190) + 'px'; tip.style.top = (y + 14) + 'px'; } else if (h) { tip.hidden = false; tip.innerHTML = `<b>${esc(h.c.sym)}</b> ${esc(h.c.name)}<br><span class="dim">${esc(h.c.city)} · ${capTxt(h.c)}</span>`; tip.style.left = Math.min(x + 14, W - 190) + 'px'; tip.style.top = (y + 14) + 'px'; } else tip.hidden = true;
  });
  cv.addEventListener('pointerup', (e) => { const d = st.drag; st.drag = null; if (d && d.moved < 5) { const [x, y] = pos(e), h = pick(x, y); if (e.shiftKey && !h) { spawnAt(x, y); return; } if (h && h.cl) zoomInto(h.cl); else if (h) ensure(h.c.sym); else if (st.sel) select(null, false); st.vx = st.vy = 0; } });
  cv.addEventListener('pointerleave', () => { if (st.hov) { st.hov = null; st.dirty = true; } tip.hidden = true; });
  cv.addEventListener('wheel', (e) => { e.preventDefault(); st.k = clamp(st.k * Math.exp(-e.deltaY * .0015), .7, ZMAX); st.dirty = true; }, { passive: false });
  // click a numbered ring: fly to the middle of its companies and zoom in so the ring splits
  function zoomInto(list, k) {
    let X = 0, Y = 0, Z = 0; for (const c of list) { const p = c.dl * D2R, l = c.dn * D2R; X += Math.cos(p) * Math.cos(l); Y += Math.cos(p) * Math.sin(l); Z += Math.sin(p); }
    flyTo(Math.atan2(Z, Math.hypot(X, Y)) / D2R, Math.atan2(Y, X) / D2R, k || clamp(st.k * 2.4, 1.6, ZMAX));
  }
  const regionOf = (id) => ALL.filter((c) => c.reg === id && c.lat != null && inGroup(c));
  const key = (e) => {
    if (mini && e.target !== cv) return;
    if (e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    const k = e.key, s = 6 / st.k;
    if (k === 'ArrowLeft') st.lon -= s; else if (k === 'ArrowRight') st.lon += s; else if (k === 'ArrowUp') st.lat = clamp(st.lat + s, -80, 80); else if (k === 'ArrowDown') st.lat = clamp(st.lat - s, -80, 80);
    else if (k === '+' || k === '=') st.k = clamp(st.k * 1.2, .7, ZMAX); else if (k === '-' || k === '_') st.k = clamp(st.k / 1.2, .7, ZMAX);
    else if (k === ' ') { $('#gl-auto', root).click(); }
    else if (k === 'f' || k === 'F') { const gs = GROUPS.map((x) => x[0]), nx = gs[(gs.indexOf(st.grp) + 1) % gs.length]; $('#gl-grp button[data-g="' + nx + '"]', root).click(); }
    else if (k === 'n' || k === 'N') { cycle(1); } else if (k === 'p' || k === 'P') { cycle(-1); }
    else if (k === '0') { select(null, false); flyTo(22, -100, 1); return; } else if (k === 'Escape' && st.sel) { select(null, false); return; }
    else return;
    e.preventDefault(); st.anim = null; st.dirty = true;
  };
  (mini ? cv : document).addEventListener('keydown', key);
  side.addEventListener('click', (e) => { const m = e.target.closest('.gl-more'); if (m) { const k = m.dataset.more; st.more.has(k) ? st.more.delete(k) : st.more.add(k); replan(st.sel, false); paintSide(); st.dirty = true; return; } const b = e.target.closest('.gl-row'); if (!b) return; if (b.dataset.r) { const l = regionOf(b.dataset.r); if (l.length) zoomInto(l, b.dataset.r === 'US' || b.dataset.r === 'CN' ? 1.5 : 2.2); } else ensure(b.dataset.s); });
  $('#gl-grp', root).addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; st.grp = b.dataset.g; $('#gl-grp', root).querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); if (!st.sel) paintSide(); st.dirty = true; });
  $('#gl-auto', root).onclick = (e) => { st.auto = !st.auto; e.currentTarget.setAttribute('aria-pressed', String(st.auto)); };
  const rs = $('#gl-reset', root); if (rs) rs.onclick = () => { select(null, false); flyTo(22, -100, 1); };

  const ro = new ResizeObserver(resize); ro.observe(stage);
  const offTheme = onTheme(readCol);
  readCol(); resize(); paintSide();
  const applyLinks = (d) => {
    if (!alive || !d || !d.stats) return;
    DATA.filings = d.filings || {}; DATA.named = d.named || {}; DATA.stats = d.stats; DATA.built = d.built || '';
    for (const l of d.supply || []) LK.push({ a: l.a, b: l.b, t: 's', tier: 'disclosed', by: l.disclosed_by, src: l.src, url: l.url, q: l.q, conf: l.conf });
    for (const l of d.peers || []) LK.push({ a: l.a, b: l.b, t: 'c', tier: 'peer', src: l.src });
    LK.forEach(link); ord = null; st.dirty = true;
    if (st.sel) { replan(st.sel, false); paintSide(); }
  };
  if (fetchLinks) fetchLinks().then(applyLinks).catch(() => {});
  if (initial && initial.spawn) spawn(initial.spawn.kind, initial.spawn.key, initial.spawn.label); else if (initial) ensure(initial);
  raf = requestAnimationFrame(frame); schedPump();
  return () => { alive = false; cancelAnimationFrame(raf); if (pumpId) { pumpIdle && window.cancelIdleCallback ? cancelIdleCallback(pumpId) : cancelAnimationFrame(pumpId); } ro.disconnect(); offTheme && offTheme(); (mini ? cv : document).removeEventListener('keydown', key); window.removeEventListener('mosaic:globe', onFocusEvt); window.removeEventListener('mosaic:spawn', onSpawnEvt); };
}
