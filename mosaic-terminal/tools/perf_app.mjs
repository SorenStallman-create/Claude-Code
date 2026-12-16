// Per-view load timing for the Mosaic app UI (Playwright, ?mock=1). Usage:
//   node tools/perf_app.mjs [--json out.json] [--runs 3] [--real]
// Serves mt/app/static with python -m http.server and measures, for every view, three scenarios:
//   cold   first ever load (empty storage)            warm   reload with the first run's storage kept
//   nav    click from Overview inside a running session (the "move around" case)
// first = ms until the view shows data (a data-ready panel, a canvas, a chart price, or a static panel with no skeleton)
// fresh = ms until no skeleton, no request in flight and no 'updating' note remain (data is current)
// --real additionally starts the real python server and times a few /api endpoints (cold, warm, 304 revalidation); needs network for live data.
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2), arg = (k, d) => { const i = args.indexOf(k); return i < 0 ? d : args[i + 1]; };
const RUNS = +arg('--runs', 3), OUT = arg('--json', ''), REAL = args.includes('--real'), DELAY = +arg('--delay', 0); // --delay N: every mock API call takes N ms longer (?delay=N, stands in for a slow backend)
const ALL = ['overview', 'chart', 'forecast', 'scout', 'globe', 'picks', 'scorecard', 'check', 'about', 'sees', 'flow', 'web'];
const VIEWS = arg('--views', '') ? arg('--views', '').split(',') : ALL;

const INIT = `(() => {
  window.__p = { t0: 0, first: null, fresh: null, inflight: 0 };
  const P = window.__p, f = window.fetch;
  window.fetch = function () { P.inflight++; return f.apply(this, arguments).finally(() => { P.inflight--; setTimeout(check, 0); }); };
  function check() {
    const v = document.querySelector('#view'); if (!v || (P.mark && v.firstElementChild === P.mark)) return;
    const now = performance.now() - P.t0, skel = v.querySelector('.skel'), panels = v.querySelector('.panel, .gl-wrap');
    const ready = v.querySelector('[data-body][data-ready]') || v.querySelector('canvas') || (v.querySelector('#ch-px') && v.querySelector('#ch-px').textContent.trim() !== '—' && v.querySelector('#ch-px').textContent.trim() !== '');
    if (P.first == null && (ready || (panels && !skel))) { P.first = now; P.why = (ready ? 'ready:' + (v.querySelector('[data-body][data-ready]') || {id:'x'}).id + ' ' : 'static ') + v.querySelectorAll('.skel').length; }
    const upd = [...v.querySelectorAll('[data-src]')].some((e) => /updating|cached.*refreshing/.test(e.textContent));
    if (P.first != null && P.fresh == null && !skel && P.inflight === 0 && !upd) { if (P.ft) return; P.ft = setTimeout(() => { P.ft = 0; const s2 = document.querySelector('#view .skel'); if (!s2 && P.inflight === 0 && P.fresh == null) P.fresh = performance.now() - P.t0 - 80; }, 80); } else if (P.ft && (skel || P.inflight)) { clearTimeout(P.ft); P.ft = 0; }
  }
  new MutationObserver(check).observe(document, { subtree: true, childList: true, characterData: true, attributes: true });
  setInterval(check, 20);
})();`;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function wait(page, ms = 4000) {
  const t = Date.now();
  while (Date.now() - t < ms) { const p = await page.evaluate(() => window.__p); if (p.fresh != null) return p; await sleep(30); }
  return page.evaluate(() => window.__p);
}
const url = (base, v) => `${base}/index.html?mock=1${DELAY ? '&delay=' + DELAY : ''}#${v}`;
const med = (a) => { a = a.filter((x) => x != null).sort((x, y) => x - y); return a.length ? a[Math.floor(a.length / 2)] : null; };

async function main() {
  const port = 8900 + Math.floor(Math.random() * 500), base = `http://127.0.0.1:${port}`;
  const srv = spawn('python3', ['-m', 'http.server', String(port), '--bind', '127.0.0.1'], { cwd: path.join(root, 'mt/app/static'), stdio: 'ignore' });
  await sleep(700);
  const browser = await chromium.launch();
  const res = {};
  try {
    for (const v of VIEWS) {
      const cold = [], warm = []; console.error('view', v);
      for (let r = 0; r < RUNS; r++) {
        const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        await ctx.addInitScript(INIT);
        let page = await ctx.newPage();
        await page.goto(url(base, v)); cold.push(await wait(page));
        await sleep(200); await page.close(); // storage stays in ctx
        page = await ctx.newPage();
        await page.goto(url(base, v)); warm.push(await wait(page));
        await ctx.close();
      }
      res[v] = { cold: { first: med(cold.map((x) => x.first)), fresh: med(cold.map((x) => x.fresh)) }, warm: { first: med(warm.map((x) => x.first)), fresh: med(warm.map((x) => x.fresh)) } };
    }
    // in-session navigation: Overview first, idle 1.5 s (lets idle prefetch run), then click each view in turn
    const nav = Object.fromEntries(VIEWS.map((v) => [v, []]));
    for (let r = 0; r < RUNS; r++) {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      await ctx.addInitScript(INIT);
      const page = await ctx.newPage();
      await page.goto(url(base, 'overview')); await wait(page); await sleep(1500); await page.waitForFunction(() => !document.querySelector('#view .skel')).catch(() => {});
      for (const v of VIEWS.filter((x) => x !== 'overview')) { console.error('nav', r, v);
        await page.evaluate(() => { const p = window.__p; p.t0 = performance.now(); p.first = p.fresh = null; p.ft = 0; p.mark = document.querySelector('#view').firstElementChild; });
        const link = await page.$(`#nav a[data-view="${v}"]`);
        if (link) { await link.hover(); await sleep(60); await page.evaluate(() => { window.__p.t0 = performance.now(); }); await link.click(); } else await page.evaluate((x) => { location.hash = x; }, v);
        { const w = await wait(page); if (process.env.WHY) console.error(v, JSON.stringify(w)); nav[v].push(w); }
        await sleep(150);
        await page.evaluate(() => { location.hash = '#overview'; }); await page.waitForFunction(() => document.title === 'Mosaic · Overview' && !document.querySelector('#view .skel')).catch(() => {}); await sleep(250);
      }
      await ctx.close();
    }
    for (const v of VIEWS) res[v].nav = v === 'overview' ? null : { first: med(nav[v].map((x) => x.first)), fresh: med(nav[v].map((x) => x.fresh)) };
  } finally { await browser.close(); srv.kill(); }

  const f = (x) => (x == null ? '   n/a' : String(Math.round(x)).padStart(6));
  console.log('ms (median of ' + RUNS + ')      cold first/fresh    warm first/fresh    nav first/fresh');
  for (const v of VIEWS) { const r = res[v]; console.log(v.padEnd(12), f(r.cold.first), f(r.cold.fresh), '   ', f(r.warm.first), f(r.warm.fresh), '   ', f(r.nav?.first), f(r.nav?.fresh)); }
  if (REAL) res._server = await realServer();
  if (OUT) fs.writeFileSync(OUT, JSON.stringify(res, null, 1));
}

async function realServer() {
  const port = 9400 + Math.floor(Math.random() * 400), base = `http://127.0.0.1:${port}`;
  const srv = spawn('python3', ['-c', `from mt.app import server; server.serve(port=${port}, open_window=False)`], { cwd: root, stdio: 'ignore' });
  const out = {};
  try {
    for (let i = 0; i < 40; i++) { try { await fetch(base + '/api/health'); break; } catch { await sleep(250); } }
    for (const p of ['/api/s1', '/api/positions', '/api/macro', '/api/news', '/api/sectors?w=1d', '/api/scout', '/api/picks', '/api/next']) {
      const row = {};
      for (const k of ['cold', 'warm']) { const t = performance.now(); const r = await fetch(base + p); const b = await r.arrayBuffer(); row[k] = Math.round(performance.now() - t); row.bytes = b.byteLength; row.etag = r.headers.get('etag'); row.ok = (await new Response(b).json().catch(() => ({}))).ok; }
      if (row.etag) { const t = performance.now(); const r = await fetch(base + p, { headers: { 'If-None-Match': row.etag } }); row.revalidate = Math.round(performance.now() - t); row.status304 = r.status === 304; }
      out[p] = row;
    }
    console.log('real server (ms):'); console.table(out);
  } finally { srv.kill(); }
  return out;
}
main().catch((e) => { console.error(e); process.exit(1); });
