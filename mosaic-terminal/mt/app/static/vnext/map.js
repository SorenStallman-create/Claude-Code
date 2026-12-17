// Map is an instrument, not a globe screensaver. Prices, filing links and cartography
// are three disjoint datasets. Never use the approximate HQ seed to infer business links.
import {isReplay} from './data.js';
const MARKETS = ['QQQ','SPY','DIA','IWM','MDY','QLD','IEF','SHY'];
const validSym = s => typeof s === 'string' && /^[A-Z0-9.^=-]{1,12}$/.test(s);
const esc = s => String(s??'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = n => n.toLocaleString('en-US');
const date = d => new Date(d+'T12:00:00Z').toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
const sign = (n,d=2) => (n>0?'+':n<0?'−':'')+Math.abs(n).toFixed(d);
const path = s => '/api/bars?sym='+encodeURIComponent(s)+'&range=3mo';
const corr = n => Math.abs(n)>.9949 && Math.abs(n)<1 ? (n<0?'−':'+')+(Math.abs(n)>.99995?'≈1':Math.abs(n).toFixed(4)) : sign(n);
const pct = n => (n>0?'▲ ':n<0?'▼ ':'◆ ')+sign(n)+'%';
const tone = n => n>0?'plus':n<0?'minus':'';
const glyph = (x,y,r=4,cls='') => `<circle class="${cls}" cx="${x}" cy="${y}" r="${r}" />`;
const option = (value,text,sel) => `<option value="${esc(value)}" ${sel?'selected':''}>${esc(text)}</option>`;
const noRows = message => `<div class="mx-message"><span>◇</span><strong>${message}</strong></div>`;
const typeTitle=text=>Array.from(text).map((c,i)=>/[A-Za-z]/.test(c)?'<span class="mx-char" style="--i:'+i+'">'+c+'</span>':esc(c)).join('');
function shell(title,desc,tools,body,source,extra='') {
  return `<section class="mx ${extra}" aria-labelledby="mx-title">
    <header class="mx-head"><div><h1 id="mx-title">${typeTitle(title)}</h1><p>${desc}</p></div>
      <div class="mx-tools">${tools}</div></header>
    <div class="mx-body">${body}</div>
    <footer class="mx-foot">${source}</footer></section>`;
}
function inspect(scene,action) {
  scene.addEventListener('pointerover',e=>{const el=e.target.closest('[data-pick]');if(el&&!el.contains(e.relatedTarget))action(el.dataset.pick,false);});
  scene.addEventListener('focusin',e=>{const el=e.target.closest('[data-pick]');if(el)action(el.dataset.pick,false);});
  scene.addEventListener('click',e=>{const el=e.target.closest('[data-pick]');if(el)action(el.dataset.pick,true);});
  scene.addEventListener('keydown',e=>{
    const el=e.target.closest('[data-pick]');if(!el)return;
    if((e.key==='Enter'||e.key===' ')&&el.getAttribute('role')==='button'){e.preventDefault();action(el.dataset.pick,true);}
    else if(['ArrowRight','ArrowLeft','ArrowUp','ArrowDown'].includes(e.key)){
      const others=[...scene.querySelectorAll(el.tagName+'[data-pick]')], i=others.indexOf(el), dir=['ArrowRight','ArrowDown'].includes(e.key)?1:-1;
      if(i>=0){e.preventDefault();e.stopPropagation();others[(i+dir+others.length)%others.length].focus();}
    }
  });
}
// Restrict depth to entering a new scene or explicitly switching a company. Hover never moves a target.
function reveal(el,ctx) {
  if(ctx.reduced()||!el?.animate||ctx.signal.aborted)return;
  const theme=document.documentElement.dataset.theme;
  // The shell owns depth between routes; avoid stacking a second reveal on the same action.
  if(theme==='amber'||ctx.route!=='web'||!el.closest('.mx-web'))return;
  const defs={tape:['perspective(1200px) rotateY(-5deg)','left center',330],hud:['translateY(-5px)','50% 50%',260],
    absolute:['translateY(3px)','50% 50%',250],swiss:['translateX(-9px)','50% 50%',250],
    aurora:['perspective(1120px) rotateX(5deg) translateZ(-18px)','center bottom',370]};
  const [from,origin,duration]=defs[theme]||['perspective(1200px) rotateX(8deg) translateZ(-24px)','50% 80%',280];
  el.getAnimations().forEach(a=>a.cancel());
  const k=
    [{transform:from,transformOrigin:origin},{transform:'none',transformOrigin:origin}];
  const a=el.animate(k,{duration,easing:getComputedStyle(el).getPropertyValue('--ease').trim()||'ease-out'});
  const interrupt=()=>a.cancel();
  const observer=new MutationObserver(()=>{if(ctx.reduced())interrupt();});
  observer.observe(document.documentElement,{attributes:true,attributeFilter:['data-quiet']});
  el.addEventListener('pointerdown',interrupt,{once:true});
  ctx.signal.addEventListener('abort',interrupt,{once:true});
  function release(){observer.disconnect();el.removeEventListener('pointerdown',interrupt);ctx.signal.removeEventListener('abort',interrupt);}
  a.finished.then(release,release);
}
function basket(symbol) {
  if(isReplay)return {list:MARKETS,watch:[],extra:0};
  let watch=[];
  try {const w=JSON.parse(localStorage.getItem('mosaic.watch')); if(Array.isArray(w))watch=[...new Set(w.filter(validSym))];} catch {}
  const list=[...new Set([validSym(symbol)?symbol:'QQQ','QQQ',...watch,...MARKETS])].slice(0,10);
  return {list,watch,extra:watch.filter(s=>!list.includes(s)).length};
}
function parseBars(env,sym) {
  const b=env?.data, n=b?.dates?.length;
  if(!env?.ok||!b||b.sym!==sym||!Array.isArray(b.dates)||!Array.isArray(b.close)||n!==b.close.length||n<2||
    b.as_of!==b.dates[n-1]||!b.source||!!env.fixture!==isReplay||
    b.close.some(c=>!Number.isFinite(c)||c<=0)||b.dates.some((d,i)=>!(/^\d{4}-\d\d-\d\d$/.test(d))||d<=b.dates[i-1]||
      !Number.isFinite(Date.parse(d))||new Date(d).toISOString().slice(0,10)!==d))return null;
  const ret=new Map();
  for(let i=1;i<n;i++)ret.set(b.dates[i-1]+'/'+b.dates[i],b.close[i]/b.close[i-1]-1);
  return {sym,ret,asOf:b.as_of,source:b.source,stale:!!(env.stale||env.offline||b.stale),cached:!!env.cachedAt,day:100*(b.close[n-1]/b.close[n-2]-1)};
}
// Match both ends of every daily return. Missing exchange sessions are never filled or
// compared to a different interval, and a constant series has no correlation.
export function pair(a,b,window) {
  if(!a||!b||a.asOf!==b.asOf)return null;
  const keys=[...a.ret.keys()].filter(d=>b.ret.has(d)).slice(-window);
  if(keys.length!==window||keys.at(-1).slice(-10)!==a.asOf)return null;
  let x=0,y=0,sxx=0,syy=0,sxy=0;
  for(const key of keys){x+=a.ret.get(key);y+=b.ret.get(key);}
  x/=window; y/=window;
  for(const key of keys){const u=a.ret.get(key)-x,v=b.ret.get(key)-y;sxx+=u*u;syy+=v*v;sxy+=u*v;}
  if(sxx<1e-20||syy<1e-20)return null;
  return Math.max(-1,Math.min(1,sxy/Math.sqrt(sxx*syy)));
}
function readBasket(ctx,render){
  const bag=basket(ctx.symbol);
  let epoch=0;
  const run=(force=false)=>{
    const mark=++epoch,old=bag.list.map(s=>parseBars(ctx.peek(path(s)),s));
    if(!force&&old.some(Boolean))render(old,bag,false);
    Promise.all(bag.list.map(s=>ctx.api(path(s),{force}).then(env=>parseBars(env,s)).catch(()=>null)))
      .then(rows=>{if(ctx.signal.aborted||mark!==epoch)return;
        const values=rows.map((r,i)=>r||(old[i]?{...old[i],stale:true}:null));
        render(values,bag,true);
      });
  };
  run();
  if(!isReplay){
    const timer=setInterval(()=>{if(!document.hidden)run(true);},90000);
    ctx.signal.addEventListener('abort',()=>clearInterval(timer),{once:true});
  }
}
function nodes(bag,focus,window) {
  const left=bag.find(n=>n.sym===focus);
  if(!left)return [];
  return bag.filter(n=>n!==left).map(n=>({...n,r:pair(left,n,window)}))
    .filter(n=>n.r!=null).sort((a,b)=>Math.abs(b.r)-Math.abs(a.r));
}
function starSVG(center,list,squeeze) {
  const cx=420,cy=240, width=840,height=480;
  const ds=list.map((d,i)=>{
    const angle=(-.83+i*(Math.PI*2/list.length)),dist=(1-.12*Math.abs(d.r))*(squeeze ? .86 : 1);
    return {...d,x:Math.round(cx+335*dist*Math.cos(angle)),y:Math.round(cy+205*dist*Math.sin(angle))};
  });
  const cross=ds.flatMap((a,i)=>ds.slice(i+1).map(b=>{
    const r=pair(a,b,center.window);if(r===null||Math.abs(r)<.3)return '';
    return `<path class="mx-aux" d="M${a.x} ${a.y}L${b.x} ${b.y}" stroke-width="${.35+1.25*Math.abs(r)}" ${r<0?'stroke-dasharray="4 5"':''}/>`;
  })).join('');
  return `<svg class="mx-star" viewBox="0 0 ${width} ${height}" aria-label="Line width shows absolute correlation with ${center.sym}. Dashed lines are negative." role="group">
    <defs><radialGradient id="mx-hot"><stop offset="0%" stop-color="var(--blue)" stop-opacity=".21"/><stop offset="100%" stop-color="var(--blue)" stop-opacity="0"/></radialGradient></defs>
    <g class="mx-grid"><path d="M32 240 H808 M420 14 V466" stroke-dasharray="1 7"/>
      <ellipse cx="420" cy="240" rx="338" ry="204" stroke-dasharray="2 8"/>
      <ellipse cx="420" cy="240" rx="221" ry="134" stroke-dasharray="3 10"/>
      <ellipse cx="420" cy="240" rx="108" ry="64" stroke-dasharray="2 9"/></g>
    ${cross}
    ${ds.map(d=>`<path class="mx-arm" data-arm="${d.sym}" d="M420 240 L${d.x} ${d.y}" stroke-width="${1+3.5*Math.abs(d.r)}" ${d.r<0?'stroke-dasharray="6 6"':''}/>`).join('')}
    ${ds.map(d=>`<g class="mx-point" role="button" tabindex="0" aria-label="${d.sym}, correlation ${corr(d.r)}. Activate to center." data-pick="${d.sym}" transform="translate(${d.x} ${d.y})">
      <title>${d.sym} · ${pct(d.day)} · ${date(d.asOf)}</title>${glyph(0,0,35,'mx-halo') + glyph(0,0,13,'mx-ring') + glyph(0,0,6,'mx-seed')}
      <text y="${d.y<cy?-23:31}" text-anchor="middle">${d.sym}</text></g>`).join('')}
    <g transform="translate(420 240)" class="mx-sun">${glyph(0,0,94,'mx-halo')+glyph(0,0,53,'mx-ring')+glyph(0,0,43,'mx-disc')}
      <text y="6" text-anchor="middle">${center.sym}</text></g></svg>`;
}
function constellation(ctx) {
  const {container:v}=ctx;
  let focus=validSym(ctx.symbol)?ctx.symbol:'QQQ',window=60,hot='SPY',last,first=true,stamp='';
  v.innerHTML=shell('Constellation','Daily returns · watchlist and market references','',noRows('Checking matching price histories…'),'Waiting for dated sources.','mx-const');
  function draw(rows,bag,finished) {
    const clean=rows.filter(Boolean); last=[rows,bag,finished];
    if(clean.length<2&&!finished)return;
    if(!clean.some(r=>r.sym===focus))focus=clean[0]?.sym||'QQQ';
    const f=clean.find(r=>r.sym===focus),peers=nodes(clean,focus,window);
    const updated=JSON.stringify([focus,window,rows.map(r=>r&&[r.sym,r.asOf,r.stale,r.day,r.source,[...r.ret.values()]])]);
    if(stamp===updated)return;stamp=updated;
    const down=clean.find(r=>r.sym==='QQQ'), squeezed=down?.asOf===f?.asOf&&down?.day<=-2;
    const crew=bag.watch.filter(s=>clean.some(r=>r.sym===s));
    const intro=isReplay?'Historical prices · market references only':crew.length?'Watchlist + market references':'Market references · no personal holdings';
    const tools=`<label>Focus <select class="mx-focus" aria-label="Center symbol">${(clean.length?clean:bag.list.map(sym=>({sym}))).map(d=>option(d.sym,d.sym,d.sym===focus)).join('')}</select></label>
      <div class="mx-seg" role="group" aria-label="Daily return pairs">${[20,60].map(n=>`<button data-win="${n}" aria-pressed="${window===n}">${n}D</button>`).join('')}</div>`;
    const absent=bag.list.filter(s=>s!==focus&&!peers.some(d=>d.sym===s));
    const sources=[...new Set([f,...peers].filter(Boolean).map(d=>d.source))];
    const status=[f,...peers].some(r=>r?.stale)?'! Stale snapshot · ':'';
    const source=f?`${status}${esc(sources.join(' / '))} · ${date(f.asOf)} · ${window} matching daily returns · ${isReplay?'archived prices, not live':'prices may be delayed'}`:'No dated series received.';
    const detail=`<details><summary>Method & coverage</summary><p>Pearson correlation of matching close-to-close returns. Thicker lines mean stronger co-movement. The orbit tightens when QQQ falls at least 2% in one day; the values do not change with the layout.</p>
      <p>${crew.length?'Watchlist: '+crew.join(', ')+'. ':''}Reference funds: ${clean.filter(r=>!crew.includes(r.sym)).map(r=>r.sym).join(', ')||'none'}.
      ${absent.length?'Missing, flat or mismatched: '+absent.join(', ')+'.':''}${bag.extra?' '+bag.extra+' more watchlist names not shown; use search to focus them.':''}</p></details>`;
    const body=!peers.length?noRows('No matching histories for '+focus+'. Try another symbol or window.'):`
      <div class="mx-plot"><div class="mx-plot-key"><span class="mx-tag">${squeezed?'▼ Selloff · contracted':'Return correlations'}</span><span>━ Same direction　┈ Opposite</span></div>
        <div class="mx-scene">${starSVG({...f,window},peers,squeezed)}</div>
        <div class="mx-instruct">Hover to inspect · Select a star to recenter</div></div>
      <aside class="mx-lens"><div class="mx-reading" aria-live="polite"></div>
        <div class="mx-list">${peers.map(d=>`<button data-pick="${d.sym}" title="Center on ${d.sym}"><b>${d.sym}</b><i style="--fill:${Math.abs(d.r)*100}%"></i><span>${corr(d.r)}</span></button>`).join('')}</div></aside>`;
    const active=document.activeElement,restore=v.contains(active)?active?.getAttribute('data-win')||active?.dataset?.pick||active?.classList?.contains('mx-focus')&&'select':null;
    v.innerHTML=shell('Constellation',intro,tools,body,source+detail,'mx-const');
    const stage=v.querySelector('.mx');
    stage.dataset.ready='true';
    v.querySelector('.mx-focus').onchange=e=>{focus=e.target.value;hot=null;draw(...last);};
    v.querySelectorAll('[data-win]').forEach(b=>b.onclick=()=>{window=+b.dataset.win;draw(...last);});
    function choose(s,commit) {
      if(commit){focus=s;hot=null;draw(...last);return;}
      const d=peers.find(p=>p.sym===s)||peers[0];if(!d)return;
      hot=d.sym;
      stage.querySelectorAll('[data-pick],[data-arm]').forEach(el=>el.classList.toggle('mx-active',(el.dataset.pick||el.dataset.arm)===hot));
      stage.querySelector('.mx-reading').innerHTML=`<span class="mx-tag">${focus} × ${hot}</span><strong class="${tone(d.r)}">${corr(d.r)}</strong><p>${d.r===0?'No linear relationship':d.r<0?'Opposite':'Same'}${d.r===0?'':' direction on average'}</p>`;
    }
    inspect(stage.querySelector('.mx-body'),choose);choose(hot,false);
    if(restore){const target=[...v.querySelectorAll('[data-win]')].find(el=>el.dataset.win===restore)||v.querySelector('select');target?.focus({preventScroll:true});}
    if(first&&peers.length){reveal(v.querySelector('.mx-scene'),ctx);first=false;}
  }
  readBasket(ctx,draw);
}

// Each record identifies an issuer document and date. A filing supplies evidence
// for a historical relationship, never its contract size, current status or strength.
const sources={
  n:['NVIDIA 10-K · fiscal year ended','2026-01-25','https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm'],
  a:['Apple Newsroom','2026-10-20','https://www.apple.com/newsroom/2026/10/apple-announces-american-manufacturing-program-partners-for-latest-iphone-lineup/'],
  d:['AMD 10-K · fiscal year ended','2025-12-27','https://www.sec.gov/Archives/edgar/data/2488/000000248826000018/amd-20251227.htm'],
  m:['NVIDIA Newsroom','2026-02-17','https://nvidianews.nvidia.com/news/meta-builds-ai-infrastructure-with-nvidia']
};
// These issuer disclosures complement, but do not duplicate, the SEC feed.
// The rest come from /api/globe/links. Exclude peers, extracted false positives,
// names without a direction, and sentences that have changed since human-readable review.
const additions=[
  ['FN','NVDA','Contract manufacturing','n'],
  ['NVDA','META','Networking equipment · documented use, not a direct purchase claim','m'],
  ['TSM','AAPL','Device chips','a'],['GLW','AAPL','Specialty glass','a'],['AVGO','AAPL','Radio-frequency parts','a'],
  ['TSM','AMD','Processor wafers','d'],['GFS','AMD','Processor wafers','d'],['SSNLF','AMD','Programmable logic','d'],['UMC','AMD','Programmable logic','d']
];
// Compact change detector, not an authentication mechanism. The public SEC
// URL, filing date and filer are also checked against the disclosure register.
const fingerprint=s=>{let h=2166136261;for(let i=0;i<s.length;i++)h=Math.imul(h^s.charCodeAt(i),16777619);return (h>>>0).toString(16);};
const reviewed=new Map([
  ['0700.HK>PDD', ['c70a12b8', 'Digital services']],
  ['AVGO>ANET', ['5019554c', 'Components']],
  ['UPS>AMZN', ['9cd5ca0a', 'Delivery services']],
  ['INTC>FTNT', ['c9ce3bdb', 'Processors and networking']],
  ['HWM>GE', ['bb0a82fa', 'Aerospace components']],
  ['ETN>PCAR', ['456ca82f', 'Transmissions']],
  ['PEP>ABEV', ['c1c4c433', 'Beverage concentrate']],
  ['FSLR>NEE', ['4011c4d', 'Solar modules']],
  ['EMBJ>AAL', ['5f4a2ac', 'Commercial aircraft']],
  ['6752.T>TSLA', ['607b76e8', 'Supplier named by Tesla']],
  ['PG>WMT', ['6ba2bc88', 'Retail sales']],
  ['PEP>WMT', ['db8d95b', 'Retail sales']],
  ['CL>WMT', ['8ae4f710', 'Retail sales']],
  ['KDP>WMT', ['c7d6c0a2', 'Retail sales']],
  ['KMB>WMT', ['9b8087e1', 'Retail sales']],
  ['KHC>WMT', ['6afe5f30', 'Retail sales']],
  ['GIS>WMT', ['4b96305e', 'Retail sales']],
  ['TSN>WMT', ['dc649cf0', 'Retail sales']],
  ['HRL>WMT', ['df9d09ee', 'Retail sales']],
  ['MRK>MCK', ['7abf14c2', 'Wholesale customer']],
  ['MRK>CAH', ['b12508db', 'Wholesale customer']],
  ['AMGN>MCK', ['fa0a4e', 'Wholesale distribution']],
  ['AMGN>CAH', ['f10c1427', 'Wholesale distribution']],
  ['MCK>CVS', ['a1626f91', 'Distribution customer']],
  ['CAH>CVS', ['979c6f50', 'Distribution customer']],
  ['AMT>TMUS', ['25497f00', 'Tower leases']],
  ['AMT>T', ['763f493', 'Tower leases']],
  ['CCI>TMUS', ['c14ed174', 'Tower leases']],
  ['CCI>T', ['42180d91', 'Tower leases']],
  ['CCI>VZ', ['175d7559', 'Tower leases']],
  ['AVGO>FTNT', ['6a816574', 'Networking chips']],
  ['MRVL>FTNT', ['abc5c444', 'Networking chips']],
  ['QCOM>FTNT', ['c0d8cb61', 'Networking chips']],
  ['MU>FTNT', ['9108640b', 'Memory devices']],
  ['SSNLF>FTNT', ['fa3b29fd', 'Memory devices']],
  ['WDC>FTNT', ['295c263', 'Memory devices']],
  ['ERIC-B.ST>AMX', ['153a0529', 'Telecom equipment']],
  ['NOKIA>AMX', ['2514c0cc', 'Telecom equipment']],
  ['CMI>PCAR', ['5fd2afd', 'Vehicle engines']],
  ['CMI>STLAP.PA', ['2bbc2470', 'Vehicle engines']],
  ['TTWO>AAPL', ['585c8de2', 'Game sales']],
  ['TTWO>GOOGL', ['c238dece', 'Game sales']],
  ['TTWO>MSFT', ['32eecdda', 'Game sales']],
  ['BA>UAL', ['214a703', 'Aircraft purchase commitments']],
  ['AIR.PA>UAL', ['7493dbd7', 'Aircraft purchase commitments']],
  ['AIR.PA>LTM', ['b36b664f', 'Aircraft']],
  ['BA>LTM', ['75aeadbb', 'Aircraft']],
  ['GLOB>DIS', ['c15d8e', 'Technology services']],
  ['GLOB>GOOGL', ['83b37284', 'Technology services']],
  ['TSM>NVDA', ['aa3dcac3', 'Semiconductor wafers']],
  ['SSNLF>NVDA', ['a817fd9', 'Semiconductor wafers']],
  ['HYNIX>NVDA', ['5889c955', 'Memory chips']],
  ['MU>NVDA', ['63da8de7', 'Memory chips']],
  ['FOXC>NVDA', ['bb12d843', 'Contract manufacturing']],
  ['3231.TW>NVDA', ['2de5f14b', 'Contract manufacturing']],
  ['TSM>AVGO', ['7a57b1d5', 'Foundry services']],
  ['TSM>QCOM', ['5dcbe92f', 'Foundry services']],
  ['TSM>ADI', ['5e7fbd00', 'Foundry services']],
  ['QCOM>AAPL', ['8050777d', 'Customer revenue']],
  ['QCOM>SSNLF', ['a398a053', 'Customer revenue']],
  ['NXPI>AAPL', ['599d5003', 'End customer · may be indirect']],
  ['NXPI>6902.T', ['9328083e', 'End customer · may be indirect']],
  ['NXPI>SSNLF', ['9bec7f3b', 'End customer · may be indirect']],
  ['LRCX>MU', ['b98454d8', 'Chipmaking equipment']],
  ['LRCX>SSNLF', ['7c177d88', 'Chipmaking equipment']],
  ['LRCX>HYNIX', ['9cebb374', 'Chipmaking equipment']],
  ['LRCX>TSM', ['5c51ba4e', 'Chipmaking equipment']]
]);
export function catalog(data,companies){
  const links=[],used=new Set(),evidence={...sources};
  for(const row of (Array.isArray(data?.supply)?data.supply:[])){
    if(!row||row.t!=='s'||row.verified===false||!Array.isArray(row.disclosed_by))continue;
    const {a,b,src,url,q,conf}=row, filer=row.disclosed_by[0],key=a+'>'+b,meta=data.filings?.[filer];
    const entry=reviewed.get(key);
    if(!entry||used.has(key)||!meta||meta.s!=='ok'||![a,b].includes(filer)||!validSym(a)||!validSym(b)
      ||typeof url!=='string'||!/^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/\d+\/\d+\/[\w.-]+\.htm$/.test(url)
      ||url!==meta.u||src!==meta.f+' filed '+meta.d||!q||!['high','list'].includes(conf)
      ||entry[0]!==fingerprint([a,b,src,url,filer,conf,q].join('|')))continue;
    used.add(key);
    evidence[key]=[filer+' '+meta.f+' · filed',meta.d,url,conf==='list'?'Named in list':'Filing evidence',filer];
    links.push([a,b,entry[1],key]);
  }
  const supplied=links.length;
  for(const edge of additions)if(!used.has(edge[0]+'>'+edge[1]))links.push(edge);
  const known=new Map(companies.map(c=>[c.sym,c.name]));
  const short={NVDA:'NVIDIA',TSM:'TSMC',AAPL:'Apple',AMD:'AMD',SSNLF:'Samsung',HYNIX:'SK hynix',FOXC:'Hon Hai',FN:'Fabrinet',
    GFS:'GlobalFoundries',GLW:'Corning',META:'Meta',NXPI:'NXP',TTWO:'Take-Two',QCOM:'Qualcomm',WDC:'W. Digital',AVGO:'Broadcom',
    '6752.T':'Panasonic',ANET:'Arista',KDP:'Dr Pepper',PG:'P&G',CL:'Colgate',GLOB:'Globant'};
  const keys=[...new Set(links.flatMap(d=>[d[0],d[1]]))];
  const names=Object.fromEntries(keys.map(s=>[s,short[s]||known.get(s)||s]));
  const label=s=>names[s].length>11?s:names[s];
  return {links,names,label,evidence,supplied,built:data?.built};
}
let lastCatalog,expires=0;
function supply(ctx){
  const v=ctx.container;
  if(lastCatalog&&expires>Date.now()){paintSupply(ctx,lastCatalog);return;}
  v.innerHTML=shell('Supply web','Company disclosures · not a complete supply chain','',noRows('Checking the disclosure register…'),'Mosaic · issuer disclosures');
  Promise.all([ctx.api('/api/globe/links').catch(()=>null),import('../globe-data.js').catch(()=>null)]).then(([env,m])=>{
    if(ctx.signal.aborted)return;
    const graph=catalog(env?.stale||env?.offline||env?.data?.stale?null:env?.data,m?.COMPANIES||[]);
    if(graph.supplied&&m){lastCatalog=graph;expires=Date.now()+3600000;}
    paintSupply(ctx,graph);
  });
}
function paintSupply(ctx,graph){
  const {links,names,label,evidence,supplied,built}=graph;
  const v=ctx.container;
  let center=Object.hasOwn(names,ctx.symbol)?ctx.symbol:'NVDA';
  const companyLink=(s,selected)=>option(s,names[s]+' · '+s,s===selected);
  function draw(restore=false){
    const incoming=links.filter(e=>e[1]===center),outgoing=links.filter(e=>e[0]===center), rows=[...incoming,...outgoing];
    const main={x:422,y:243};
    const positions=rows.map((e,i)=>{
      const left=e[1]===center,side=left?incoming:outgoing,j=side.indexOf(e),n=side.length;
      const t=n===1?0:(j/(n-1)-.5)*Math.min(2.24,.55*(n-1));
      return {s:left?e[0]:e[1],edge:e,left,x:main.x+(left?-1:1)*Math.round(174+54*Math.cos(t)),y:243+Math.round(212*Math.sin(t))};
    });
    const half=(left,label)=>`<span>${label} · ${left?incoming.length:outgoing.length}</span>`;
    const arms=positions.map(({x,y,s,left})=>{
      const [x1,y1,x2,y2]=left?[x,y,422,243]:[422,243,x,y];
      const dx=(x2-x1)*.46;
      return `<path class="mx-arm" data-arm="${s}" d="M${x1} ${y1}C${x1+dx} ${y1} ${x2-dx} ${y2} ${x2} ${y2}"/>
        <path class="mx-arrow" data-arm="${s}" d="M${(x1+x2)/2-4} ${(y1+y2)/2-5}l6 5 -6 5" transform="rotate(${Math.atan2(y2-y1,(x2-x1)*.54)*180/Math.PI} ${(x1+x2)/2} ${(y1+y2)/2})"/>`;
    }).join('');
    const dots=positions.map(({x,y,s,left},i)=>`<g class="mx-point mx-wave" style="--step:${i}" transform="translate(${x} ${y})" data-pick="${s}" role="button" tabindex="0" aria-label="Focus ${esc(names[s])}">
        ${glyph(0,0,26,'mx-halo')+glyph(0,0,12,'mx-ring')+glyph(0,0,6,'mx-seed')}
        <text x="${left?-22:22}" y="6" text-anchor="${left?'end':'start'}">${esc(label(s))}</text></g>`).join('');
    const register=supplied?`SEC filings · ${supplied} reviewed links · register ${date(built)}`:'SEC catalog unavailable · issuer sources only';
    const urlList=`<span>${register} · additional issuer disclosures dated on selection</span>`;
    v.innerHTML=shell('Supply web','Company disclosures · not a complete supply chain',
      `<label>Company <select class="mx-focus" aria-label="Focus company">${Object.keys(names).sort((a,b)=>names[a].localeCompare(names[b])).map(s=>companyLink(s,center)).join('')}</select></label>`,
      `<div class="mx-plot"><div class="mx-plot-key">${half(true,'Suppliers')}<span class="mx-tag">Supply direction →</span>${half(false,'Recipients')}</div>
        <div class="mx-scene"><svg class="mx-star" viewBox="0 0 844 486" role="group" aria-label="Suppliers into ${esc(names[center])} and recipients">
          <g class="mx-grid"><circle cx="422" cy="243" r="169" stroke-dasharray="2 7"/><circle cx="422" cy="243" r="104" stroke-dasharray="1 5"/></g>
          ${arms}${dots}<g class="mx-sun" transform="translate(422 243)">${glyph(0,0,55,'mx-ring')+glyph(0,0,44,'mx-disc')}<text y="6" text-anchor="middle">${center.length>6?esc(label(center).slice(0,7)):center}</text></g>
          ${incoming.length?'':'<text x="150" y="248" class="mx-absent" text-anchor="middle">No suppliers in this set</text>'}
          ${outgoing.length?'':'<text x="683" y="248" class="mx-absent" text-anchor="middle">No customers in this set</text>'}</svg></div>
        <div class="mx-instruct">Hover for evidence · Select to explore <button class="mx-view" data-globe>View on globe →</button></div></div>
      <aside class="mx-lens"><div class="mx-reading" aria-live="polite"></div><div class="mx-list">${positions.map(d=>`<button data-pick="${d.s}"><b>${d.left?'← ':'→ '}${esc(label(d.s))}</b><span>${d.left?'Supplier':d.s==='META'?'User':'Customer'}</span></button>`).join('')}</div></aside>`,
      urlList,'mx-web');
    const scene=v.querySelector('.mx-body');
    v.querySelector('.mx').dataset.ready='true';
    const go=s=>{center=s;draw(true);};
    const sel=v.querySelector('.mx-focus');
    sel.onchange=()=>go(sel.value);
    const jump=v.querySelector("[data-globe]");jump.hidden=["FN","UMC"].includes(center);jump.onclick=()=>ctx.go("graphs",center);
    function choose(s,commit) {
      if(commit)return go(s);
      const {edge}=positions.find(d=>d.s===s),[a,b,role,key]=edge,[title,when,url,kind,filer]=evidence[key];
      scene.querySelectorAll('[data-arm],[data-pick]').forEach(el=>el.classList.toggle('mx-active',(el.dataset.arm||el.dataset.pick)===s));
      scene.querySelector('.mx-reading').innerHTML=`<span class="mx-tag">${kind?((filer===center?'Disclosed':'Derived')+' · '+(kind==='Named in list'?'list':'filing')):'Issuer disclosure'}</span><h2>${esc(label(a))} → ${esc(label(b))}</h2>
        <p>${role}</p><a href="${url}" target="_blank" rel="noopener noreferrer">${esc(title)} ${date(when)} →</a>`;
    }
    inspect(scene,choose);choose(positions[0].s,false);if(restore)reveal(v.querySelector('.mx-scene'),ctx);
    if(restore)sel.focus({preventScroll:true});
  }
  draw();
}
function flow(ctx) {
  const {container:v}=ctx;
  v.innerHTML=shell('Data flow','Each step needs dated prices.','',noRows('Inspecting the price feeds…'),'Waiting for price sources.');
  function draw(rows,bag,done){
    if(!done&&!rows.some(Boolean))return;
    const ok=rows.filter(Boolean),focus=ok.find(x=>x.sym===ctx.symbol)||ok[0];
    const links=focus?nodes(ok,focus.sym,60):[];
    const x1=152,x2=411,x3=682,cy=236;
    const each=bag.list.map((s,i)=>({s,r:rows[i],y:40+392*i/(bag.list.length-1)}));
    const connected=r=>!!(r&&links.length&&(r===focus||links.some(x=>x.sym===r.sym)));
    const svg=each.map(({s,r,y})=>`<g class="mx-path ${!r||r.stale?'mx-warn':''}" role="button" aria-label="${s} input, ${!r?'unavailable':r.stale?'stale':isReplay?'archive':'available'}" tabindex="0" data-pick="${s}">
      ${r?`<path class="mx-arm" d="M${x1} ${y} C320 ${y} 250 ${cy} ${x2} ${cy}" ${connected(r)?'':'stroke-dasharray="4 6"'}/>`:''}
      <text x="126" y="${y+5}" text-anchor="end">${!r||r.stale?'! ':''}${s}</text>${glyph(x1,y,7,'mx-seed')+glyph(x1,y,15,'mx-ring')}</g>`).join('');
    const newRows=ok.filter(d=>!d.stale&&!d.cached&&!isReplay);
    const dates=[...new Set(ok.map(r=>r.asOf))].sort();
    const status=!links.length?'No pairs':ok.some(r=>r.stale)?'Stale':isReplay?'Archive':'Matched';
    v.innerHTML=shell('Data flow','The inputs behind this constellation · no position or order data',
      `<button class="mx-action">See constellation →</button>`,
      `<div class="mx-plot"><div class="mx-plot-key"><span>Daily prices</span><span>Matching dates</span><span>Correlation</span></div>
        <div class="mx-scene"><svg class="mx-star" viewBox="0 0 840 472" role="group" aria-label="Price series matched before correlation">${svg}
          <path class="mx-arm" d="M411 236 H682" ${links.length?'':'stroke-dasharray="5 8"'}/>
          <g class="mx-sun">${glyph(x2,cy,46,'mx-disc')+glyph(x3,cy,46,'mx-disc')}
            <text x="411" y="242" text-anchor="middle">${links.length} pairs</text><text x="682" y="242" text-anchor="middle">${status}</text></g></svg></div>
        <div class="mx-instruct">Solid: in chart · Dashed: unmatched · ! Stale or missing</div></div>
        <aside class="mx-lens"><div class="mx-reading" aria-live="polite"></div><div class="mx-list">${each.map(({s,r})=>`<button data-pick="${s}"><b>${s}</b><span class="${!r||r.stale?'minus':''}">${!r?'! Missing':r.stale?'! Stale':connected(r)?'✓ Matched':'Not matched'}</span></button>`).join('')}</div></aside>`,
      ok.length?`${esc([...new Set(ok.map(r=>r.source))].join(' / '))} · ${dates.map(date).join(' · ')} · 60 matching daily returns · ${isReplay?'archive only':'may be delayed'}`:'No dated prices available.','mx-flow');
    const body=v.querySelector('.mx-body');v.querySelector('.mx').dataset.ready='true';
    v.querySelector('.mx-action').onclick=()=>ctx.go('globe',focus?.sym||'QQQ');
    function choose(s){
      const r=each.find(x=>x.s===s).r;
      body.querySelectorAll('[data-pick]').forEach(el=>el.classList.toggle('mx-active',el.dataset.pick===s));
      body.querySelector('.mx-reading').innerHTML=`<span class="mx-tag">Input audit</span><h2>${s}</h2><p>${r?esc(r.source)+' · '+date(r.asOf):'No dated input. No calculation.'}</p><p>${r?(r.stale?'! Cached copy, not current.':isReplay?'Historical replay, not live.':r.cached?'Served from cache.':'Provider response, may be delayed.') :''}</p>`;
    }
    inspect(body,choose);choose(focus?.sym||bag.list[0]);if(newRows.length)reveal(body.querySelector('.mx-scene'),ctx);
  }
  readBasket(ctx,draw);
}

// A true orthographic projection, with the selected disclosure framed on its near side.
// Rotation is preprojected into a bounded 5×4 filmstrip once per focus, never a render loop.
// Only transform and opacity change during playback. The last frame is vector-sharp at device DPR.
const DEG=Math.PI/180;
const arcDelta=x=>((x+540)%360+360)%360-180;
function vector([lat,lon]){
  return [Math.cos(lat*DEG)*Math.cos(lon*DEG),Math.cos(lat*DEG)*Math.sin(lon*DEG),Math.sin(lat*DEG)];
}
const position=c=>vector([c.lat,c.lon]);
function sphereScene(cities,company,graph,via){
  const edges=graph.links.filter(e=>e[0]===company.sym||e[1]===company.sym);
  const rows=edges.map(e=>{
    const incoming=e[1]===company.sym, sym=incoming?e[0]:e[1], peer=cities.bySym.get(sym);
    return {incoming,sym,peer,e,vec:peer?position(peer):null};
  });
  const main=rows.find(r=>r.sym===via)||rows.find(r=>r.peer)||rows[0];
  const partner=main?.peer;
  const center=company.lon+(partner?.lon!=null?arcDelta(partner.lon-company.lon)*.44:0);
  const target=partner?(partner.lat+company.lat)*.5:company.lat;
  return {rows,company,main,center,target,mark:position(company)};
}
function projectRotation(center,target){
  const c=Math.cos(center*DEG),s=Math.sin(center*DEG),a=Math.cos(target*DEG),b=Math.sin(target*DEG);
  return v=>{
    const f=c*v[0]+s*v[1];
    return [c*v[1]-s*v[0],b*f-a*v[2],a*f+b*v[2]];
  };
}
// Build the rotating dot field in one bounded pass using packed coordinates.
// It is discarded immediately after the flight; no texture is kept on idle screens.
function stampLand(ctx,cities,frames,cols,frame,colors){
  const width=frame*cols, pixels=ctx.createImageData(width,frame*Math.ceil(frames.length/cols));
  const map32=new Uint32Array(pixels.data.buffer),R=frame*.473,mid=frame/2;
  ctx.fillStyle=colors.sub;
  const c=parseInt(ctx.fillStyle.slice(1),16);
  const baseColor=((c&255)<<16)|(c&0xff00)|((c>>16)&255);
  const field=cities.xyz, n=field.length;
  for(let i=0;i<frames.length;i++){
    const {angle,latitude}=frames[i],ca=Math.cos(angle*DEG),sa=Math.sin(angle*DEG),a=Math.cos(latitude*DEG),b=Math.sin(latitude*DEG);
    const base=(i%cols)*frame+Math.floor(i/cols)*frame*width;
    for(let j=0;j<n;j+=3){
      const u=field[j],v=field[j+1],h=field[j+2];
      const f=ca*u+sa*v,z=a*f+b*h;if(z<0)continue;
      const x=mid+(ca*v-sa*u)*R,y=mid+(b*f-a*h)*R;
      const index=base+(y|0)*width+(x|0);
      const color=baseColor|((26+z*77)<<24);
      map32[index]=map32[index+1]=map32[index+width]=map32[index+width+1]=color;
    }
  }
  ctx.putImageData(pixels,0,0);
}
function paintGlobe(cities,scene,angle,latitude,progress,ctx,ox,oy,size,colors,sharp){
  const {blue,ink,sub,theme}=colors;
  const block=theme==='absolute',crt=theme==='amber',radar=theme==='hud',engrave=theme==='tape';
  const map=projectRotation(angle,latitude),mid=size/2,R=size*.473;
  ctx.save();ctx.translate(ox+mid,oy+mid);
  ctx.fillStyle=sub;ctx.globalAlpha=block?.96:crt?.86:radar?.63:engrave?.55:.48;ctx.beginPath();
  const dot=Math.min(2.2,Math.max(.8,size/370));
  if(sharp)for(const v of cities.field){
    const p=map(v);if(p[2]<0)continue;
    const r=dot*(block?1.32:crt?1:engrave?.76:(.44+.65*p[2]));
    if(block||crt){const y=Math.round(p[1]*R/3)*3;ctx.rect(Math.round(p[0]*R/3)*3-r,y-r,r*1.7,crt?1.6:r*1.7);}
    else if(engrave){ctx.moveTo(p[0]*R-r,p[1]*R+r);ctx.lineTo(p[0]*R+r,p[1]*R-r);ctx.lineTo(p[0]*R+r+1,p[1]*R-r);ctx.lineTo(p[0]*R-r+1,p[1]*R+r);}
    else if(sharp){ctx.moveTo(p[0]*R+r,p[1]*R);ctx.arc(p[0]*R,p[1]*R,r,0,2*Math.PI);}
    else ctx.rect(p[0]*R-r,p[1]*R-r,2*r,2*r);
  }
  ctx.fill();
  ctx.fillStyle=ink;ctx.globalAlpha=.63;ctx.beginPath();
  for(const v of cities.hubs){
    const p=map(v);if(p[2]<0)continue;
    const r=dot*(1+v[3]*.2);
    ctx.moveTo(p[0]*R+r,p[1]*R);ctx.arc(p[0]*R,p[1]*R,r,0,Math.PI*2);
  }
  ctx.fill();
  const hero=map(scene.mark),mark=(p,r,alpha=1)=>{
    ctx.globalAlpha=alpha;ctx.fillStyle=blue;ctx.beginPath();ctx.arc(p[0]*R,p[1]*R,r,0,Math.PI*2);ctx.fill();
  };
  let other,drawn=0;
  if(hero[2]>.01){
    for(const row of [...scene.rows].sort((a,b)=>Number(a===scene.main)-Number(b===scene.main))){
      if(!row.vec)continue;
      const peer=map(row.vec);
      if(peer[2]<=.01)continue;
      const isMain=scene.main===row;
      if(isMain)other=peer;
      const from=row.incoming?peer:hero,to=row.incoming?hero:peer;
      const dx=to[0]-from[0],dy=to[1]-from[1],distance=Math.hypot(dx,dy);
      if(distance<.015)continue; // Never invent a gap between co-located headquarters.
      drawn++;
      const t=Math.max(0,Math.min(1,(progress-.14)/.86));if(!t)continue;
      // The path is illustrative, not a shipping route. The moving point follows disclosure direction.
      const rise=isMain?.97:Math.max(.16,.87-((drawn-1)%7)*.123);
      const mx=(from[0]+to[0])/2+dy*.10,my=(from[1]+to[1])/2-Math.min(1.14,distance*rise)*Math.min(1,Math.max(.14,1.20+(from[1]+to[1])/2));
      const x=(1-t)**2*from[0]+2*(1-t)*t*mx+t*t*to[0],y=(1-t)**2*from[1]+2*(1-t)*t*my+t*t*to[1];
      ctx.globalAlpha=isMain?1:.52;ctx.strokeStyle=isMain?blue:sub;ctx.lineWidth=dot*(isMain?(block?2.8:radar?1.1:1.28):(block?1.45:.81));
      ctx.beginPath();ctx.moveTo(from[0]*R,from[1]*R);
      ctx.quadraticCurveTo((from[0]+(mx-from[0])*t)*R,(from[1]+(my-from[1])*t)*R,x*R,y*R);ctx.stroke();
      if(isMain){
        if(!block&&!engrave&&theme!=="swiss"){ctx.globalAlpha=.10;ctx.lineWidth=dot*4.1;ctx.stroke();}
        if(t<1){mark([x,y],dot*8,.14);mark([x,y],dot*5,.27);}
      }
      mark([x,y],dot*(isMain?2.8:1.65),isMain?1:.55);
      if(isMain){mark(peer,7.8*dot,.18);mark(peer,3.4*dot);}

    }
    mark(hero,14*dot,.12);mark(hero,7.5*dot,.27);mark(hero,4*dot);
    ctx.globalAlpha=1;ctx.strokeStyle=ink;ctx.lineWidth=dot;ctx.beginPath();ctx.arc(hero[0]*R,hero[1]*R,5.3*dot,0,Math.PI*2);ctx.stroke();
  }
  ctx.restore();
  return {hero,other,drawn};
}
function globePlayer(host,cities,ctx){
  const globe=host.querySelector('.mx-earth'),final=host.querySelector('.mx-fixed');
  const labels=host.querySelector('.mx-markers'),film=host.querySelector('.mx-strip');
  let live=[],angle=0,latitude=28;
  const cleanup=()=>{
    live.splice(0).forEach(a=>a.cancel());film.hidden=true;
    film.width=film.height=1;film.style.willChange=labels.style.willChange='';
    delete globe.dataset.moving;
  };
  const play=(scene,animate)=>{
    cleanup();
    const theme=document.documentElement.dataset.theme;
    const preview=projectRotation(scene.center,scene.target);
    const low=Math.max(0,preview(scene.mark)[1],scene.main?.vec?preview(scene.main.vec)[1]:0);
    // A closer crop only when both endpoints fit. The plotted latitude/longitude never changes.
    const scale=Math.min(1.46,.85/(.5+.47*low));
    globe.style.setProperty('--crop',(scale*100).toFixed(2)+'cqh');
    const d=Math.max(160,globe.clientWidth),ink=getComputedStyle(host);
    const colors={theme,blue:ink.getPropertyValue('--blue').trim(),ink:ink.getPropertyValue('--ink').trim(),sub:ink.getPropertyValue('--sub').trim()};
    if(theme==='swiss')Object.assign(colors,{blue:'#ff7139',ink:'#ffffff',sub:'#d6d6d6'});
    if(theme==='tape')Object.assign(colors,{blue:'#1d3b5e',ink:'#17130e',sub:'#504231'});
    if(theme==='hud')Object.assign(colors,{blue:'#88e3ff',ink:'#bcefff',sub:'#67bee7'});
    if(theme==='aurora')Object.assign(colors,{blue:'#9ee2ff',ink:'#f4f7ff',sub:'#bfdaff'});
    const size=Math.min(1200,Math.ceil(d*Math.min(devicePixelRatio||1,2)));
    final.width=final.height=size;
    const points=paintGlobe(cities,scene,scene.center,scene.target,1,final.getContext('2d'),0,0,size,colors,true);
    const marker=(p,text,link=false)=>{
      const x=50+47.3*p[0],y=50+47.3*p[1];
      return '<span class="mx-tagpin '+(link?'mx-counter':'mx-selected')+'" style="left:'+x+'%;top:'+y+'%">'+esc(text)+'</span>';
    };
    const here=points.hero,there=points.other;
    labels.innerHTML=marker(here,scene.company.sym)+(there&&Math.hypot(here[0]-there[0],here[1]-there[1])*d>.43*d?marker(there,scene.main.sym,true):'');
    const previous=angle,priorLat=latitude;
    angle=scene.center;latitude=scene.target;
    const turn=arcDelta(angle-previous);
    if(!animate||ctx.reduced()||theme==='amber'||!film.animate||ctx.signal.aborted)return points;
    if(theme==='absolute'){
      const jump=globe.animate([{transform:'translate(-50%,0) translate(9px,9px)'},{transform:'translate(-50%,0)'}],{duration:32,easing:'steps(1,end)'});
      live=[jump];jump.finished.then(()=>{if(live[0]===jump)cleanup();},()=>{});return points;
    }
    const duration=({cupertino:300,hud:275,tape:310,aurora:325,swiss:265})[theme]||300;
    const count=Math.min(20,Math.ceil(duration/1000*60)),frame=Math.min(320,Math.round(d)),columns=5;
    film.width=frame*columns;film.height=frame*4;
    const atlas=film.getContext('2d'),keys=[],frames=[];
    for(let i=0;i<count;i++){
      const t=i/(count-1),u=theme==="hud"?1-(1-t)**2:theme==="aurora"?t*t*(3-2*t):theme==="cupertino"?1-(1-t)**3+Math.sin(t*Math.PI)*t*.05:1-(1-t)**3;
      frames.push({angle:previous+turn*u,latitude:priorLat+(latitude-priorLat)*u});
    }
    stampLand(atlas,cities,frames,columns,frame,colors);
    for(let i=0;i<count;i++){
      const t=i/(count-1),{angle,latitude}=frames[i];
      const x=i%columns,y=Math.floor(i/columns);
      paintGlobe(cities,scene,angle,latitude,t,atlas,x*frame,y*frame,frame,colors,false);
      keys.push({transform:'translate3d('+(-20*x)+'%,'+(-25*y)+'%,0)',easing:'steps(1,end)'});
    }
    film.hidden=false;film.style.willChange='transform';labels.style.willChange='opacity,transform';globe.dataset.moving='true';
    const options={duration,fill:'both'};
    live=[film.animate(keys,options),final.animate([{opacity:0},{opacity:0}],options),
          labels.animate([{opacity:0},{offset:.67,opacity:0},{offset:.68,opacity:1},{opacity:1}],options)];
    if(theme==='tape'||theme==='swiss'){
      const from=theme==='tape'?'perspective(1200px) rotateY(-12deg) translateZ(-80px) scale(.94)':'translateX(-32px)';
      live.push(globe.animate([{transform:'translateX(-50%) '+from},{transform:'translateX(-50%)'}],{duration,easing:'cubic-bezier(.2,.72,.24,1)',transformOrigin:'left center'}));
    }
    const flight=live[0];flight.finished.then(()=>{if(live[0]===flight)cleanup();},()=>{});
    return points;
  };
  window.addEventListener('vnext:motion',()=>{if(ctx.reduced())cleanup();},{signal:ctx.signal});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)cleanup();},{signal:ctx.signal});
  ctx.signal.addEventListener('abort',cleanup,{once:true});
  return {play,cleanup};
}

let cities=null;
function geography(mod) {
  // Import the dated coordinates and land mask on demand. Deliberately no LINKS, cap or role.
  const {COMPANIES,AS_OF,LAND}=mod;
  const all=COMPANIES.filter(c=>Number.isFinite(c.lat)&&Number.isFinite(c.lon)&&Math.abs(c.lat)<=90&&Math.abs(c.lon)<=180)
    .map(({sym,name,city,lat,lon,sector})=>({sym,name,city,lat,lon,sector}));
  const byCity=new Map(),land=[];
  for(const c of all){
    const k=c.city;
    if(!byCity.has(k))byCity.set(k,{label:c.city,rows:[],lat:0,lon:0});
    const p=byCity.get(k);p.rows.push(c);p.lat+=c.lat;p.lon+=c.lon;
  }
  const points=[...byCity.values()].sort((a,b)=>b.rows.length-a.rows.length);
  points.forEach((p,i)=>{p.index=i;p.lat/=p.rows.length;p.lon/=p.rows.length;});
  const bits=atob(LAND.b64);
  for(let i=0;i<LAND.w*LAND.h;i++)if((bits.charCodeAt(i>>3)>>(7-(i&7)))&1)
    land.push([90-(Math.floor(i/LAND.w)+.5)*180/LAND.h,-180+(i%LAND.w+.5)*360/LAND.w]);
  return {all,points,stamp:AS_OF,land,bySym:new Map(all.map(c=>[c.sym,c])),field:land.map(vector),xyz:Float32Array.from(land.flatMap(vector)),hubs:points.map(p=>[...position(p),Math.log2(p.rows.length)])};
}
function atlas(ctx,graph) {
  const {container:v,signal}=ctx;
  if(!cities||!graph) {
    v.innerHTML=shell('Atlas','Company headquarters · city-level estimates','',noRows('Loading headquarters…'),'Mosaic · company directory');
    Promise.all([import('../globe-data.js'),lastCatalog&&expires>Date.now()?null:ctx.api('/api/globe/links').catch(()=>null)]).then(([mod,env])=>{
      if(signal.aborted)return;
      cities??=geography(mod);
      const graph=lastCatalog&&expires>Date.now()?lastCatalog:catalog(env?.stale||env?.offline||env?.data?.stale?null:env?.data,mod.COMPANIES);
      if(graph.supplied){if(lastCatalog!==graph)expires=Date.now()+3600000;lastCatalog=graph;}
      atlas(ctx,graph);
    }).catch(()=>{if(!signal.aborted)v.innerHTML=noRows('Headquarters directory unavailable.');});
    return;
  }
  const {all,points,land,stamp}=cities;
  let current=points.find(p=>p.rows.some(r=>r.sym===ctx.symbol))||points[0];
  const tools=`<div class="mx-seg mx-type" role="group" aria-label="Atlas view"><button data-world aria-pressed="false">World</button><button data-sphere aria-pressed="true">Globe</button></div><label class="mx-find"><span>⌕</span><input type="search" placeholder="Ticker or city" aria-label="Find a headquarters" autocomplete="off" maxlength="50"></label>`;
  v.innerHTML=shell('Atlas','Company headquarters · city-level locations',tools,
    `<div class="mx-plot"><div class="mx-plot-key"><span class="mx-tag">${num(all.length)} companies</span><span>${num(points.length)} cities · grouped by location</span></div>
      <div class="mx-scene"><div class="mx-canvas"><canvas tabindex="0" role="group" aria-label="World map of headquarters. Use left and right arrows to choose a city or search by company."></canvas>
      <div class="mx-pin" aria-hidden="true"><span></span></div>
        <div class="mx-orbit" hidden><div class="mx-earth" aria-hidden="true"><div class="mx-surface"></div><div class="mx-film"><canvas class="mx-strip" hidden></canvas></div><canvas class="mx-fixed"></canvas><div class="mx-markers"></div></div><div class="mx-follow"></div></div></div></div>
      <div class="mx-instruct">Hover to inspect · Select to pin · ← → change city</div></div>
      <aside class="mx-lens"><div class="mx-reading" aria-live="polite"></div><div class="mx-list"></div></aside>`,
    'Mosaic · approximate headquarters '+esc(stamp)+' · '+(graph.supplied?'SEC register '+date(graph.built):'SEC catalog unavailable · issuer disclosures only')+' · selected disclosure dated separately.','mx-atlas');
  const cv=v.querySelector('canvas'), plot=cv.parentElement, pin=v.querySelector('.mx-pin'), input=v.querySelector('input');
  const info=v.querySelector('.mx-reading'),list=v.querySelector('.mx-list');
  let active=current,query='',domRows=[],raf=0,shown=-1,pinned=false;
  const model=points.map(p=>({...p,x:0,y:0}));
  const host=plot.querySelector('.mx-orbit'), mode=v.querySelector('.mx-type'),helper=v.querySelector('.mx-instruct');
  const player=globePlayer(host,cities,ctx);
  let scene=null,focusMode=false;
  function world(){
    player.cleanup();host.hidden=true;focusMode=false;scene=null;cv.tabIndex=0;cv.removeAttribute('aria-hidden');
    cv.style.visibility='';pin.hidden=false;mode.querySelector('[data-world]').setAttribute('aria-pressed','true');
    mode.querySelector('[data-sphere]').setAttribute('aria-pressed','false');
    helper.textContent='Hover to inspect · Select to pin · ← → change city';
    v.querySelector('.mx-plot-key').innerHTML='<span class="mx-tag">'+num(all.length)+' companies</span><span>'+num(points.length)+' cities · grouped by location</span>';
    query=input.value='';highlight(current,true);
  }
  function open(c,via='',animate=true,restore=false){
    if(!c||signal.aborted)return;
    focusMode=true;query=input.value='';pinned=true;current=model.find(p=>p.label===c.city);
    scene=sphereScene(cities,c,graph,via);
    host.hidden=false;cv.style.visibility='hidden';cv.tabIndex=-1;cv.setAttribute('aria-hidden','true');pin.hidden=true;
    mode.querySelector('[data-world]').setAttribute('aria-pressed','false');
    mode.querySelector('[data-sphere]').setAttribute('aria-pressed','true');
    const {rows,main}=scene;
    const points=player.play(scene,animate);
    const partner=main?.peer;
    const [a,b,role,key]=main?.e||[];
    const fact=main?graph.evidence[key]:null;
    const details=main?'<div class="mx-factor"><b>'+esc(a)+' → '+esc(b)+'</b><p>'+esc(role)+'</p><a target="_blank" rel="noopener noreferrer" href="'+fact[2]+'">'+esc(fact[0])+' '+date(fact[1])+' →</a></div>':'<p class="mx-empty">No reviewed disclosures in this dataset. No ties inferred.</p>';
    info.innerHTML='<span class="mx-tag">'+esc(c.sym)+' · '+esc(c.city)+'</span><h2>'+esc(c.name)+'</h2>'+details;
    const rowsHTML=rows.map((r,i)=>'<button data-related="'+i+'" class="'+(r===main?'mx-active':'')+'" aria-pressed="'+(r===main)+'" title="'+esc(r.e[2])+'"><b>'+(r.incoming?'← ':'→ ')+esc(graph.label(r.sym))+'</b><span>'+esc(r.peer?.city||'No location')+'</span></button>').join('');
    list.innerHTML=rowsHTML||'<button data-example><b>Explore NVIDIA</b><span>Disclosures →</span></button>';
    list.scrollTop=0;
    if(restore){const b=list.querySelector('.mx-active');if(b){b.focus({preventScroll:true});list.scrollTop=Math.max(0,b.offsetTop-list.offsetTop-56);}}
    const steps=host.querySelector('.mx-follow');
    steps.innerHTML=partner?'<button data-follow>Focus '+esc(partner.sym)+' →</button>':'';
    const routeNote=!main?'No relationship plotted':!partner?'No counterparty location':!points.other?'Counterparty beyond near side':Math.hypot(points.hero[0]-points.other[0],points.hero[1]-points.other[1])<.015?'Locations overlap · no arc':'HQ links · not shipping routes';
    v.querySelector('.mx-plot-key').innerHTML='<span class="mx-tag">'+num(all.length)+' companies</span><span>'+routeNote+'</span>';
    helper.textContent=rows.length?points.drawn+' plotted · '+rows.length+' reviewed links · Esc for world map':'Choose another ticker · Esc for world map';
  }
  mode.onclick=e=>{
    if(e.target.closest('[data-world]'))world();
    else if(e.target.closest('[data-sphere]')&&!focusMode)open(cities.bySym.get(ctx.symbol)||cities.bySym.get('NVDA'));
  };
  host.onclick=e=>{if(e.target.closest('[data-follow]'))open(scene.main.peer,scene.company.sym,true);};
  v.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&focusMode&&!query){
      e.preventDefault();e.stopPropagation();world();cv.focus({preventScroll:true});
    }
  },{signal});
  function highlight(p,force=false) {
    if(!p||shown===p.index&&!force)return;
    shown=p.index;active=p;
    const {x,y}=model[p.index];
    pin.style.transform='translate('+x+'px,'+y+'px)';
    pin.classList.toggle('mx-flip',x>cv.clientWidth*.68);
    pin.querySelector('span').textContent=p.label;
    const found=query?all.filter(c=>[c.sym,c.name,c.city].some(s=>s.toLowerCase().includes(query))).sort((a,b)=>Number(b.sym.toLowerCase()===query)-Number(a.sym.toLowerCase()===query)):p.rows;
    info.innerHTML=`<span class="mx-tag">${query?'Search results':pinned?'Pinned city':'Selected city'}</span><h2>${query?num(found.length)+' matches':esc(p.label)}</h2>
      <p>${query?'Choose a company to locate it':num(p.rows.length)+' '+(p.rows.length===1?'headquarters entry':'companies')+' in this directory'}</p>`;
    list.innerHTML=found.length?found.map((c,i)=>`<button data-company="${i}" title="${esc(c.name)} · ${esc(c.city)}"><b>${esc(c.sym)}</b><span>${esc(query?c.city:c.name)}</span></button>`).join(''):`<p>No matching companies.</p>`;
    domRows=found;list.scrollTop=0;
  }
  function draw(){
    if(signal.aborted)return;
    const w=plot.clientWidth,h=plot.clientHeight;if(!w||!h)return;
    const d=Math.min(window.devicePixelRatio||1,2),g=cv.getContext('2d'),css=getComputedStyle(cv);
    cv.width=Math.round(w*d);cv.height=Math.round(h*d);g.scale(d,d);
    const color=v=>css.getPropertyValue(v).trim(), marker=color('--sub');
    const project=(lat,lon)=>[w*(.5+(lon-6)*.00255), h*(.5-(lat-12)*.0065)];
    g.lineWidth=.6;g.globalAlpha=.46;g.strokeStyle=color('--rule');g.setLineDash([2,6]);g.beginPath();
    for(let lon=-150;lon<=150;lon+=30){const x=project(0,lon)[0];g.moveTo(x,0);g.lineTo(x,h);}
    for(let lat=-60;lat<=75;lat+=30){const y=project(lat,0)[1];g.moveTo(0,y);g.lineTo(w,y);}
    g.stroke();g.setLineDash([]);g.fillStyle=marker;g.globalAlpha=.23;g.beginPath();
    for(const [lat,lon] of land){
      if(lat< -59)continue;
      const [x,y]=project(lat,lon),r=Math.max(.6,Math.min(w/680,1.8));
      g.moveTo(x+r,y);g.arc(x,y,r,0,Math.PI*2);
    }
    g.fill();g.globalAlpha=.69;g.fillStyle=color('--ink');
    for(const p of model){
      [p.x,p.y]=project(p.lat,p.lon);
      const radius=1.75+Math.log2(p.rows.length)*.72;
      g.beginPath();g.arc(p.x,p.y,radius,0,Math.PI*2);g.fill();
    }
    if(focusMode&&scene&&!query)open(scene.company,scene.main?.sym,false);else highlight(active,true);v.querySelector('.mx').dataset.ready='true';
  }
  let lastWidth=plot.clientWidth,lastHeight=plot.clientHeight;
  const ro=new ResizeObserver(()=>{if(plot.clientWidth===lastWidth&&plot.clientHeight===lastHeight)return;lastWidth=plot.clientWidth;lastHeight=plot.clientHeight;draw();});ro.observe(plot);
  const mo=new MutationObserver(draw);mo.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
  const nearest=e=>{
    const b=cv.getBoundingClientRect();
    let best=18,win=null;
    for(const p of model){const delta=Math.hypot(e.clientX-b.left-p.x,e.clientY-b.top-p.y);if(delta<best){best=delta;win=p;}}
    return win;
  };
  cv.onpointermove=e=>{
    if(raf||pinned||query||focusMode)return;
    raf=requestAnimationFrame(()=>{raf=0;const p=nearest(e);cv.style.cursor=p?'pointer':'crosshair';if(p)highlight(p);});
  };
  cv.onpointerleave=()=>{if(!pinned&&!query)highlight(current);};
  cv.onclick=e=>{const p=nearest(e);pinned=!!p;input.value=query='';current=p||current;highlight(current,true);};
  cv.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight','Escape'].includes(e.key))return;
    e.stopPropagation();e.preventDefault();input.value=query='';pinned=e.key!=='Escape';
    if(pinned)current=model[(active.index+(e.key==='ArrowRight'?1:-1)+model.length)%model.length];
    highlight(current,true);
  };
  input.oninput=()=>{query=input.value.trim().toLowerCase();if(!query&&focusMode)open(scene.company,scene.main?.sym,false);else highlight(current,true);};
  function locate(c){
    if(!c)return;
    open(c);
  }
  input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();locate(domRows[0]);}else if(e.key==='Escape'&&query){e.stopPropagation();input.value=query='';if(focusMode)open(scene.company,scene.main?.sym,false);else highlight(current,true);}};
  list.onclick=e=>{
    const b=e.target.closest('[data-company]'),rel=e.target.closest('[data-related]');
    if(b)locate(domRows[+b.dataset.company]);
    if(rel&&scene){const row=scene.rows[+rel.dataset.related];open(scene.company,row.sym,true,true);}
    if(e.target.closest('[data-example]'))open(cities.bySym.get('NVDA'));
  };
  signal.addEventListener('abort',()=>{ro.disconnect();mo.disconnect();cancelAnimationFrame(raf);},{once:true});
  draw();open(cities.bySym.get(ctx.symbol)||cities.bySym.get('NVDA'),'',false);
}
export function mount(ctx) {
  const route={globe:constellation,web:supply,graphs:atlas,flow}[ctx.route];
  if(route)route(ctx);
}
