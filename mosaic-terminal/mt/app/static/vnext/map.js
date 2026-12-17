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
  // The preview is independent. Never inspect a different application's watchlist.
  return {list:isReplay ? MARKETS : [...new Set([validSym(symbol)?symbol:'QQQ',...MARKETS])]};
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
  v.innerHTML=shell('Constellation','Daily returns · market references','',noRows('Checking matching price histories…'),'Waiting for dated sources.','mx-const');
  function draw(rows,bag,finished) {
    const clean=rows.filter(Boolean); last=[rows,bag,finished];
    if(clean.length<2&&!finished)return;
    if(!clean.some(r=>r.sym===focus))focus=clean[0]?.sym||'QQQ';
    const f=clean.find(r=>r.sym===focus),peers=nodes(clean,focus,window);
    const updated=JSON.stringify([focus,window,rows.map(r=>r&&[r.sym,r.asOf,r.stale,r.day,r.source,[...r.ret.values()]])]);
    if(stamp===updated)return;stamp=updated;
    const down=clean.find(r=>r.sym==='QQQ'), squeezed=down?.asOf===f?.asOf&&down?.day<=-2;
    const intro=isReplay?'Historical prices · market references only':'Market references';
    const tools=`<label>Focus <select class="mx-focus" aria-label="Center symbol">${(clean.length?clean:bag.list.map(sym=>({sym}))).map(d=>option(d.sym,d.sym,d.sym===focus)).join('')}</select></label>
      <div class="mx-seg" role="group" aria-label="Daily return pairs">${[20,60].map(n=>`<button data-win="${n}" aria-pressed="${window===n}">${n}D</button>`).join('')}</div>`;
    const absent=bag.list.filter(s=>s!==focus&&!peers.some(d=>d.sym===s));
    const sources=[...new Set([f,...peers].filter(Boolean).map(d=>d.source))];
    const status=[f,...peers].some(r=>r?.stale)?'! Stale snapshot · ':'';
    const source=f?`${status}${esc(sources.join(' / '))} · ${date(f.asOf)} · ${window} matching daily returns · ${isReplay?'archived prices, not live':'prices may be delayed'}`:'No dated series received.';
    const detail=`<details><summary>Method & coverage</summary><p>Pearson correlation of matching close-to-close returns. Thicker lines mean stronger co-movement. The orbit tightens when QQQ falls at least 2% in one day; the values do not change with the layout.</p>
      <p>Reference symbols: ${clean.map(r=>r.sym).join(', ')||'none'}.
      ${absent.length?'Missing, flat or mismatched: '+absent.join(', ')+'.':''}</p></details>`;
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
  // A code match is a classification, not evidence that companies trade, compete,
  // or know each other. Accept only pairs independently matched against both records.
  const directory=new Map(companies.map(c=>[c.sym,c])), classes=[],paired=new Set();
  for(const row of (Array.isArray(data?.peers)?data.peers:[])){
    if(row?.tier!=='peer'||row.t!=='c'||row.a===row.b||typeof row.src!=='string')continue;
    const {a,b,src}=row, x=directory.get(a),y=directory.get(b);
    if(!x||!y)continue;
    const pair=[a,b].sort().join('|');
    if(paired.has(pair)||links.some(l=>l[0]===a&&l[1]===b||l[0]===b&&l[1]===a))continue;
    const sic=/^SEC SIC (\d{4}) \((.+)\)$/.exec(src);
    const filings=[data.filings?.[a],data.filings?.[b]];
    const same=sic&&filings.every(f=>f?.s==='ok'&&f.sic===sic[2]);
    const regional=x.sector&&x.reg&&x.sector===y.sector&&x.reg===y.reg&&
      src==='same sector ('+x.sector+') and region ('+x.reg+'), weakest tier';
    if(!same&&!regional)continue;
    paired.add(pair);
    classes.push([a,b,same?'SEC industry · '+sic[2]:'HQ directory · '+x.sector+' / '+x.reg]);
  }
  const built=/^\d{4}-\d{2}-\d{2}$/.test(data?.built)?data.built:null;
  return {links,names,label,evidence,supplied,built,classes};
}
let lastCatalog,expires=0;
function supply(ctx){
  const v=ctx.container;
  if(lastCatalog&&expires>Date.now()){paintSupply(ctx,lastCatalog);return;}
  v.innerHTML=shell('Supply web','Company disclosures · not a complete supply chain','',noRows('Checking the disclosure register…'),'Issuer disclosures');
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
function atlas(ctx) {
  const {container:v,signal}=ctx;
  v.innerHTML=shell('Atlas','Company headquarters · city-level estimates','',noRows('Loading the company directory…'),'Headquarters are approximate.');
  const cached=lastCatalog&&expires>Date.now()?lastCatalog:null;
  return Promise.all([import('./atlas.js'),cached?null:ctx.api('/api/globe/links').catch(()=>null)]).then(([mod,env])=>{
    if(signal.aborted)return;
    const graph=cached || catalog(env?.stale||env?.offline||env?.data?.stale?null:env?.data,mod.directory);
    if(!cached&&graph.supplied){expires=Date.now()+3600000;lastCatalog=graph;}
    mod.renderAtlas(ctx,graph,{esc,num,date,option,shell});
  }).catch(e=>{
    if(!signal.aborted)v.innerHTML=noRows('The headquarters directory is unavailable.');
  });
}
export function mount(ctx) {
  const route={globe:constellation,web:supply,graphs:atlas}[ctx.route];
  if(route)route(ctx);
}
