// Observatory / Home. A single price, its daily history, and the peer moves that merit inspection.
import { html, raw, usd, num, pct, $, $$ } from '../util.js';
import { icon } from './icons.js';
import { isReplay } from './data.js';
import { mountDepth } from './home-depth.js';

export const UNIVERSE = Object.freeze({ QQQ:'Nasdaq-100', DIA:'Dow Industrials', MDY:'S&P MidCap 400', IWM:'Russell 2000', SPY:'S&P 500' });
const SYMBOLS=Object.keys(UNIVERSE), GAP=0.5;
const paths=SYMBOLS.map(s=>'/api/bars?sym='+s+'&range=3mo');
const compactDay=s=>'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')[+s.slice(5,7)-1]+' '+Number(s.slice(8));
const day=s=>compactDay(s)+', '+s.slice(0,4);
const validDay=s=>typeof s==='string'&&/^\d{4}-\d\d-\d\d$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const tone=x=>Math.abs(x)<0.005?'flat':x>0?'up':'down';
const word=x=>({flat:'held steady',up:'rose',down:'fell'})[tone(x)];
const move=x=>({flat:'Flat',up:'Up',down:'Down'})[tone(x)];
const arrow=x=>html`<svg aria-hidden="true" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">
  <path d="${({up:'M3 13 13 3 M4 3h9v9',down:'M3 3 13 13 M4 13h9V4',flat:'M2 8h12 M10 4l4 4-4 4'})[tone(x)]}"/></svg>`;
const delta=(x,suffix='%')=>html`<span class="h-delta" data-trend="${tone(x)}"><span class="sr-only">${move(x)} </span>${arrow(x)}${num(x,2,{sign:true})}${suffix}</span>`;
const risingOrFalling=x=>tone(x)==='flat'?'matched':x>0?'led':'trailed';
const relative=(r,hero)=>html`<b>${r.sym}</b> ${risingOrFalling(r.gap)} ${hero.sym}${tone(r.gap)==='flat'?'.':' by '+num(Math.abs(r.gap),2)+' percentage points.'}`;
const dot=raw('<span class="h-sep" aria-hidden="true"></span>');

// Contract: return null for absent provenance, out-of-sequence dates or nonpositive prices.
// Never infer that an intraday daily bar is a settled close.
export function parseSeries(env, sym) {
  const d = env?.data;
  if (!d || env.ok === false || d.sym !== sym || !Object.hasOwn(UNIVERSE,sym)) return null;
  const dates = d.dates, values = d.close, source = d.source || env.source;
  if (!Array.isArray(dates) || dates.length < 2 || !Array.isArray(values) || dates.length !== values.length ||
      dates.some((s,i) => !validDay(s) || (i && dates[i-1]>=s)) ||
      values.some(x => !Number.isFinite(x) || x<=0) || typeof source !== 'string' || !source.trim()) return null;
  const asOf=d.as_of || env.as_of;
  if (asOf!==dates.at(-1) || (env.as_of && env.as_of!==asOf) ||
      (env.source && d.source && env.source!==d.source)) return null;
  const price=values.at(-1), before=values.at(-2), prev=dates.at(-2), chg=(price/before-1)*100;
  if (!Number.isFinite(chg)) return null;
  return { sym, dates, values, source, asOf, price, before, prev, chg, stale:Boolean(env.offline||env.stale||d.stale),
    fixture:Boolean(d.fixture || /archive|fixture|replay/i.test(source)), mock: /mock|synthetic/i.test(source) };
}

export function compare(envs) {
  const [hero,...peers]=SYMBOLS.map((s,i)=>parseSeries(envs[i],s));
  if (!hero || hero.mock || hero.fixture!==isReplay) return null;
  const missing=[], rows=[];
  peers.forEach((p,i)=>{
    if (!p || p.asOf!==hero.asOf || p.prev!==hero.prev || p.stale!==hero.stale || p.fixture!==hero.fixture || p.mock!==hero.mock) {
      missing.push(SYMBOLS[i+1]); return;
    }
    rows.push({...p,gap:p.chg-hero.chg});
  });
  rows.sort((a,b)=>Math.abs(b.gap)-Math.abs(a.gap)||a.sym.localeCompare(b.sym));
  return {hero,rows,missing};
}



function story({hero,rows,missing}) {
  const moves=rows.map(p=>word(p.chg));
  if (!rows.length) return 'Peer comparison unavailable.';
  if (!missing.length && new Set(moves).size===1 && moves[0]!==word(hero.chg))
    return 'QQQ '+word(hero.chg)+' while all four peers '+moves[0]+'.';
  if (!missing.length && new Set(moves).size===1)
    return 'QQQ and all four peers '+word(hero.chg)+'.';
  return 'QQQ '+word(hero.chg)+'. '+moves.filter(s=>s==='rose').length+' of '+rows.length+' peers rose.';
}

// Prices stay in untransformed, 2D coordinates. The same scale drives points, labels and the focus cursor.
function plot(hero,count) {
  const values=hero.values.slice(-count),dates=hero.dates.slice(-count),n=dates.length;
  const low=Math.min(...values),high=Math.max(...values),extent=high-low||Math.max(1,low*.01);
  const max=high+extent*(high===low ? .50 : .05),min=low-extent*(high===low ? .50 : .05);
  const py=p=>100*(max-p)/(max-min);
  const points=values.map((p,i)=>({p,d:dates[i],x:100*i/(n-1),y:py(p)}));
  const pctRange=(values.at(-1)/values[0]-1)*100;
  const path=points.map(({x,y},i)=>(i?'L':'M')+(10*x).toFixed(3)+','+(3*y).toFixed(3)).join(' ');
  const ticks=[...new Set([0,Math.round((n-1)/4),Math.round((n-1)/2),Math.round((n-1)*3/4),n-1])];
  const step=[.01,.02,.05,.1,.2,.5,1,2,5,10,20,25,50,100,200,500,1000].find(i=>i>=(max-min)/4.8)||Math.ceil((max-min)/4);
  const levels=[];
  for(let i=Math.ceil(min/step);i<=Math.floor(max/step)&&levels.length<7;i++)levels.push(i*step);
  const tag=points[points.length-1];
  const markup=html`<div class="h-chart" data-trend="${tone(pctRange)}">
    <div class="h-field" role="slider" tabindex="0" aria-label="QQQ daily bars. Left and right arrows move one observation."
      aria-valuemin="1" aria-valuemax="${n}" aria-valuenow="${n}" aria-valuetext="${day(hero.asOf)+' · '+usd(hero.price)}">
      ${levels.map(p=>html`<span class="h-gridline" style="top:${py(p)}%"><span>${usd(p,step>=1?0:2)}</span></span>`)}
      <div class="h-aperture" aria-hidden="true"><div class="h-ink"><div class="h-drawing">
      <svg class="h-curve" viewBox="0 0 1000 300" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id="h-wash" x1="0" x2="0" y1="0" y2="1"><stop stop-color="currentColor" stop-opacity=".075"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient>
        </defs>
        <path class="h-fill" d="${path} L1000,300 L0,300Z" fill="url(#h-wash)"/>
        <path class="h-trace" d="${path}" vector-effect="non-scaling-stroke" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      ${points.map(({x,y},i)=>html`<i class="h-point" style="left:${x}%;top:${y}%" data-last="${i===n-1?'yes':'no'}"></i>`)}
      <span class="h-guideline" style="top:${tag.y}%"></span>
      </div></div></div><span class="h-cross" hidden></span>
      <output class="h-tooltip" hidden></output>
    </div>
    <div class="h-axis" aria-hidden="true">${ticks.map(i=>html`<span style="left:${points[i].x}%">${compactDay(points[i].d)}</span>`)}</div>
  </div>`;
  return {markup,points,pctRange};
}

function cursor(root,points) {
  const field=$('.h-field',root),guide=$('.h-cross',root),tool=$('.h-tooltip',root),dots=$$('.h-point',root);
  let idx=points.length-1;
  function show(i) {
    dots[idx].classList.remove('h-active');
    idx=Math.max(0,Math.min(i,points.length-1));
    const p=points[idx];
    dots[idx].classList.add('h-active');
    guide.hidden=tool.hidden=false;
    guide.style.left=p.x+'%';
    tool.style.left='clamp(95px,'+p.x+'%,100% - 95px)';
    tool.style.top=p.y>42?'4%':'69%';
    tool.textContent=day(p.d)+' · '+usd(p.p);
    field.setAttribute('aria-valuenow',idx+1);
    field.setAttribute('aria-valuetext',tool.textContent);
  }
  const clear=()=>{dots[idx].classList.remove('h-active');guide.hidden=tool.hidden=true;};
  const at=e=>{const rect=field.getBoundingClientRect();show(Math.round((e.clientX-rect.left)/rect.width*(points.length-1)));};
  field.onpointermove=at;field.onclick=at;
  field.onpointerleave=()=>{if(document.activeElement!==field)clear();};
  field.onfocus=()=>show(idx);field.onblur=clear;
  field.onkeydown=e=>{
    const key={ArrowLeft:idx-1,ArrowDown:idx-1,ArrowRight:idx+1,ArrowUp:idx+1,Home:0,End:points.length-1};
    if(e.key==='Escape'){clear();field.blur();e.stopPropagation();return;}
    if(Object.hasOwn(key,e.key)){e.preventDefault();e.stopPropagation();show(key[e.key]);}
  };
}

function rowMarkup(r,hero,peak) {
  const percent=Math.min(100,Math.abs(r.gap)/peak*100);
  const gapLabel=tone(r.gap)==='flat'?'Even':r.gap>0?'Ahead':'Behind';
  return html`<div class="h-item" data-flag="${Math.abs(r.gap)>=GAP?'yes':'no'}">
    <button class="h-line" id="home-peer-${r.sym}" type="button" data-peer="${r.sym}" aria-expanded="false" aria-controls="h-evidence-${r.sym}"
      aria-label="${r.sym+', '+UNIVERSE[r.sym]+', '+usd(r.price)+', '+move(r.chg)+' '+pct(Math.abs(r.chg))+', '+gapLabel+' QQQ by '+num(Math.abs(r.gap),2)+' percentage points. Show source and calculation.'}">
      <strong>${r.sym}</strong><span class="h-company"><span>${UNIVERSE[r.sym]}</span></span><span class="h-price">${usd(r.price)}</span>
      ${delta(r.chg)}
      <span class="h-gap" data-trend="${tone(r.gap)}"><span class="h-scale"><i style="width:${percent/2}%"></i></span><span>${num(r.gap,2,{sign:true})} pp</span></span>
      <span class="h-review">Details <svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14"><path d="m3 5 4 4 4-4" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="1.5"/></svg></span>
    </button>
    <div class="h-evidence" id="h-evidence-${r.sym}" role="region" aria-label="${r.sym} data and calculation" hidden>
      <div class="h-proof"><strong>${relative(r,hero)}</strong><span>${day(r.prev)} to ${day(r.asOf)} · before distributions</span>
        <span class="h-hint">Gaps use unrounded returns.</span></div>
      <div class="h-eqs">${[r,hero].map(p=>html`<div><b>${p.sym}</b> <span>${usd(p.before)} → ${usd(p.price)}</span> ${delta(p.chg)} <small>${p.source}</small></div>`)}</div>
      <button data-chart="${r.sym}" class="h-btn">${r.sym} chart ${raw(icon('external'))}</button>
    </div>
  </div>`;
}

function band(chart) {
  const series=chart.points.map(p=>p.p);
  return html`<span><b>LOW</b> ${usd(Math.min(...series))}</span><span><b>HIGH</b> ${usd(Math.max(...series))}</span>`;
}

function peerTable({hero,rows,missing},all) {
  const flags=rows.filter(r=>Math.abs(r.gap)>=GAP).length;
  const last=rows[0], peak=Math.max(GAP,Math.abs(last?.gap||0));
  const alert=last&&tone(last.gap)!=='flat'?relative(last,hero):null;
  return html`<section class="h-watch" style="--h-cols:${Math.max(1,all?rows.length:flags)}" aria-labelledby="h-queue">
      <div class="h-qtop"><div><h2 id="h-queue">What changed</h2>
        <p class="h-summary">${alert||'Largest peer gaps to QQQ, ranked by absolute size.'}</p>
      </div><div class="h-tabs h-filters" role="group" aria-label="Show differences between QQQ and peer ETFs">
          <button data-mode="flags" aria-pressed="${String(!all)}" title="Absolute difference in price returns of at least 0.50 percentage points">Gaps ≥ 0.5 pp <b>(${flags})</b></button>
          <button data-mode="all" aria-pressed="${String(all)}">All peers <b>(${rows.length})</b></button>
      </div></div>
      <div class="h-line h-head" aria-hidden="true"><span>ETF</span><span class="h-company">Index</span><span>Price</span><span>Day</span><span>Gap to QQQ</span><span></span></div>
      ${rows.map(r=>rowMarkup(r,hero,peak))}
      ${rows.length&&!flags?html`<p class="h-empty">No matched gaps at or above 0.50 percentage points.</p>`:''}
      ${missing.length?html`<p class="h-missing" role="status">Excluded: ${missing.join(', ')}. Dates, source or prices could not be matched.</p>`:''}
      <div class="h-foot"><span>${compactDay(hero.prev)} to ${day(hero.asOf)} · Price returns · pp = percentage points</span>
        <span class="h-keys"><kbd>J</kbd><kbd>K</kbd> Move <kbd>Enter</kbd> Details</span>
      </div>
    </section>`;
}

function sourceLine({hero,rows}) {
  const mixed=rows.some(r=>r.source!==hero.source);
  return html`<span class="h-date">${day(hero.asOf)}</span> ${dot} <span>${hero.source}</span>${mixed?html`<span>· additional sources in details</span>`:''}`;
}

function readout(next,chart,count,all,info,waiting) {
  const {hero}=next;
  return html`<div class="h-top"><span class="h-edition">The Market Tape</span>
      <div class="h-source">${sourceLine(next)}</div>
      <span class="h-state" role="status">${info}</span>
      <button type="button" data-refresh title="${isReplay?'Reload archive (R)':'Refresh prices (R)'}" aria-label="${isReplay?'Reload archive':'Refresh prices'}"><svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16"><path d="M13 6A5.5 5.5 0 1 0 13 10 M13 2v4H9" stroke="currentColor" stroke-width="1.35" fill="none" stroke-linejoin="round" stroke-linecap="round"/></svg> ${isReplay?'Reload archive':'Refresh'}</button>
    </div>
    <section class="h-hero" aria-label="QQQ market readout">
      <span class="h-depth-base" aria-hidden="true"></span>
      <div class="h-lead">
        <span class="h-glass" aria-hidden="true"><span class="h-sheen"></span><span class="h-ray"></span></span>
        <div class="h-name"><b>QQQ</b> ${dot} <span>Nasdaq-100 ETF</span></div>
        <div class="h-main"><h1 id="home-price" aria-label="${usd(hero.price)}"><span class="h-roll" data-direction="${tone(hero.chg)}"><span class="h-currency">$</span>${num(hero.price)}</span><span aria-hidden="true" class="h-previous">${usd(hero.before)} <small>${compactDay(hero.prev)}</small></span></h1>
        <div class="h-day">${delta(hero.chg)} <span>${usd(hero.price-hero.before,2,{sign:true})}</span><span class="h-hint">vs ${compactDay(hero.prev)}</span></div>
        <p class="h-story"><span><span>${waiting?'Comparing peers…':story(next)}</span></span><i class="h-caret" aria-hidden="true"></i></p><div class="h-band" aria-label="Selected period">${band(chart)}</div></div>
        <button type="button" data-chart="QQQ" class="h-btn">Open chart <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" fill="none" stroke-width="1.5"><path d="M2 8h12m-5-5 5 5-5 5"/></svg></button>
      </div>
      <section class="h-plot" aria-label="QQQ price history">
        <div class="h-light" aria-hidden="true"></div>
        <div class="h-plot-controls">
          <div class="h-period"><span class="h-period-value">${delta(chart.pctRange)}</span> <span class="h-period-label">${count} sessions · from ${compactDay(chart.points[0].d)}</span></div>
          <div class="h-tabs" role="group" aria-label="Chart range in trading sessions"><span class="h-unit" aria-hidden="true">Sessions</span>
            ${[...new Set([5,21,63,Math.min(63,hero.values.length)])].filter(n=>n<=hero.values.length).map(n=>html`<button aria-pressed="${String(n===count)}" data-period="${n}" title="${n} trading sessions" aria-label="${n} trading sessions">${n}</button>`)}
          </div>
        </div>
        <div class="h-graphic">${chart.markup}</div><i class="h-calibrate" aria-hidden="true"></i>
      </section>
    </section>
    ${waiting?html`<div class="h-loading" data-pending-peers>Reading peer prices…</div>`:peerTable(next,all)}`;
}

export function mount({container,api,peek,go,signal,reduced}) {
  let disposeDepth,rev=0,model=null,all=false,count=63,saved='',disposed=false,loading=false,lastRefresh=0;
  const closed=()=>disposed||signal.aborted;
  container.innerHTML=html`<div id="home-brief" aria-busy="true"><div class="h-loading" role="status">Reading daily prices…</div></div>`;
  const root=$('#home-brief',container);
  function paint(envs,pending=false,failed=false,waiting=false) {
    if(closed())return;
    const next=compare(envs);
    root.setAttribute('aria-busy',String(pending));
    if(!next) {
      disposeDepth?.();saved='';model=null;
      root.innerHTML=html`<div class="h-loading" role="alert">QQQ unavailable. A verified price series is required. <button data-refresh class="h-btn">Retry</button></div>`;
      return;
    }
    const {hero,rows,missing}=next;
    const status=failed?'Refresh failed · saved bars':
      waiting?(hero.stale?'Stale QQQ · checking…':'Checking peers…'):
      pending?'Saved bars · checking':hero.stale||rows.some(p=>p.stale)?'Stale prices':
      isReplay?'':'Latest daily bars · may be provisional';
    const fingerprint=JSON.stringify([hero,rows,missing]);
    // The partial and complete views share the exact same verified QQQ
    // response. Keep the live chart, focus, cursor and selected range intact.
    const placeholder=$('[data-pending-peers]',root);
    if(placeholder&&!waiting&&JSON.stringify(model.hero)===JSON.stringify(hero)) {
      model=next;saved=fingerprint;
      $('.h-state',root).textContent=status;
      $('.h-source',root).innerHTML=sourceLine(next);
      $('.h-story > span > span',root).textContent=story(next);
      placeholder.outerHTML=peerTable(next,all);
      return;
    }
    if(saved&&saved===fingerprint&&$('#home-price',root)) {
      $('.h-state',root).textContent=status;return;
    }
    const expanded=$('[data-peer][aria-expanded=true]',root)?.dataset.peer;
    const focus=root.contains(document.activeElement)?document.activeElement?.dataset.peer:null;
    model=next;saved=fingerprint;count=Math.min(count,hero.values.length);
    const chart=plot(hero,count);
    root.dataset.all=String(all);
    disposeDepth?.();
    root.innerHTML=readout(next,chart,count,all,status,waiting);
    disposeDepth=mountDepth(root,reduced);
    cursor(root,chart.points);
    if(expanded)$('#home-peer-'+expanded,root)?.click();
    if(focus)$('#home-peer-'+focus,root)?.focus({preventScroll:true});
  }
  let peerTimer,snapshotTimer;
  async function refresh(force=false) {
    if(closed()||loading)return;
    const seq=++rev;
    const old=paths.map(p=>peek(p));
    if(!force&&old.every(Boolean)&&compare(old)) {
      const ready=old.every(e=>!e.stale&&!e.offline);
      paint(old,!ready);
      if(ready){lastRefresh=Date.now();return;}
    }
    if(force&&$('.h-state',root))$('.h-state',root).textContent='Refreshing…';
    loading=true;
    const active=()=>!closed()&&seq===rev&&loading;
    const requests=paths.map(p=>api(p,{force}).catch(()=>null));
    // The network may be unreachable at launch. A slow cold start may show an
    // explicitly stale, validated local copy while the regular request runs.
    // No extra call on speedy starts, replay, a manual refresh or a warm tab.
    if(!isReplay&&!force&&!model&&!old[0]) {
      snapshotTimer=setTimeout(async()=>{
        if(!active()||model)return;
        const copy=await api(paths[0]+'&saved=1').catch(()=>null);
        if(!active()||model||!copy?.stale||!compare([copy]))return;
        old[0]=copy;
        paint([copy],true,false,true);
      },200);
    }
    // Give quick replies one frame to coalesce. If one peer stalls the chart
    // is still usable, with no ranks or counts until comparisons have settled.
    if(!model)requests[0].then(primary=>{
      if(!active()||!compare([primary]))return;
      clearTimeout(snapshotTimer);
      peerTimer=setTimeout(()=>{
        if(active())paint([primary],true,false,true);
      },24);
    });
    const envs=await Promise.all(requests);
    clearTimeout(peerTimer);clearTimeout(snapshotTimer);
    loading=false;
    if(closed()||seq!==rev)return;
    lastRefresh=Date.now();
    if(!envs[0]&&old[0])paint(old,false,true);
    else paint(envs);
  }
  function setPeriod(n) {
    if(!model)return;
    count=n;
    const chart=plot(model.hero,n);
    $$('[data-period]',root).forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.period)===n)));
    $('.h-period-value',root).innerHTML=delta(chart.pctRange);
    $('.h-period-label',root).textContent=n+' sessions · from '+compactDay(chart.points[0].d);
    $('.h-graphic',root).innerHTML=chart.markup;
    $('.h-band',root).innerHTML=band(chart);
    cursor(root,chart.points);
  }
  function reveal(b) {
    const expand=b.getAttribute('aria-expanded')!=='true';
    for(const el of $$('[data-peer]',root)) {
      const active=expand&&el===b;
      el.setAttribute('aria-expanded',String(active));
      const panel=$('#h-evidence-'+el.dataset.peer,root);
      panel.hidden=!active;
      if(active) {
        if(!reduced())panel.classList.add('h-reveal');
        panel.scrollIntoView({block:'nearest',behavior:'instant'});
      } else panel.classList.remove('h-reveal');
    }
  }
  root.onclick=e=>{
    const b=e.target.closest('button'); if(!b)return;
    const d=b.dataset;
    if(d.refresh!=null)refresh(true);
    if(d.chart)go('chart',d.chart);
    if(d.period)setPeriod(Number(d.period));
    if(d.peer)reveal(b);
    if(d.mode) {
      const expanded=$('[data-flag="no"] [aria-expanded=true]',root);
      if(expanded&&d.mode==='flags')reveal(expanded);
      all=d.mode==='all';
      root.dataset.all=String(all);
      $('.h-watch',root).style.setProperty('--h-cols', Math.max(1,$(all?'.h-item':'.h-item[data-flag=yes]',root).length));
      $('[data-mode]',root).forEach(n=>n.setAttribute('aria-pressed',String(b===n)));
    }
  };
  function keys(e) {
    if(closed()||e.defaultPrevented||e.metaKey||e.ctrlKey||e.altKey||e.target.closest?.('input,select,textarea,[contenteditable=true],dialog')||document.querySelector('dialog[open]'))return;
    if(!['r','Escape','j','k','ArrowDown','ArrowUp'].includes(e.key))return;
    const items=$$('[data-peer]',root).filter(b=>b.offsetWidth>0);
    if(e.key==='r'){e.preventDefault();refresh(true);return;}
    if(e.key==='Escape'){
      const b=items.find(el=>el.getAttribute('aria-expanded')==='true');
      if(b){e.preventDefault();b.click();b.focus();}return;
    }
    const ix=items.indexOf(document.activeElement);
    if(items.length&&(['j','k'].includes(e.key)||(ix!==-1&&['ArrowDown','ArrowUp'].includes(e.key)))) {
      e.preventDefault();const fwd=['j','ArrowDown'].includes(e.key);
      items[ix===-1?(fwd?0:items.length-1):(ix+(fwd?1:items.length-1))%items.length].focus();
    }
  }
  const onVisible=()=>{if(!document.hidden&&!isReplay&&Date.now()-lastRefresh>60000)refresh();};
  const timer=isReplay?null:setInterval(onVisible,60000);
  document.addEventListener('keydown',keys);
  document.addEventListener('visibilitychange',onVisible);
  function dispose(){
    disposed=true;rev++;clearInterval(timer);clearTimeout(peerTimer);clearTimeout(snapshotTimer);disposeDepth?.();
    document.removeEventListener('keydown',keys);document.removeEventListener('visibilitychange',onVisible);
  }
  signal.addEventListener('abort',dispose,{once:true});
  refresh();
  return dispose;
}


