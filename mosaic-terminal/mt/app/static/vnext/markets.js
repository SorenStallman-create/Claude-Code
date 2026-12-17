// Observatory • Markets. All charts use the values in one dated response.
// The shell owns navigation, motion preferences and module loading.
import {html, clamp, num, pct, usd} from '../util.js';
import {fanSeries} from '../fan.js';
import {validateForecast} from './forecast-data.js';
import {isReplay} from './data.js';

export const finite = Number.isFinite;
export function deltaPct(x,d=2) {
  const flat=!finite(x)||Number(Math.abs(x).toFixed(d))===0;
  const tone=flat?'flat':x>0?'gain':'loss';
  const arrow=flat?'':x>0?'↑ ':'↓ ';
  return html`<span class="${tone}">${arrow}${pct(x,d,{sign:true})}</span>`;
}
const blu = 'var(--blue)', orn = 'var(--orange)', sub = 'var(--sub)', ink = 'var(--ink)';
const dayName = new Intl.DateTimeFormat('en-US', {month:'short', day:'numeric',timeZone:'UTC'});
const short = d => dayName.format(new Date(d+'T00:00:00Z'));
const month = d => short(d.slice(0,7)+'-01').split(' ')[0] + ' ’' + d.slice(2,4);
export const dateOK = d => typeof d === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d)
  && finite(Date.parse(d)) && new Date(d).toISOString().slice(0,10) === d;
const rounded = n => Math.round(n*10)/10;
export const coords = (x,y) => rounded(x)+','+rounded(y);
export const poly = pts => 'M'+pts.join(' L');
export const barsPath = (symbol, range) => '/api/bars?sym='+encodeURIComponent(symbol)+'&range='+range;
export function validBars(e, sym) {
  const d=e?.data;
  if (!e?.ok || d?.sym !== sym || typeof d.source!=='string' || !d.source.trim() || d.source !== e.source ||
      !dateOK(d.as_of) || d.as_of !== e.as_of || !Array.isArray(d.dates) || !Array.isArray(d.close) ||
      d.dates.length !== d.close.length || d.dates.length < 2 || d.dates.at(-1) !== d.as_of ||
      !d.close.every(p => finite(p) && p>0) ||
      !d.dates.every((day,i) => dateOK(day) && (!i || day>d.dates[i-1]))) return null;
  return d;
}
export function provenance(e, detail='') {
  const status=e.fixture||e.archive?'Archive':e.offline?'Offline copy':e.stale||e.data?.stale?'Stale':'';
  const source=/forecast ledger/i.test(e.source)?'Mosaic ledger · settled Yahoo closes':e.source;
  return html`<p class="mk-src">${status?html`<strong>${status} · </strong>`:''}${source} · As of <time>${e.as_of}</time>${detail?' · '+detail:''}</p>`;
}
export function switcher(name, options, selected, description) {
  return html`<div class="mk-switch" role="group" aria-label="${description}">${options.map(([val,label])=>
    html`<button type="button" data-key="${name}" data-set="${val}" aria-pressed="${String(selected)===String(val)?'true':'false'}">${label}</button>`)}</div>`;
}
export const dot=(x,y,r=3,c=blu,extra='')=>html`<circle cx="${rounded(x)}" cy="${rounded(y)}" r="${r}" fill="${c}" class="${extra}"/>`;
export function label(x,y,text,anchor='start',cls='') {
  return html`<text class="${cls}" x="${rounded(x)}" y="${rounded(y)}" text-anchor="${anchor}">${text}</text>`;
}
export const path=(d,color=blu,w=1,cls='')=>html`<path class="${cls}" d="${d}" stroke="${color}" stroke-width="${w}" fill="none" vector-effect="non-scaling-stroke"/>`;
export const line=(x,y,u,v,c='var(--rule)',w=1,cls='')=>path(poly([coords(x,y),coords(u,v)]),c,w,cls);
export function glow(x,y,c=blu) {
  return html`<g>${dot(x,y,22,c,'mk-halo')}${dot(x,y,11,c,'mk-halo2')}${dot(x,y,5.4,c,'mk-node')}${dot(x,y,2.5,'var(--bg)')}</g>`;
}
export function field(name,w,h,graphic,description) {
  return html`<figure class="mk-field" data-field="${name}">
    <svg tabindex="0" viewBox="0 0 ${w} ${h}" role="slider" aria-label="${description}. Use left and right arrows to inspect values."
         aria-orientation="horizontal" aria-valuemin="1" xmlns="http://www.w3.org/2000/svg">
      <g aria-hidden="true">${graphic}<g class="mk-cursor" visibility="hidden">
        <line x1="0" x2="0" y1="14" y2="${h-38}" stroke="var(--sub)" stroke-dasharray="3 5"/>
        <circle r="7" fill="var(--bg)" stroke="var(--ink)" stroke-width="2"/><circle class="mk-handle" r="15" fill="none" stroke="var(--blue)" stroke-width="1.5"/></g></g>
    </svg><figcaption></figcaption></figure>`;
}
// Amber uses actual observations as a paged line printer. It never converts
// percentages into fake ASCII bars or drops sessions to fit a screen.
function terminal(fig,name,points,initial,onchange) {
  const hint=fig.querySelector('svg').getAttribute('aria-label').split('. Use left')[0]+'. Up, Down, Home, End, Page Up and Page Down select records.';
  const size=name==='reliability'?5:9;
  const id='mk-ledger-'+name;
  let selected=initial,first=clamp(initial-size+1,0,Math.max(0,points.length-size));
  fig.innerHTML=String(html`<div class="mk-lines" role="listbox" tabindex="0" aria-label="${hint}" id="${id}"></div>
    <figcaption class="mk-row"><button class="mk-link" data-page="-1" aria-label="Previous records">[ Prev ]</button>
    <span class="mk-position"></span><button class="mk-link" data-page="1" aria-label="Next records">[ Next ]</button></figcaption>`);
  const lines=fig.querySelector('.mk-lines'), status=fig.querySelector('.mk-position');
  function select(i) {
    selected=clamp(i,0,points.length-1);
    if(selected<first)first=Math.max(0,selected-size+1);
    if(selected>=first+size)first=Math.min(selected,Math.max(0,points.length-size));
    const shown=points.slice(first,first+size);
    lines.innerHTML=String(html`${shown.map((point,k)=>{
      const n=first+k;
      return html`<div class="mk-line" role="option" id="${id}-${n}" data-row="${n}" aria-selected="${String(n===selected)}" aria-setsize="${points.length}" aria-posinset="${n+1}">
        <span aria-hidden="true">${n===selected?'>':' '}</span><span>${String(n+1).padStart(3,'0')}</span>
        <span>${point.read.split(/\s+·\s+|\n/).map(part=>html`<span>${part}</span>`)}</span></div>`;
    })}`);
    lines.setAttribute('aria-activedescendant',id+'-'+selected);
    status.textContent=(first+1)+'–'+(first+shown.length)+' / '+points.length;
    fig.querySelector('[data-page="-1"]').disabled=first===0;
    fig.querySelector('[data-page="1"]').disabled=first+shown.length>=points.length;
    onchange?.(selected);
  }
  lines.onkeydown=e=>{
    const move={ArrowLeft:-1,ArrowDown:1,ArrowUp:-1,ArrowRight:1,PageDown:size,PageUp:-size,Home:-points.length,End:points.length,Escape:initial-selected}[e.key];
    if(move===undefined)return;
    e.preventDefault();e.stopPropagation();select(selected+move);
  };
  fig.onclick=e=>{
    const row=e.target.closest('[data-row]'),page=e.target.closest('[data-page]');
    if(!row&&!page)return;
    if(row)select(Number(row.dataset.row));
    else {
      const move=size*Number(page.dataset.page);
      first=clamp(first+move,0,Math.max(0,points.length-size));
      select(selected+move);
    }
    lines.focus({preventScroll:true});
  };
  select(selected);
}
// Readout is also the slider's accessible value. No secondary projection is computed on hover.
export function inspect(root,name,points,initial=points.length-1,mode='x',onchange=null) {
  const fig=root.querySelector('[data-field="'+name+'"]');
  if(!fig || !points.length) return;
  if(document.documentElement.dataset.theme==='amber')return terminal(fig,name,points,initial,onchange);
  const el=fig.querySelector('svg'), cap=fig.querySelector('figcaption'), mark=el.querySelector('.mk-cursor');
  let index=-1, pinned=initial;
  function choose(i,active=true) {
    i=clamp(i,0,points.length-1);
    const p=points[i];
    mark.setAttribute('visibility',active?'visible':'hidden');
    const reading=p.rest&&!active?p.rest:p.read;
    if(index===i&&cap.textContent===reading) {
      if(p.alternate)el.querySelector('.mk-alternate')?.setAttribute('visibility',active?'visible':'hidden');
      return;
    }
    index=i;
    mark.setAttribute('transform','translate('+p.x+' 0)');
    for(const c of mark.querySelectorAll('circle')) c.setAttribute('cy',p.y);
    if(mode==='xy') mark.querySelector('line').setAttribute('visibility','hidden');
    el.setAttribute('aria-valuenow',i+1);
    el.setAttribute('aria-valuetext',p.read);
    cap.textContent=reading;
    if(p.alternate){
      const second=el.querySelector('.mk-alternate')||mark.cloneNode(true);
      second.classList.add('mk-alternate');
      second.setAttribute('transform','translate('+p.alternate.x+' 0)');
      for(const c of second.querySelectorAll('circle')) c.setAttribute('cy',p.alternate.y);
      second.setAttribute('visibility',active?'visible':'hidden');
      if(!second.parentElement)mark.after(second);
    }
    if(onchange) onchange(i);
  }
  el.setAttribute('aria-valuemax',points.length);
  choose(initial,false);
  const cursor=e=>{
    const matrix=el.getScreenCTM();
    if(!matrix) return;
    const {x,y}=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());
    let near=Infinity, best=0;
    points.forEach((p,i)=>{const d=Math.min((x-p.x)**2+(mode==='xy'?(y-p.y)**2:0),p.alternate?(x-p.alternate.x)**2+(y-p.alternate.y)**2:Infinity);if(d<near){near=d;best=i;}});
    choose(best);
  };
  el.onpointermove=cursor;
  el.onpointerdown=e=>{cursor(e);pinned=index;};
  el.onpointerleave=()=>choose(pinned,el.matches(':focus-visible'));
  el.onfocus=()=>choose(pinned);
  el.onblur=()=>choose(pinned,false);
  el.onkeydown=e=>{
    const step=e.shiftKey?10:1;
    const next={ArrowRight:index+step,ArrowUp:index+step,ArrowLeft:index-step,ArrowDown:index-step,Home:0,End:points.length-1,Escape:initial}[e.key];
    if(next===undefined) return;
    e.preventDefault(); e.stopPropagation(); choose(next,e.key!=='Escape'); pinned=index;
  };
}
const qkeys=['p05','p25','p50','p75','p95'];
const qLabels=['5th','25th','Median','75th','95th'];
function cone(d,bars,compact) {
  const s=fanSeries(d,bars), n=s.dates.length, h=d.horizon_days;
  const hist=s.actual.slice(0,n), close=d.price, f=d.fan;
  const days=[...hist,close,...f.p50], hi=Math.max(...hist,close,...f.p95), lo=Math.min(...hist,close,...f.p05);
  const span=Math.max(hi-lo,close*.002), center=(lo+hi)/2;
  const [w,H,l,r,t,b]=compact?[386,268,63,286,44,225]:[900,388,61,789,44,340];
  const start=n?l+(r-l)*clamp(n/(n+h),.28,.53):l;
  const x=i=>i<n?l+i*(start-l)/n:start+(i-n)*(r-start)/h;
  const y=p=>(t+b)/2-(p-center)*(b-t)/span;
  const seq=[0,...f.days], at=(k,i)=>i===0?close:f[k][i-1];
  const contour=k=>seq.map(i=>coords(x(n+i),y(at(k,i))));
  const band=(a,z,gradient)=>html`<path d="${poly([...contour(a),...contour(z).reverse()])} Z" fill="url(#${gradient})"/>`;
  const ticks=Array.from({length:5},(_,i)=>center+span*(i/4-.5));
  const pts=days.map((p,i)=>({x:x(i),y:y(p),read:i<=n?(i<n?s.dates[i]:d.as_of)+'   ·   Close '+usd(p):
    'Day '+(i-n)+'   ·   Median '+usd(p)+'   ·   90% band '+usd(at('p05',i-n))+' to '+usd(at('p95',i-n))}));
  pts.at(-1).rest='Day '+h+'   ·   Median '+usd(d.quantiles.p50)+'   ·   '+(compact?'Tap to inspect':'Move or use ← → to inspect');
  const annotated=['p95','p50','p05'].map(k=>({k,yp:y(d.quantiles[k])}));
  annotated[1].ty=clamp(annotated[1].yp,75,b-32);
  annotated[0].ty=Math.min(annotated[0].yp,annotated[1].ty-38);
  annotated[2].ty=Math.max(annotated[2].yp,annotated[1].ty+38);
  const art=html`<defs>
    <linearGradient id="mk-lens"><stop stop-color="var(--blue)" stop-opacity=".35"/><stop offset="1" stop-color="var(--blue)" stop-opacity=".07"/></linearGradient>
    <linearGradient id="mk-lens-core"><stop stop-color="var(--blue)" stop-opacity=".42"/><stop offset="1" stop-color="var(--blue)" stop-opacity=".19"/></linearGradient>
    <linearGradient id="mk-lens-rib"><stop stop-color="var(--blue)" stop-opacity=".63"/><stop offset="1" stop-color="var(--blue)" stop-opacity=".48"/></linearGradient>
    <linearGradient id="mk-lens-area" x2="0" y2="1"><stop stop-color="var(--blue)" stop-opacity=".2"/><stop offset="1" stop-color="var(--blue)" stop-opacity="0"/></linearGradient>
  </defs>
  ${ticks.map(p=>html`${line(l,y(p),r,y(p),'var(--rule)',1,'mk-dotline')}${label(l-10,y(p)+4,usd(p,span<8?2:0),'end')}`)}
  ${n?html`<path d="${poly([...pts.slice(0,n+1).map(p=>coords(p.x,p.y)),coords(start,b),coords(l,b)])}Z" fill="url(#mk-lens-area)"/>
  ${path(poly(pts.slice(0,n+1).map(p=>coords(p.x,p.y))),sub,1.5)}
  ${pts.slice(0,n).map(p=>dot(p.x,p.y,n>45?1.5:2.6,sub))}
  ${label(l,H-12,short(s.dates[0]))}${label(start,H-12,short(d.as_of),'middle','mk-em')}`:label(l,H-12,short(d.as_of))}
  ${line(start,21,start,b+9,sub,1,'mk-dash')}
  <defs><clipPath id="mk-outlook"><rect class="mk-draw" x="${start-1}" y="0" width="${r-start+8}" height="${H}" style="transform-origin:${start-1}px 50%"/></clipPath></defs>
  <g class="mk-series">${band('p05','p95','mk-lens')}${band('p10','p90','mk-lens')}${band('p25','p75','mk-lens-core')}
  ${seq.slice(1).map(i=>line(x(n+i),y(at('p05',i)),x(n+i),y(at('p95',i)),blu,.8,'mk-rib'))}
  ${['p05','p95','p25','p75'].map(k=>path(poly(contour(k)),'url(#mk-lens-rib)',1.4))}
  ${path(poly(contour('p50')),ink,1.7,'mk-dash')}
  ${seq.slice(1).map(i=>dot(x(n+i),y(at('p50',i)),h>30?1.3:2,ink))}</g>
  ${glow(start,y(close))}
  ${annotated.map(({k,yp,ty},i)=>html`${line(r,yp,r+14,ty,'var(--sub)')}${dot(r,yp,4, i===1?ink:blu)}
     ${label(r+21,ty-6,['95TH','MEDIAN','5TH'][i],'start','mk-mini')}${label(r+21,ty+12,usd(d.quantiles[k]),'start',i===1?'mk-em':'mk-price')}`)}
  ${label(r,H-12,'+'+h+(compact?' D':' sessions'),'end','mk-em')}
  ${label((r+start)/2,18,'MODEL RANGE','middle','mk-mini')}${n?label((l+start)/2,18,'CLOSES','middle','mk-mini'):''}`;
  return {markup:field('cone',w,H,art,d.symbol+' closing prices and forecast price bands'),pts,warning:s.warning};
}
function reliability(points,title) {
  if(!points.length) return {markup:html`<p class="mk-empty">Not enough verified history to plot reliability.</p>`,dots:[]};
  const l=42,w=308,t=14,b=178,fx=p=>l+p*(w-l)/100,fy=p=>b-(b-t)*p/100;
  const dots=points.map(p=>({x:fx(p.nominal_pct),y:fy(p.observed_pct),read:pct(p.nominal_pct,0)+' target → '+pct(p.observed_pct,1)+' observed'+
    (finite(p.lo95_pct)?'\n95% interval: '+num(p.lo95_pct,1)+'–'+pct(p.hi95_pct,1):'')}));
  const art=html`${[0,50,100].map(a=>html`${line(l,fy(a),w,fy(a),'var(--rule)',1,'mk-dotline')}${line(fx(a),t,fx(a),b,'var(--rule)',1,'mk-dotline')}${label(l-7,fy(a)+4,a+'%','end')}${label(fx(a),b+19,a+'%','middle')}`)}
  ${line(l,b,w,t,sub,1.25,'mk-dash')}
  ${path(poly(dots.map(p=>coords(p.x,p.y))),blu,2)}
  ${points.map((p,i)=>html`${finite(p.lo95_pct)?html`${line(dots[i].x,fy(p.lo95_pct),dots[i].x,fy(p.hi95_pct),ink,1.2)}
    ${[p.lo95_pct,p.hi95_pct].map(a=>line(dots[i].x-4,fy(a),dots[i].x+4,fy(a),ink))}`:''}
    ${dot(dots[i].x,dots[i].y,4.3,blu,'mk-node')}`)}`;
  return {markup:field('reliability',338,207,art,title+' reliability, horizontal target and vertical observed percent'),dots};
}
function record(d) {
  const t=d.track_record, r=d.record;
  if(!t && !r) return null;
  return {n:t?t.n:r.n,asOf:t?t.last_origin:r.as_of,origin:!!t,
    points:[{nominal_pct:50,observed_pct:t?t.coverage_50_pct:r.cov50},{nominal_pct:90,observed_pct:t?t.coverage_90_pct:r.cov90}]};
}
function forecast(env,hist,state) {
  const d=env.data,r=d.risk_bands,ok=r.status==='experimental',pr=record(d);
  const m=state.metric==='price' && pr?'price':ok?(state.metric==='dd'?'dd':'vol'):pr?'price':null;
  const isDD=m==='dd', metric=isDD?'drawdown_loss_pct':'volatility_ann_pct';
  const rows=m==='price'?pr.points:ok?r.reliability[metric]:[];
  const title=m==='price'?'Price coverage':isDD?'Drawdown reliability':'Volatility reliability';
  const rel=reliability(rows,title), q=ok?r[metric]:null;
  const valid=validBars(hist,d.symbol), matched=valid?.as_of===d.as_of && Math.abs(valid.close.at(-1)-d.price)<.0051;
  const c=cone(d,matched?valid:null,state.compact);
  const choices=[...(pr?[['price','Price']]:[]),...(ok?[['vol','Volatility'],['dd','Drawdown']]:[])];
  const h=d.horizon_days,terminal=state.theme==='amber';
  const markup=html`<header class="mk-head">
    <div><div class="mk-kicker"><b>${d.symbol}</b> <i></i> Price outlook <i></i> ${h} sessions</div>
      <h1>${usd(d.quantiles.p05)} <span>–</span> ${usd(d.quantiles.p95)}</h1>
      <p class="mk-label">90% model band <i></i> Starting close ${usd(d.price)} <i></i> Direction unproven</p>
    </div>
    <div class="mk-controls">${switcher('h',[[5,'5D'],[21,'21D'],[63,'63D']],h,'Forecast trading days')}
      ${provenance(env)}</div>
  </header>
  <div class="mk-stage mk-fc">
    <section class="mk-main" aria-label="Forecast range">
      <div class="mk-row"><h2>${terminal?'Closing range':'Price fan'}${pr?'':html` <small>Price coverage unavailable</small>`}</h2>${terminal?html`<p class="mk-legend">[ closes / forecast sessions ]</p>`:html`<p class="mk-legend"><span>▰ 50% inner</span><span>◇ 90% outer</span></p>`}</div>
      ${c.markup}
      <p class="mk-src">${c.warning || ('Closes: '+(hist.offline?'Offline copy · ':hist.stale||valid.stale?'Stale · ':'')+valid.source+' · As of '+valid.as_of)}</p>
    </section>
    <aside class="mk-side" aria-label="Measured reliability">
      ${choices.length>1?switcher('metric',choices,m,'Reliability measurement'):''}
      ${ok||pr?html`<h2>${title}</h2>
      ${m==='price'?html`<p class="mk-note">${pr.n} historical forecasts · ${pr.origin?'last origin':'as of'} ${pr.asOf}</p>`:
      html`<p class="mk-note">${r.n_origins} month-end tests · windows may overlap</p>`}
      ${terminal?'':html`<div class="mk-row mk-axis"><span>↑ Observed</span><span>Target →</span></div>`}
      ${rel.markup}
      ${m!=='price'?html`<div class="mk-est">
      <div>${isDD?'Median loss':'Median, annualized'}<b>${isDD?deltaPct(-q.p50,1):pct(q.p50,1)}</b></div>
      <div>5th to 95th<b>${num(q.p05,1)}–${pct(q.p95,1)}</b></div></div>`:''}
      ${m==='price'?'':html`<p class="mk-caution">Experimental · no proven improvement</p>`}`:
      html`<h2>No verified record</h2><p class="mk-note">${r.reason}</p>`}
    </aside>
  </div>
  <details class="mk-details"><summary>How to read this forecast</summary>
    <p>Price bands are estimated closing-price percentiles, not a promise of coverage. ${terminal?'Page Up and Page Down move across the record.':'The dashed line is the median.'} Arrow keys inspect each session. ${pr?'The price plot compares central-band targets with observed coverage.':'No comparable price study is available for this date and horizon.'}</p>
    ${ok?html`<p>Risk bands use adjusted closes. Volatility is annualized root-mean-square daily log return. Drawdown is the largest peak-to-trough loss, including the starting close, not an intraday low. Loss percentiles are positive magnitudes.</p>
    <p>Risk reliability counts outcomes at or below each forecast percentile. ${terminal?'Intervals are pointwise 95% block-bootstrap intervals.':'The diagonal represents perfect reliability. Whiskers are pointwise 95% block-bootstrap intervals.'} These are unscaled reference estimates, not a directional signal. ${r.n_origins<60?'Limited history: fewer than 60 month-end tests.':''}</p>`:''}
    <div class="mk-table-wrap"><table><caption>Day ${h} · ${d.source} · As of ${d.as_of}</caption>
    <thead><tr><th>Percentile</th><th>Price</th><th>Change</th>${ok?html`<th>Annualized volatility</th><th>Drawdown loss</th>`:''}</tr></thead>
    <tbody>${qkeys.map((k,i)=>html`<tr><th>${qLabels[i]}</th><td>${usd(d.quantiles[k])}</td><td>${deltaPct(d.quantiles_pct[k])}</td>
      ${ok?html`<td>${pct(r.volatility_ann_pct[k])}</td><td>${pct(r.drawdown_loss_pct[k])}</td>`:''}</tr>`)}</tbody></table></div>
  </details>`;
  return {markup,bind:root=>{inspect(root,'cone',c.pts);inspect(root,'reliability',rel.dots,Math.floor(rel.dots.length/2));}};
}

const modes=[['close','Price'],['river','Drawdown'],['clock','Volatility'],['calendar','Calendar']];
export function priceSeries(d,river) {
  if(!river) return d.dates.map((day,i)=>({day,val:d.close[i]}));
  const settled=completeMonths(d);
  return settled.slice(11).map(({day,price},i)=>({day,val:100*(price/Math.max(...settled.slice(i,i+12).map(m=>m.price))-1)}));
}
// A later month confirms completion, as does a settled archive on the last calendar day.
function completeMonths(d) {
  const out=[];let start=0;
  for(let i=0;i<d.dates.length;i++){
    const day=d.dates[i];
    const next=d.dates[i+1] || (d.fixture ? new Date(Date.parse(day)+86400000).toISOString() : day);
    if(day.slice(0,7)===next.slice(0,7))continue;
    if(start>0) out.push({day,price:d.close[i],log:d.close.slice(start,i+1).map((p,j)=>Math.log(p/d.close[start+j-1]))});
    start=i+1;
  }
  return out;
}
function historyPlot(d,river,compact) {
  const data=priceSeries(d,river), values=data.map(p=>p.val), count=data.length;
  if(count<2) throw Error('Not enough month-end prices.');
  const threshold=river&&d.sym==='QQQ', ceiling=river?0:Math.max(...values);
  const low=Math.min(...values,threshold?-20:Infinity);
  const floor=river?Math.floor(low/10)*10:low,span=ceiling-floor || (river?10:.1);
  const [w,H,l,r,t,b]=compact?[375,266,70,351,28,220]:[1280,420,81,1190,45,367];
  const y=p=>t+(ceiling-p)*(b-t)/span, x=i=>l+i*(r-l)/(count-1);
  const fmt=p=>river?pct(p,1):usd(p);
  const pts=data.map(({day,val},i)=>({x:x(i),y:y(val),read:day+'   ·   '+(river?'From 12-month high ':'Close ')+fmt(val)+
    (i>0&&!river?'   ·   '+pct(100*(val/values[i-1]-1),2,{sign:true})+' vs. prior close':'')}));
  const extreme=values.indexOf(river?Math.min(...values):ceiling);
  pts.at(-1).rest=(river?'Deepest decline: ':'Highest close: ')+fmt(values[extreme])+'   ·   '+data[extreme].day;
  const graph=pts.map(p=>coords(p.x,p.y)), tone=river?orn:blu;
  const ticks=Array.from({length:5},(_,i)=>ceiling-i*span/4);
  const steps=compact?2:5;
  const labels=[...new Set(Array.from({length:steps+1},(_,i)=>Math.round((count-1)*i/steps)))];
  const art=html`<defs><linearGradient id="mk-chart-fill" x1="0" y1="${river?1:0}" x2="0" y2="${river?0:1}">
  <stop stop-color="${tone}" stop-opacity=".47"/><stop offset=".62" stop-color="${tone}" stop-opacity=".1"/><stop offset="1" stop-color="${tone}" stop-opacity=".01"/></linearGradient>
  <linearGradient id="mk-chart-edge"><stop stop-color="${sub}" stop-opacity=".7"/><stop offset="1" stop-color="${tone}"/></linearGradient></defs>
  ${ticks.map(p=>html`${label(l-14,y(p)+5,river?pct(p,compact&&span>=10?0:1):usd(p,span<10?2:0),'end')}${line(l,y(p),r,y(p),'var(--rule)',1,'mk-dotline')}`)}
  ${labels.map(i=>html`${line(x(i),t,x(i),b,'var(--rule)',1,'mk-dotline')}${label(x(i),H-14,count>100||river?month(data[i].day):short(data[i].day),compact&&i===count-1?'end':'middle')}`)}
  <defs><clipPath id="mk-once"><rect class="mk-draw" x="0" y="0" width="${w}" height="${H}"/></clipPath></defs>
  <g class="mk-series"><path d="${poly([...graph,coords(r,river?t:b),coords(l,river?t:b)])}Z" fill="url(#mk-chart-fill)"/>
  ${path(poly(graph),'url(#mk-chart-edge)',2)}
  ${pts.filter((_,i)=>i%Math.max(1,Math.ceil(count/(compact?42:95)))===0).map(p=>dot(p.x,p.y,count>100?1.8:2.8,tone))}
  ${threshold?html`${line(l,y(-20),r,y(-20),orn,6,'mk-halo2')}${line(l,y(-20),r,y(-20),orn,2,'mk-dash')}
  ${label(r-4,y(-20)-12,'S1 EXIT REFERENCE  −20%','end','mk-threshold')}`:''}
  ${dot(x(extreme),y(values[extreme]),4.5,tone,'mk-node')}
  <g class="mk-last">${glow(r,pts.at(-1).y,tone)}</g></g>
  ${compact?'':label(r+17,pts.at(-1).y+5,fmt(values.at(-1)),'start','mk-em')}`;
  return {markup:field('history',w,H,art,river?'Trailing 12-month drawdown':'Closing prices'),pts, data};
}
function chart(env,s) {
  const d=validBars(env,s.symbol);
  if(!d) throw Error('Market series does not match the requested symbol or date.');
  const v=s.mode, river=v==='river', price=v==='close';
  const plot=v==='calendar'?calendar(d,s.compact):v==='clock'?clock(d,s.compact):historyPlot(d,river,s.compact);
  const data=plot.data, latest=data.at(-1), change=100*(d.close.at(-1)/d.close[0]-1);
  const title={close:'Closing price',river:'12-month drawdown',calendar:'Daily moves',clock:'Realized volatility'}[v];
  const hero=price?usd(latest.val):v==='calendar'||river?deltaPct(latest.val):pct(latest.val);
  const controls=price?switcher('range',[['1mo','1M'],['3mo','3M'],['6mo','6M'],['1y','1Y'],['5y','5Y']],s.range,'Displayed price history'):'';
  const gloss=price?html`${deltaPct(change)} <i></i> ${d.dates[0]} to ${d.as_of}`:
    river?(latest.val===0?'At the 12-month high · ':'Below the 12-month high · ')+latest.day:v==='calendar'?'Most recent day · '+latest.day:
    'Annualized · month ended '+latest.day;
  const desc=s.theme==='amber'&&v==='calendar'?'Daily closing moves':price?'Daily closes · price return only':river?'Month-end closes only · excludes incomplete months':
    v==='calendar'?'● Up     ◆ Down     – Flat     ·     Size by absolute return':'12-month volatility clock';
  return {markup:html`<header class="mk-head"><div><div class="mk-kicker"><b>${d.sym}</b> <i></i> ${title}</div>
    <h1>${hero}</h1><p class="mk-label">${gloss}</p></div>
    <div class="mk-controls">${switcher('mode',modes,v,'Chart study')}${provenance(env)}</div></header>
    <section class="mk-stage mk-main mk-wide">
      <div class="mk-row"><h2>${desc}</h2>${controls}</div>${plot.markup}
      <div class="mk-row mk-foot"><span>${river?(d.sym==='QQQ'?'Source: Mosaic S1 rule, −20% at month-end. Reference only.':'Closing prices only, not intraday lows.'):s.theme==='amber'?'Select a row or use ↑ ↓ to inspect.':s.compact?'Tap a point, or use ← → to inspect.':'Move over the chart or use ← → to inspect.'}</span>
      <button class="mk-link" data-go="forecast" data-sym="${d.sym}">Explore forecast →</button></div>
    </section>`,bind:root=>inspect(root,'history',plot.pts,plot.pts.length-1,plot.mode)};
}

// Each request belongs to one mounted screen and one selection. A slow earlier response
// cannot overwrite the active selection. Retry bypasses caches for every visible panel.
const visualCache=new Map();
// Templates are reused only after the normal API freshness check, with an exact
// input match. No ledger data is retained, and an offline response is never replayed.
function materialize(root, route, config, replies, paint, force) {
  const eligible=config.mode!=='forward' && replies.length && replies.every(e=>e?.ok&&!e.stale&&!e.offline&&!e.data?.stale);
  const key=eligible?JSON.stringify([route,config]):null;
  const signature=eligible?JSON.stringify(replies,(k,v)=>k==='cachedAt'?undefined:v):null;
  const existing=eligible&&!force?visualCache.get(key):null;
  let item=existing;
  if(!item||item.signature!==signature){
    const {markup,bind}=paint(config,replies);
    const template=document.createElement('template');
    template.innerHTML=String(markup);
    item={signature,template,bind};
    if(eligible){
      if(visualCache.size>=8)visualCache.delete(visualCache.keys().next().value);
      visualCache.set(key,item);
    }
  }
  root.replaceChildren(item.template.content.cloneNode(true));
  item.bind?.(root);
}
// One hero per section. The shell owns the incoming page transform. Here only
// the selected data plane, backlight and its shadow lift; numbers never count up.
const entered=new Set();
function attachDepth(root,ctx,config) {
  const price=ctx.route==='chart'&&config.mode==='close';
  const years=ctx.route==='scorecard'&&config.mode==='funds';
  const cone=ctx.route==='forecast';
  if(config.theme==='amber'||(!price&&!years&&!cone))return;
  const scene=root.querySelector('.mk-stage'),field=scene?.querySelector('.mk-field'),svg=field?.querySelector('svg');
  if(!svg)return;
  const ctl=new AbortController(), opts={signal:ctl.signal};
  const quiet=()=>ctx.reduced()||document.documentElement.dataset.quiet==='true';
  const theme=()=>document.documentElement.dataset.theme;
  const details=price?'price':cone?'cone':'years';
  field.dataset.mkDepth=details;
  let frame=0,cleanup=0,first=null,latestX=0,latestY=0;
  const reset=()=>{
    clearTimeout(cleanup);cancelAnimationFrame(frame);frame=0;
    delete field.dataset.raised;delete field.dataset.moving;
    for(const key of ['--mx','--my','--tx','--ty','--rx','--ry'])field.style.removeProperty(key);
    if(first){first.cancel();first=null;}
    field.querySelector('.mk-series')?.removeAttribute('clip-path');
  };
  const settle=()=>{
    clearTimeout(cleanup);field.dataset.moving='true';
    cleanup=setTimeout(()=>{delete field.dataset.moving;},420);
  };
  function focus(x=0,y=0) {
    latestX=x;latestY=y;
    if(quiet()||frame)return;
    frame=requestAnimationFrame(()=>{
      frame=0;if(quiet()||ctl.signal.aborted)return;
      x=latestX;y=latestY;
      field.dataset.raised='true';settle();
      field.style.setProperty('--mx',(x*5.5).toFixed(2)+'px');
      field.style.setProperty('--my',(y*5.5).toFixed(2)+'px');
      field.style.setProperty('--tx',Math.round(x*2)+'px');
      field.style.setProperty('--ty',Math.round(y*2-3)+'px');
      field.style.setProperty('--rx',(-y*1.25).toFixed(2)+'deg');
      field.style.setProperty('--ry',(x*.64).toFixed(2)+'deg');
    });
  }
  function release() {
    cancelAnimationFrame(frame);frame=0;
    if(quiet())return reset();
    if(!field.dataset.raised)return;
    delete field.dataset.raised;settle();
  }
  field.addEventListener('pointermove',e=>{
    if(e.pointerType==='touch'||quiet())return;
    const a=field.getBoundingClientRect();
    focus(clamp(2*(e.clientX-a.left)/a.width-1,-1,1),clamp(2*(e.clientY-a.top)/a.height-1,-1,1));
  },opts);
  field.addEventListener('pointerleave',()=>{if(!svg.matches(':focus-visible'))release();},opts);
  svg.addEventListener('focus',()=>{if(svg.matches(':focus-visible'))focus();},opts);
  svg.addEventListener('blur',release,opts);
  window.addEventListener('vnext:motion',reset,opts);
  window.addEventListener('vnext:theme',reset,opts);
  const sceneKey=theme()+':'+details;
  if(!entered.has(sceneKey)){
    entered.add(sceneKey);
    if(!quiet()&&years&&theme()!=='amber'){
      const marker=field.querySelector('.tk-point[data-current] .tk-bead');
      if(marker?.animate){
        first=marker.animate([{transform:'translateY(5px)',opacity:.68},{transform:'translateY(0)',opacity:1}],
          {duration:theme()==='absolute'?250:310,easing:'cubic-bezier(.18,.72,.25,1)'});
        first.onfinish=()=>{first=null;};
      }
    }else if(!quiet()&&(price||cone)){
      const screen=field.querySelector('.mk-draw'), ink=field.querySelector('.mk-series');
      if(screen?.animate&&ink){
        ink.setAttribute('clip-path',cone?'url(#mk-outlook)':'url(#mk-once)');
        first=screen.animate([{transform:'scaleX(0)'},{transform:'scaleX(1)'}],
          {duration:({absolute:250,hud:270,aurora:390,tape:335,swiss:285})[theme()]||325,fill:'both',
           easing:({absolute:'steps(5,end)',hud:'linear',swiss:'cubic-bezier(.22,.79,.33,1)'})[theme()]||'cubic-bezier(.22,.73,.27,1)'});
        first.onfinish=()=>{ink.removeAttribute('clip-path');first?.cancel();first=null;};
      }
    }
  }
  return ()=>{ctl.abort();reset();};
}

export function mountStudy(ctx, state, pathsFor, paint) {
  const {container,signal,api,peek,go,route}=ctx;
  const root=document.createElement('article');
  root.className='mk'+(route==='scorecard'?' tk':'');root.dataset.mview=route;
  container.replaceChildren(root);
  const compact=window.matchMedia('(max-width:860px)');
  let ticket=0,lastButton=null,releaseDepth,lastReplies=null;
  signal.addEventListener('abort',()=>releaseDepth?.(),{once:true});
  function run(force=false,reflow=false){
    const turn=++ticket;
    const requests=pathsFor(state);
    const finish=replies=>{
      if(signal.aborted||turn!==ticket) return;
      const config={...state,compact:compact.matches,theme:document.documentElement.dataset.theme};
      lastReplies=replies;
      try{
        releaseDepth?.();releaseDepth=null;
        materialize(root,route,config,replies,paint,force);
        releaseDepth=attachDepth(root,ctx,config);
        root.dataset.ready='true';
      }catch{
        root.dataset.ready='error';
        root.innerHTML=String(html`<section class="mk-error" role="alert"><h1>${route==='scorecard'?'Record':config.symbol+' '+route} unavailable</h1>
          <p>${isReplay?'The archive has no matching, verified data for this selection.':'The source did not return a complete, matching record.'} No estimate shown.</p>
          <button class="mk-link" data-retry>Retry</button> ${route==='forecast'||route==='chart'?html`<button class="mk-link" data-go="${route}" data-sym="QQQ">Open QQQ →</button>`:''}</section>`);
      }
      root.removeAttribute('aria-busy');
      if(lastButton) {
        const target=[...root.querySelectorAll('[data-key]')].find(b=>b.dataset.key===lastButton.key&&b.dataset.set===lastButton.val);
        (target || root.querySelector('button'))?.focus({preventScroll:true});lastButton=null;
      }
    };
    if(reflow&&lastReplies)return finish(lastReplies);
    const cached=force?[]:requests.map(p=>peek(p));
    if(cached.length===requests.length&&cached.every(e=>e&&!e.stale&&!e.offline)) return finish(cached);
    root.setAttribute('aria-busy','true'); delete root.dataset.ready;
    if(!root.childElementCount) root.innerHTML='<div class="mk-opening" role="status">Reading dated records…</div>';
    Promise.all(requests.map(p=>api(p,{force}).catch(()=>null))).then(finish);
  }
  // A narrower viewport reuses the same stamped input, never a new provider call.
  compact.addEventListener('change',()=>{
    if(root.dataset.ready==='true')run(false,true);
  },{signal});
  window.addEventListener('vnext:theme',()=>{if(root.dataset.ready==='true')run(false,true);},{signal});
  root.onclick=e=>{
    const button=e.target.closest('button');
    if(!button)return;
    const {key,set,go:to,sym}=button.dataset;
    if(to) return go(to,sym);
    if(button.hasAttribute('data-retry')) {lastButton={};return run(true);}
    if(!key||!Object.hasOwn(state,key)||set===undefined||String(state[key])===set) return;
    lastButton={key,val:set};
    state[key]=key==='h'?Number(set):set;
    run();
  };
  run();
}

export function mount(ctx) {
  const {route,symbol}=ctx;
  const state={symbol,h:21,metric:'price',range:'1y',mode:'close'};
  return mountStudy(ctx,state,s=>{
    if(route==='forecast') return ['/api/forecast?sym='+encodeURIComponent(symbol)+'&h='+s.h,barsPath(symbol,s.h===63?'6mo':'3mo')];
    if(route==='scout') return funds.map(sym=>barsPath(sym,'1y'));
    return [barsPath(symbol,s.mode==='close'?s.range:'5y')];
  },(s,all)=>{
    const [main,hist]=all;
    if(route==='forecast') return forecast(validateForecast(main,symbol,s.h,{demo:false}),hist,s);
    if(route==='scout')return scout(publicCrossSection(all),s.compact||s.theme==='amber');
    return chart(main,s);
  });
}

export function calendar(d,compact=false) {
  // One calendar year ending in the supplied month, daily moves use the previous
  // available close. Calendar slots are not interpolated across holidays.
  const last=new Date(d.as_of), from=Date.UTC(last.getUTCFullYear(),last.getUTCMonth()-11,1);
  const week=7*86400000, anchor=from-((new Date(from).getUTCDay()+6)%7)*86400000;
  const nWeeks=1+Math.floor((last.getTime()-anchor)/week);
  const data=d.dates.flatMap((day,i)=>i&&Date.parse(day)>=from?
    [{day,val:100*(d.close[i]/d.close[i-1]-1),price:d.close[i]}]:[]);
  if(data.length<2) throw Error('Incomplete calendar');
  const split=Date.UTC(last.getUTCFullYear(),last.getUTCMonth()-5,1);
  const splitWeek=Math.floor((split-anchor)/week);
  const [l,r,dy,top]=compact?[44,358,24,45]:[76,1244,55,82];
  const dx=(r-l)/Math.max(1,compact?Math.max(splitWeek,nWeeks-splitWeek-1):nWeeks-1);
  const row=day=>compact&&Date.parse(day)>=split?1:0;
  const pts=data.map(({day,val,price})=>({x:l+dx*(Math.floor((Date.parse(day)-anchor)/week)-row(day)*splitWeek),
    y:top+row(day)*174+dy*((new Date(day).getUTCDay()+6)%7),read:day+'   ·   '+usd(price)+'   ·   '+pct(val,2,{sign:true})+' vs. prior close'}));
  const rmax=Math.max(.01,...data.map(p=>Math.abs(p.val)));
  const art=html`${(compact?[top,top+174]:[top]).map(offset=>['Mon','Tue','Wed','Thu','Fri'].map((day,i)=>html`
    ${label(l-(compact?13:22),offset+i*dy+4,day,'end')}
    ${line(l-10,offset+i*dy,r+13,offset+i*dy,'var(--rule)',1,'mk-dotline')}`))}
    ${pts.map(({x,y},i)=>{
      const {day,val}=data[i],radius=(compact?1.7:3)+(compact?3.3:6.4)*Math.sqrt(Math.abs(val)/rmax);
      const mark=compact?18+row(day)*174:28;
      const begin=i===0||day.slice(0,7)!==data[i-1].day.slice(0,7);
      return html`${begin?html`${line(x-dx*.5,mark+7,x-dx*.5,mark+(compact?14:20),'var(--sub)')}${label(x-dx*.5,mark,compact?month(day).slice(0,3):month(day))}`:''}
      ${i===pts.length-1?dot(x,y,compact?8:17,ink,'mk-halo2'):''}
      ${val<0?html`<path d="${poly([coords(x,y-radius),coords(x+radius,y),coords(x,y+radius),coords(x-radius,y)])}Z" fill="${orn}"/>`:val===0?line(x-3.2,y,x+3.2,y,sub,2):dot(x,y,radius,blu)}`;
    })}`;
  const biggest=data.find(p=>Math.abs(p.val)===rmax);
  if(biggest)pts.at(-1).rest='Largest move: '+pct(biggest.val,2,{sign:true})+' on '+biggest.day+'   ·   '+data.length+' sessions';
  return {markup:field('history',compact?375:1280,compact?339:355,art,'Daily return calendar; blue circles for increases, orange diamonds for declines'),pts,data,mode:'xy'};
}

export function clock(d,compact=false) {
  const periods=completeMonths(d).slice(-12);
  if(periods.length!==12||periods.some((p,i)=>p.log.length<10 ||
    (i&&Date.parse(p.day)-Date.parse(periods[i-1].day)>38*86400000))) throw Error('A year of complete months is required.');
  const data=periods.map(p=>({day:p.day,val:100*Math.sqrt(p.log.reduce((a,v)=>a+v*v,0)/p.log.length*252)}));
  const max=Math.max(4,Math.ceil(Math.max(...data.map(p=>p.val))/4)*4);
  const center=[323,221],inner=66,outer=172;
  const point=(i,r)=>[center[0]+r*Math.sin((i+1)*Math.PI/6),center[1]-r*Math.cos((i+1)*Math.PI/6)];
  const radius=v=>inner+(outer-inner)*v/max;
  const pts=data.map(({day,val},i)=>{
    const [x,y]=point(i,radius(val));
    return {x,y,read:month(day)+'   ·   '+pct(val)+' annualized   ·   '+periods[i].log.length+' daily moves'};
  });
  const rings=[0,.25,.5,.75,1], tx=i=>665+i*49, ty=v=>338-245*v/max;
  const [dx,dy]=compact?[-559,416]:[0,0];
  const art=html`<defs>
    <radialGradient id="mk-orbit"><stop stop-color="var(--blue)" stop-opacity=".14"/><stop offset=".82" stop-color="var(--blue)" stop-opacity=".015"/><stop offset="1" stop-color="var(--blue)" stop-opacity=".15"/></radialGradient>
    <linearGradient id="mk-wave"><stop stop-color="var(--blue)" stop-opacity=".55"/><stop offset="1" stop-color="var(--blue)" stop-opacity=".95"/></linearGradient>
    <linearGradient id="mk-wave-under" x2="0" y2="1"><stop stop-color="var(--blue)" stop-opacity=".15"/><stop offset="1" stop-color="var(--blue)" stop-opacity="0"/></linearGradient>
    </defs>
    <circle cx="${center[0]}" cy="${center[1]}" r="${outer}" fill="url(#mk-orbit)"/>
    ${rings.map(j=>html`<circle cx="${center[0]}" cy="${center[1]}" r="${radius(j*max)}" stroke="var(--rule)" stroke-width="1" fill="none"/>`)}
    ${Array.from({length:120},(_,i)=>line(...point(i/10,outer+3),...point(i/10,outer+(i%10?6:13)),i%10?'var(--rule)':sub))}
    ${pts.map((p,i)=>html`${line(...point(i,inner),...point(i,outer))}
      ${label(...point(i,outer+31),month(data[i].day).split(' ')[0],'middle',i===11?'mk-em':'')}`)}
    ${path(poly(pts.map(p=>coords(p.x,p.y))),'url(#mk-wave)',2)}
    ${pts.map(({x,y},i)=>i===11?glow(x,y):dot(x,y,4,sub,'mk-node'))}
    ${label(center[0],center[1]-7,'VOLATILITY','middle','mk-mini')}
    ${label(center[0],center[1]+15,max/4+'% / ring','middle','mk-em')}
    ${compact?'':line(577,48,577,390)}
    <g transform="translate(${dx} ${dy})">
    ${label(665,53,(month(data[0].day)+' TO '+month(data.at(-1).day)).toUpperCase(),'start','mk-mini')}
    ${rings.map(j=>html`${label(648,ty(max*j)+3,pct(max*j,1),'end')}${line(665,ty(max*j),1204,ty(max*j),'var(--rule)',1,'mk-dotline')}`)}
    <path d="${poly([...data.map(({val},i)=>coords(tx(i),ty(val))),coords(1204,338),coords(665,338)])}Z" fill="url(#mk-wave-under)"/>
    ${path(poly(data.map(({val},i)=>coords(tx(i),ty(val)))),'url(#mk-wave)',2)}
    ${data.map(({day,val},i)=>html`${i===11?glow(tx(i),ty(val)):dot(tx(i),ty(val),4,sub,'mk-node')}
        ${compact&&i%2===0?'':label(tx(i),366,month(day).split(' ')[0],'middle',i===11?'mk-em':'')}`)}</g>
  `;
  pts.at(-1).rest='Annualized root-mean-square of daily log returns   ·   '+data[0].day+' to '+data.at(-1).day;
  const extra=data.map(({val},i)=>({x:tx(i)+dx,y:ty(val)+dy}));
  pts.forEach((p,i)=>p.alternate=extra[i]);
  return {markup:field('history',compact?680:1280,compact?813:442,art,'Volatility clock, oldest month at one o’clock and most recent at twelve'),pts,data,mode:'xy'};
}

// The classic Scout service implicitly reads account balances. Its live route is
// deliberately not used here: a dated fund watchlist comes only from public bars.
const funds=['QQQ','QLD','SPY','IWM','DIA','MDY','IEF','SHY'];
export function publicCrossSection(envelopes) {
  if(envelopes.length!==funds.length)return null;
  const data=envelopes.map((e,i)=>validBars(e,funds[i]));
  if(data.some(d=>!d||d.close.length<200||d.as_of!==data[0].as_of||d.source!==data[0].source))return null;
  const rows=data.map(({sym,close:c})=>({symbol:sym,price:c.at(-1),
    above_200d:c.at(-1)>c.slice(-200).reduce((a,b)=>a+b,0)/200,
    dd_52w_pct:(c.at(-1)/Math.max(...c)-1)*100,
    chg_1d_pct:(c.at(-1)/c.at(-2)-1)*100}));
  return {...envelopes[0],offline:envelopes.some(e=>e.offline),stale:envelopes.some(e=>e.stale||e.data?.stale),data:{rows}};
}
function scout(env,compact) {
  const rows=env?.data?.rows;
  if(!env?.ok||!env.source||!dateOK(env.as_of)||!Array.isArray(rows)||rows.length<2||
     new Set(rows.map(r=>r.symbol)).size!==rows.length ||
     rows.some(r=>!funds.includes(r.symbol)||typeof r.above_200d!=='boolean'||!finite(r.price)||r.price<=0||
       !finite(r.chg_1d_pct)||!finite(r.dd_52w_pct)))throw Error('Unverified breadth.');
  const groups=[rows.filter(r=>r.above_200d),rows.filter(r=>!r.above_200d)];
  const ordered=groups.flatMap(g=>g.sort((a,b)=>b.chg_1d_pct-a.chg_1d_pct));
  const dots=[],cx=compact?[282,282]:[335,931];
  const art=html`<defs><radialGradient id="mk-orb-up"><stop stop-color="var(--blue)" stop-opacity=".13"/><stop offset="1" stop-color="var(--blue)" stop-opacity="0"/></radialGradient>
    <radialGradient id="mk-orb-down"><stop stop-color="var(--orange)" stop-opacity=".13"/><stop offset="1" stop-color="var(--orange)" stop-opacity="0"/></radialGradient></defs>
    ${compact?line(37,355,528,355,'var(--rule)',1,'mk-dash'):line(633,51,633,367,'var(--rule)',1,'mk-dash')}
    ${groups.map((slice,g)=>{
      const x=cx[g],cy=compact?174+g*358:187,tone=g?orn:blu;
      const nodes=slice.map((r,i)=>{
        const a=(i/slice.length)*Math.PI*2-Math.PI/2;
        const dx=x+195*Math.cos(a),dy=cy+107*Math.sin(a);
        const p={x:dx,y:dy,read:r.symbol+'   ·   '+usd(r.price)+'   ·   '+pct(r.chg_1d_pct,2,{sign:true})+' vs. prior close   ·   '+(g?'At or below':'Above')+' 200-day average'};
        dots.push(p);return p;
      });
      return html`<ellipse cx="${x}" cy="${cy}" rx="268" ry="194" fill="url(#mk-orb-${g?'down':'up'})"/>
      ${[.66,1,1.12].map(size=>html`<ellipse cx="${x}" cy="${cy}" rx="${size*195}" ry="${size*107}" stroke="${tone}" stroke-opacity=".25" stroke-dasharray="${size===1?'0':'2 5'}" fill="none"/>`)}
      ${nodes.map(p=>line(x,cy,p.x,p.y,'var(--rule)',1,'mk-dash'))}
      ${dot(x,cy,48,tone,'mk-halo')}${label(x,cy+5,slice.length,'middle','mk-count')}
      ${label(x,cy+(compact?37:26),compact?(g?'↓ At or below':'↑ Above'):(g?'≤ 200D':'↑ 200D'),'middle','mk-em')}
      ${nodes.map((p,i)=>html`${dot(p.x,p.y,17,tone,'mk-focus-ring')}${dot(p.x,p.y,6,tone,'mk-node')}
        ${label(p.x,p.y<cy?p.y-24:p.y+35,slice[i].symbol,'middle','mk-symbol')}`)}`;
    })}`;
  return {markup:html`<header class="mk-head"><div><div class="mk-kicker"><b>Scout</b> <i></i> Fund breadth</div>
    <h1>${groups[0].length} <span>of</span> ${rows.length}</h1>
    <p class="mk-label">Funds above their 200-day average</p></div>
    <div class="mk-controls"><p class="mk-note">ETF watchlist only · not S&amp;P 500 breadth</p>${provenance(env)}</div></header>
    <section class="mk-stage mk-main mk-wide">
      ${compact?html`<h2>200-day average</h2>`:html`<div class="mk-row"><h2 class="gain">↑ Above average</h2><h2 class="loss">↓ At or below average</h2></div>`}
      ${field('swarm',compact?564:1266,compact?721:372,art,'Funds grouped by 200-day moving average')}
      <div class="mk-row mk-foot"><span>Use ← → to compare funds within each group.</span>
        <button class="mk-link" data-go="chart"></button></div></section>
    <details class="mk-details"><summary>Compare all ${rows.length} funds</summary><div class="mk-table-wrap"><table>
      <caption>${env.source} · As of ${env.as_of}</caption>
      <thead><tr><th>Fund</th><th>Close</th><th>1 day</th><th>From 1Y high</th><th>200-day average</th></tr></thead>
      <tbody>${ordered.map(r=>html`<tr><th><button class="mk-link" data-go="chart" data-sym="${r.symbol}">${r.symbol} →</button></th>
        <td>${usd(r.price)}</td><td>${deltaPct(r.chg_1d_pct)}</td><td>${deltaPct(r.dd_52w_pct)}</td>
        <td>${r.above_200d?html`<span class="gain">↑ Above</span>`:html`<span class="loss">↓ At or below</span>`}</td></tr>`)}</tbody>
    </table></div></details>`,
    bind:root=>inspect(root,'swarm',dots,0,'xy',i=>{
      root.querySelectorAll('.mk-focus-ring').forEach((node,j)=>node.toggleAttribute('data-focus',i===j));
      const btn=root.querySelector('.mk-foot button');
      btn.dataset.sym=ordered[i].symbol;btn.textContent=ordered[i].symbol+' chart →';
    })};
}
