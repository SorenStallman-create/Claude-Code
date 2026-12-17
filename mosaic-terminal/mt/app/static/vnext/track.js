// Public, read-only benchmark comparison. No holdings, order or account routes.
// The explicit forward-record action is separate from calendar return comparisons.
import {html, num, pct} from '../util.js';
import {isReplay} from './data.js';
import {mountStudy,dateOK,deltaPct,barsPath,validBars,finite,field,inspect,coords,poly,path,dot,line,label,provenance,switcher} from './markets.js';

const compare=['SPY','QLD','DIA','IWM','MDY'];
const signed=x=>pct(x,2,{sign:true});
const points=x=>num(x,2,{sign:true})+' pp';
const controls=(state)=>html`
  ${switcher('fund',compare.map(s=>[s,s]),state.fund,'Fund compared to QQQ')}`;
export function annual(a,b) {
  if(a.as_of!==b.as_of||a.source!==b.source||a.dates.length!==b.dates.length||
      !a.dates.every((d,i)=>d===b.dates[i])) throw Error('Sources or dates differ.');
  const spans=[];
  let start=null;
  a.dates.forEach((d,i)=>{
    const y=d.slice(0,4);
    if(a.dates[i+1]?.slice(0,4)===y)return;
    if(start!==null && a.dates[start].slice(5,7)==='12' && Number(y)-Number(a.dates[start].slice(0,4))===1) {
      const ret=100*(a.close[i]/a.close[start]-1),base=100*(b.close[i]/b.close[start]-1);
      spans.push({from:a.dates[start],to:d,year:y,partial:d===a.as_of&&d.slice(5)!=='12-31',ret,base,gap:ret-base});
    }
    start=i;
  });
  if(!spans.length)throw Error('No aligned calendar spans.');
  return spans;
}
function annualMarker(theme,x,y,r,color,tone){
  if(theme==='absolute')return html`<rect class="tk-bead" x="${x-r}" y="${y-r}" width="${r*2}" height="${r*2}" fill="${color}"/>`;
  if(theme==='swiss')return html`<polygon class="tk-bead" points="${coords(x,y-r)} ${coords(x+r,y)} ${coords(x,y+r)} ${coords(x-r,y)}" fill="${color}"/>`;
  if(theme==='hud')return html`${dot(x,y,r,'var(--mk-pane)')}<circle class="tk-bead" cx="${x}" cy="${y}" r="${r}" fill="none" stroke="${color}" stroke-width="2"/>
    ${line(x-r-5,y,x+r+5,y,color,1.3)}${line(x,y-r-5,x,y+r+5,color,1.3)}${dot(x,y,4,color)}`;
  if(theme==='tape')return html`${dot(x,y,r,'var(--mk-pane)')}<circle class="tk-bead" cx="${x}" cy="${y}" r="${r}" fill="none" stroke="${color}" stroke-width="1.8"/>${dot(x,y,r*.58,color)}`;
  return html`${dot(x,y,r,'var(--mk-pane)')}${dot(x,y,r,'url(#tk-'+tone+')','tk-bead')}`;
}
function strip(rows,fund,compact,theme){
  const size=rows.length, width=compact?382:1280, height=compact?302:358;
  const span=Math.max(1,...rows.map(x=>Math.abs(x.gap))),peak=Math.max(.01,...rows.map(x=>Math.abs(x.ret)));
  const x=i=>size===1?width/2:compact?36+i*310/(size-1):135+i*1010/(size-1);
  const y=g=>compact?134-72*g/span:159-81*g/span;
  const dots=rows.map(({year,partial,ret,base,gap},i)=>({x:x(i),y:y(gap),read:
    year+(partial?' YTD':'')+'   ·   '+fund+' '+signed(ret)+'   ·   QQQ '+signed(base)+'   ·   Gap '+(theme==='amber'?(gap>0?'↑ ':gap<0?'↓ ':'= '):'')+points(gap)}));
  const art=html`<defs>
  ${['blue','orange','sub'].map(t=>html`<radialGradient id="tk-${t}" cx=".33" cy=".2" r=".87">
     <stop stop-color="var(--tk-light)" stop-opacity=".9"/><stop offset=".33" stop-color="var(--${t})"/>
     <stop offset="1" stop-color="var(--${t})" stop-opacity=".48"/></radialGradient>`)}
  </defs>
  ${line(compact?4:29,y(0),width-(compact?4:23),y(0),'var(--sub)',1.2,'mk-dash')}${compact?'':label(26,y(0)-10,'QQQ','start','mk-em')}
  ${rows.map((r,i)=>line(x(i),40,x(i),compact?242:299,'var(--rule)',1,'mk-dotline'))}
  ${size>1?path(poly(dots.map(d=>coords(d.x,d.y))),'var(--sub)',1.5):''}
  ${rows.map((r,i)=>{
    const tone=r.gap>0?'blue':r.gap<0?'orange':'sub',color='var(--'+tone+')';
    const radius=(compact?4:6)+(compact?10:21)*Math.sqrt(Math.abs(r.ret)/peak), xx=x(i),yy=y(r.gap), high=r.gap>=0;
    return html`<g class="tk-point" data-index="${i}">
      ${dot(xx,yy,radius+12,color,'tk-orbit')}${annualMarker(theme,xx,yy,radius,color,tone)}
      ${label(xx,yy+(high?-radius-11:radius+22),(r.gap>0?'↑ ':r.gap<0?'↓ ':'= ')+(compact?num(Math.abs(r.gap)):points(r.gap)),'middle','tk-diff tk-'+tone)}
      ${label(xx,compact?269:344,r.year+(!compact&&r.partial?' YTD':''),'middle','tk-year')}
      ${compact&&r.partial?label(xx,290,'YTD','middle','tk-year'):''} </g>`;
  })}`;
  return {markup:field('years',width,height,art,'Annual difference from QQQ in percentage points. Marker size shows absolute fund return'),dots};
}
function comparison(s,all){
  const [e,base]=all,a=validBars(e,s.fund),b=validBars(base,'QQQ');
  if(!a||!b)throw Error('Missing comparison.');
  const rows=annual(a,b),latest=rows.at(-1),plot=strip(rows,s.fund,s.compact,s.theme);
  const sign=latest.gap>0?'gain':latest.gap<0?'loss':'flat',verb=sign==='gain'?'ahead of':sign==='loss'?'behind':'level with';
  const source={...e,stale:e.stale||base.stale||a.stale||b.stale,offline:e.offline||base.offline};
  const markup=html`<header class="mk-head"><div><div class="mk-kicker"><b>${s.fund} vs. QQQ</b> <i></i> ${latest.year}${latest.partial?' year to date':''}</div>
    <h1><span class="${sign}">${latest.gap>0?'↑ ':latest.gap<0?'↓ ':'= '}${num(Math.abs(latest.gap))}</span> <small>pp</small></h1>
    <p class="mk-label">${s.fund} ${signed(latest.ret)} <i></i> QQQ ${signed(latest.base)} <i></i> ${verb} QQQ</p></div>
    <div class="mk-controls">${controls(s)}${provenance(source)}</div></header>
    <section class="mk-stage mk-main tk-strip">
      <div class="mk-row"><h2>Annual gap vs. QQQ</h2>
        <p class="mk-legend"><span>↑ Ahead</span><span class="loss">↓ Behind</span>${s.theme==='amber'?'':html`<span>Size: absolute ${s.fund} return</span>`}</p></div>
      ${plot.markup}
      <div class="mk-row mk-foot"><span>Price returns only. No dividends, fees or taxes. Gaps in percentage points.</span>
       <button class="mk-link" data-key="mode" data-set="forward">Forecast record →</button></div>
    </section>
    <details class="mk-details"><summary>Compare year by year</summary><div class="mk-table-wrap"><table>
      <caption>${source.source} · As of ${source.as_of} · Closing price to closing price</caption>
      <thead><tr><th>Period</th><th>Prior close</th><th>Ending close</th><th>${s.fund}</th><th>QQQ</th><th>Gap</th></tr></thead>
      <tbody>${rows.map(r=>html`<tr><th>${r.year}${r.partial?' YTD':''}</th><td>${r.from}</td><td>${r.to}</td>
        <td>${deltaPct(r.ret)}</td><td>${deltaPct(r.base)}</td>
        <td class="${r.gap>0?'gain':r.gap<0?'loss':'flat'}">${r.gap>0?'↑ ':r.gap<0?'↓ ':'= '}${points(r.gap)}</td></tr>`)}</tbody>
    </table></div></details>`;
  return {markup,bind:root=>inspect(root,'years',plot.dots,rows.length-1,'x',i=>{
    root.querySelectorAll('.tk-point').forEach((p,j)=>p.toggleAttribute('data-current',j===i));
  })};
}
export function forward(e){
  const d=e?.data;
  const n=d?.n_scored??d?.n_matured, issued=d?.n_issued??d?.n_logged;
  const dated=e?.ok&&typeof e.source==='string'&&e.source.trim()&&dateOK(e.as_of)&&e.as_of===d?.last_as_of&&
    Number.isInteger(n)&&n>=0&&Number.isInteger(issued)&&issued>=n;
  const enough=dated&&n>=Math.max(10,d.min_show||10)&&!d.too_early&&
    [d.hit50,d.hit90].every(h=>h&&h.n===n&&Number.isInteger(h.k)&&h.k>=0&&h.k<=n&&finite(h.pct)&&Math.abs(h.k/n*100-h.pct)<.051)&&
    d.hit50.k<=d.hit90.k;
  return {markup:html`<header class="mk-head"><div><div class="mk-kicker">Track <i></i> Logged forecasts</div>
    <h1>${dated?n+' scored':'No verified record'}</h1>
    ${dated?provenance(e,'Latest forecast date'):''}</div>
    <button class="mk-link" data-key="mode" data-set="funds">← Return to fund comparison</button></header>
    <section class="mk-stage mk-main">
    ${!dated?html`<p class="mk-note">${isReplay?'This price archive does not contain a forecast ledger. Historical model tests are not a live track record.':'No dated log is available to score. No figures shown.'}</p>`:
    html`<p class="mk-label">${n} of ${issued} logged forecasts have matured.</p>
    ${enough?html`<p class="mk-caution">Forecast windows may overlap. These observations are not independent.</p>
     <table><thead><tr><th>Target</th><th>Inside range</th><th>Actual coverage</th></tr></thead><tbody>
     ${[50,90].map(k=>html`<tr><th>${k}% price band</th><td>${d['hit'+k].k} / ${n}</td><td>${pct(d['hit'+k].pct,1)}</td></tr>`)}</tbody></table>`:
     html`<p class="mk-note">Not enough verified outcomes to report coverage.</p>`}`}
    </section>`};
}

export function mount(ctx) {
  const state={mode:'funds',fund:compare.includes(ctx.symbol)?ctx.symbol:'SPY'};
  return mountStudy(ctx,state,s=>s.mode==='forward'?(isReplay?[]:['/api/forward']):[barsPath(s.fund,'5y'),barsPath('QQQ','5y')],
    (s,replies)=>s.mode==='forward'?forward(replies[0]):comparison(s,replies));
}
