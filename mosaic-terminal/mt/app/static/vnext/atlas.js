// Atlas. Preserve the original Globe's orthographic projection, log-cap
// marks, HQ collision spiral, graticule, altitude arcs and split-on-zoom clusters.
// Only geometry and approximate directory values come from the seed. The evidence
// graph is independently checked in map.js; it never uses guessed competitors or holders.
import { COMPANIES, LAND, AS_OF, REGIONS } from '../globe-data.js';
const clamp=(v,lo,hi)=>Math.min(hi,Math.max(lo,v));

const D2R = Math.PI / 180;
const GROUPS = [['all', 'All', null], ['semis', 'Semis', ['Semis', 'Foundry', 'Memory']], ['equip', 'Equipment', ['Equipment', 'EDA']], ['big', 'Tech', ['Big tech', 'Software', 'Hardware', 'Internet']],
  ['fin', 'Finance', ['Banks', 'Insurance', 'Financials']], ['health', 'Health', ['Health']], ['energy', 'Energy', ['Energy', 'Utilities']], ['cons', 'Consumer', ['Consumer', 'Retail', 'Autos']],
  ['comm', 'Media', ['Media', 'Telecom']], ['ind', 'Industrial', ['Industrials', 'Aerospace', 'Materials', 'Real estate']]];
const CAP_MIN = 1, CAP_MAX = 4000, ZMAX = 14; // $B: log scale clamps here so mega-caps cannot swamp the rest
const capR = (cap) => 2 + 11 * clamp((Math.log(cap) - Math.log(CAP_MIN)) / (Math.log(CAP_MAX) - Math.log(CAP_MIN)), 0, 1);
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


// The same projection as Globe, factored into a static sphere and one
// per-frame rotation matrix. The scalar inner loop avoids allocations in drag.
function point(lat,lon) {
  const c=Math.cos(lat*D2R);
  return [c*Math.sin(lon*D2R),Math.sin(lat*D2R),c*Math.cos(lon*D2R)];
}
export const directory=COMPANIES.filter(c=>Number.isFinite(c.lat)&&Number.isFinite(c.lon)&&
  Math.abs(c.lat)<=90&&Math.abs(c.lon)<=180).map(c=>({...c}));
spread(directory);
directory.sort((a,b)=>b.cap-a.cap);
for(const c of directory) {
  c.xyz=point(c.dl,c.dn);
  c.size=Number.isFinite(c.cap)&&c.cap>0&&!c.capEst?capR(c.cap):2;
  c.search=[c.sym,c.name,c.city,c.sector].join(' ').toLowerCase();
}
const index=new Map(directory.map(c=>[c.sym,c]));
const land=landCells().map(([lat,lon])=>point(lat,lon));
const grid=[];
for(let la=-60;la<=60;la+=30)grid.push(Array.from({length:91},(_,i)=>point(la,-180+4*i)));
for(let lo=-180;lo<180;lo+=30)grid.push(Array.from({length:46},(_,i)=>point(-90+4*i,lo)));
function arc(edge,directed) {
  const a=index.get(edge[0]),b=index.get(edge[1]);
  if(!a||!b||a===b)return null;
  const A=a.xyz,B=b.xyz,dot=A[0]*B[0]+A[1]*B[1]+A[2]*B[2];
  const angle=Math.acos(clamp(dot,-1,1));
  if(angle<.001||Math.PI-angle<.001)return null;
  const n=directed?36:Math.ceil(6+16*angle/Math.PI);
  const lift=.04+.22*angle/Math.PI, s=1/Math.sin(angle),path=[];
  for(let i=0;i<=n;i++){
    const t=i/n,z=(1+lift*Math.sin(Math.PI*t))*s;
    const u=Math.sin((1-t)*angle)*z,v=Math.sin(t*angle)*z;
    path.push([u*A[0]+v*B[0],u*A[1]+v*B[1],u*A[2]+v*B[2]]);
  }
  return {a,b,path,edge,directed};
}
const cache=new WeakMap();
function geometry(graph) {
  if(cache.has(graph))return cache.get(graph);
  const roads=graph.links.map(e=>arc(e,true)).filter(Boolean);
  const classes=graph.classes.map(e=>arc(e,false)).filter(Boolean);
  const net={roads,classes}; cache.set(graph,net);return net;
}
const cap=c=>c.capEst||!Number.isFinite(c.cap)?'No cap estimate':'≈ $'+(c.cap>=1000?(c.cap/1000).toFixed(1)+'T':c.cap>=1?Math.round(c.cap)+'B':Math.round(c.cap*1000)+'M');
const fmt=n=>n.toLocaleString('en-US');
const bearing=n=>((n%360)+540)%360-180;
const button=(label,act,body=label)=>`<button type="button" data-a="${act}" aria-label="${label}" title="${label}">${body}</button>`;

export function renderAtlas(ctx,graph,ui) {
  const {container:v,signal,reduced}=ctx,{esc,date,option,shell}=ui;
  const {roads,classes}=geometry(graph);
  const tools=`<label class="mx-find"><span aria-hidden="true">⌕</span><input type="search" maxlength="50" autocomplete="off" aria-label="Find a headquarters" placeholder="Ticker or city"></label>
    <label><select aria-label="Filter by company sector" data-filter>${GROUPS.map(([id,name])=>option(id,id==='all'?'All sectors':name,id==='all')).join('')}</select></label>
    <div class="a-controls">${button('Spin the globe','spin','Spin')}${button('Reset globe','reset','Reset')}</div>`;
  const toggles=`<div class="a-layers" role="group" aria-label="Globe layers">
      <button data-layer="links" aria-pressed="true" title="Disclosed uses and supply relationships, from supplier to user"><i></i>Disclosures</button>
      <button data-layer="peers" aria-pressed="true" title="Shared industry or sector and region only. Not evidence of a commercial relationship."><i></i>Category peers</button>
      <button data-layer="labels" aria-pressed="true">Labels</button>
    </div>`;
  const body=`<div class="a-field">
      <div class="a-stage">
        <canvas class="a-earth" tabindex="0" role="group" aria-label="Orthographic globe. Arrow keys turn the globe. Plus and minus zoom. Escape clears the focus. Use search to find a company."></canvas>
        <canvas class="a-glint" aria-hidden="true"></canvas>
        <output class="a-hover" hidden></output>
        <div class="a-zoom">${button('Zoom in','plus','+')}<output aria-label="Zoom level"></output>${button('Zoom out','minus','−')}</div>
        <span class="a-coordinates" aria-hidden="true"></span>
      </div>
      <div class="a-top">${toggles}<span class="a-volume"></span></div>
      <div class="a-key"><span>Drag to rotate · Click a ring to split</span><span>Circle size ≈ market cap (log) · Ring = HQ count</span></div>
    </div>
    <aside class="a-inspector" aria-label="Selected company and evidence">
      <div class="a-read" aria-live="polite"></div>
      <div class="a-index"></div>
    </aside>`;
  const source=`Approximate HQs and caps · ${esc(AS_OF)}<span>${graph.supplied&&graph.built?'SEC register · '+date(graph.built):'SEC register unavailable · issuer disclosures only'} · Historical links, not shipping routes</span>`;
  v.innerHTML=shell('Atlas','Company headquarters and disclosures',tools,body,source,'a-atlas');
  const q=s=>v.querySelector(s), qa=s=>v.querySelectorAll(s);
  const stage=q('.a-stage'),canvas=q('.a-earth'),overlay=q('.a-glint'),tip=q('.a-hover');
  const g=canvas.getContext('2d'),f=overlay.getContext('2d');
  const side=q('.a-read'),list=q('.a-index'),input=q('.mx-find input'),filter=q('[data-filter]');
  const zoom=q('.a-zoom output'),coords=q('.a-coordinates'),volume=q('.a-volume'),spin=q('[data-a=spin]');
  const layers={links:true,peers:classes.length>0,labels:true};
  const origin={lat:26,lon:-105,k:1};
  const st={...origin,group:null,selection:null,peer:null,spin:false,move:null,drag:null,hover:null};
  const related=(e,s)=>e[0]===s||e[1]===s;
  const inGroup=c=>!st.group||st.group.includes(c.sector);
  const other=(e,s)=>e[0]===s?e[1]:e[0];
  let hits=[],matches=[],rotation=0,dirty=true,last=0,previousSize='',flow=[];
  let width=1,height=1,ratio=1,inks={};
  function colors(){
    const sty=getComputedStyle(stage);
    for(const key of ['ink','sub','blue','orange','surface','bg','raised','accent','mono']){
      inks[key]=sty.getPropertyValue('--'+key).trim();
    }
  }
  function resize(){
    const w=stage.clientWidth,h=stage.clientHeight,d=Math.min(devicePixelRatio||1,2);
    if(!w||!h||previousSize===w+'-'+h+'-'+d)return;
    width=w;height=h;ratio=d;previousSize=w+'-'+h+'-'+d;
    for(const node of [canvas,overlay]){node.width=Math.round(w*d);node.height=Math.round(h*d);}
    for(const ctx2 of [g,f])ctx2.setTransform(d,0,0,d,0,0);
    request();
  }
  function draw(t) {
    const w=width,h=height,cx=w/2,cy=h/2,r=Math.min(w,h)*.435*st.k;
    const lon=st.lon*D2R,lat=st.lat*D2R,cl=Math.cos(lon),sl=Math.sin(lon),cb=Math.cos(lat),sb=Math.sin(lat);
    const focus=st.selection?.sym;
    const near=new Set([focus]);flow=[];hits=[];
    let x,y,z;
    function project(v) {
      const l=sl*v[0]+cl*v[2];
      x=cl*v[0]-sl*v[2]; y=cb*v[1]-sb*l; z=sb*v[1]+cb*l;
    }
    function line(path,marks=false){
      let previous=false;
      const positions=marks?[]:null;
      for(const v of path){
        project(v);
        if(z<=0&&x*x+y*y<=1){previous=false;if(marks)positions.push(null);continue;}
        const px=cx+x*r,py=cy-y*r;
        if(previous)g.lineTo(px,py);else g.moveTo(px,py);
        previous=true;
        if(marks)positions.push([px,py]);
      }
      if(marks)flow.push(positions);
    }
    g.clearRect(0,0,w,h);
    g.beginPath();g.arc(cx,cy,r,0,Math.PI*2);g.fillStyle=inks.surface;g.fill();
    g.strokeStyle=inks.sub;g.globalAlpha=.78;g.lineWidth=1.2;g.stroke();
    g.globalAlpha=.18;g.beginPath();for(const path of grid)line(path);g.lineWidth=.7;g.stroke();
    g.globalAlpha=.39;g.fillStyle=inks.sub;
    const dot=clamp(r/162,1.35,6);
    for(const pt of land){
      project(pt);if(z<.015)continue;
      g.fillRect(cx+x*r-dot/2,cy-y*r-dot/2,dot,dot);
    }
    const hot=[],active=st.drag?.moved||st.move||st.spin;
    function links(edges,directed){
      g.strokeStyle=directed?inks.blue:inks.orange;
      g.lineWidth=directed?1.15:.76;
      g.globalAlpha=directed?(focus ? .24:.72):(focus ? .105:.32);
      if(!directed)g.setLineDash([3,4]);
      g.beginPath();
      let i=0;
      for(const e of edges){
        const selected=focus&&related(e.edge,focus);
        if(!selected&&(!inGroup(e.a)||!inGroup(e.b)))continue;
        if(selected){
          const symbol=other(e.edge,focus);
          if(directed||symbol===st.peer||near.size<14){
            near.add(symbol);hot.push(e);continue;
          }
        }
        // Keep the selected geometry intact as the camera moves. Coarsen only
        // the undirected category texture, then restore its full resolution.
        if(!directed&&active&&i++%4!==0)continue;
        line(e.path);
      }
      g.stroke();g.setLineDash([]);
    }
    if(layers.peers)links(classes,false);
    if(layers.links)links(roads,true);
    for(const e of hot){
      const marked=related(e.edge,st.peer);
      g.globalAlpha=marked ? .99:(e.directed ? .88:.58);
      g.lineWidth=marked?2.3:e.directed?1.45:1.1;
      if(!e.directed)g.setLineDash([4,4]);
      g.strokeStyle=e.directed?inks.blue:inks.orange;g.beginPath();line(e.path,e.directed);g.stroke();g.setLineDash([]);
    }
    const group=new Map(),solos=[],scale=Math.pow(Math.min(st.k,8),.39);
    const cell=st.k<3.2?clamp((4-st.k)*10.5,14,33):0;
    for(const c of directory){
      if(!inGroup(c)&&!near.has(c.sym))continue;
      project(c.xyz);if(z<=.025)continue;
      const px=cx+x*r,py=cy-y*r;
      if(px< -24||py< -24||px>w+24||py>h+24)continue;
      const fresh={c,x:px,y:py,r:clamp(c.size*.73*scale,2,17)};
      if(!cell||near.has(c.sym)||(!focus&&c.cap>2000&&(c.sym==='NVDA'||c.sym==='MSFT'))){
        solos.push(fresh);continue;
      }
      const key=Math.floor(px/cell)*65536+Math.floor(py/cell);
      if(!group.has(key))group.set(key,[]);
      group.get(key).push(fresh);
    }
    g.font='600 10px '+inks.mono;g.textAlign='center';g.textBaseline='middle';
    for(const bucket of group.values()){
      if(bucket.length===1){solos.push(bucket[0]);continue;}
      const n=bucket.length,px=bucket.reduce((s,m)=>s+m.x,0)/n,py=bucket.reduce((s,m)=>s+m.y,0)/n;
      const rad=clamp(5.5+1.75*Math.log2(n),7,14.5);
      hits.push({members:bucket.map(m=>m.c),x:px,y:py,r:rad});
      g.beginPath();g.arc(px,py,rad,0,7);g.fillStyle=inks.bg;g.globalAlpha=.9;g.fill();
      g.lineWidth=1;g.globalAlpha=focus ? .48:.92;g.strokeStyle=inks.sub;g.stroke();
      g.fillStyle=inks.ink;g.fillText(String(n),px,py+.5);
    }
    solos.sort((a,b)=>Number(near.has(a.c.sym))-Number(near.has(b.c.sym))||a.c.cap-b.c.cap);
    for(const p of solos){
      const selected=p.c.sym===focus||p.c.sym===st.peer,known=near.has(p.c.sym);
      g.globalAlpha=focus&&!known ? .36:1;
      g.beginPath();g.arc(p.x,p.y,p.r,0,7);g.fillStyle=known?inks.blue:inks.ink;g.fill();
      g.strokeStyle=inks.bg;g.lineWidth=1.2;g.stroke();
      if(selected){
        g.beginPath();g.arc(p.x,p.y,p.r+3,0,7);g.lineWidth=1.6;g.strokeStyle=inks.blue;g.stroke();
      }
      hits.push(p);
    }
    g.globalAlpha=1;
    if(layers.labels){
      const boxes=[];
      g.textAlign='left';g.font='600 11px '+inks.mono;
      const order=solos.reverse().sort((a,b)=>Number(b.c.sym===focus)-Number(a.c.sym===focus)||Number(b.c.sym===st.peer)-Number(a.c.sym===st.peer));
      for(const p of order){
        if(boxes.length>=(w<580?8:19))break;
        if(!near.has(p.c.sym)&&(p.c.cap<130||focus&&boxes.length>7))continue;
        const bw=Math.ceil(g.measureText(p.c.sym).width)+9;
        const side=p.x>cx?1:-1;
        for(const [sx,sy] of [[-bw/2,-p.r-22],[-bw/2,p.r+6],[(side===1?p.r+4:-p.r-bw-4),-8],[(side===-1?p.r+4:-p.r-bw-4),-8]]){
          const l=p.x+sx,t=p.y+sy;
          if(l<0||t<0||l+bw>w||t+16>h||boxes.some(b=>b.x<l+bw&&l<b.x+b.w&&b.y<t+18&&t<b.y+18))continue;
          if(p.c.sym!==focus&&p.c.sym!==st.peer&&hits.some(b=>b!==p&&b.x+b.r>l&&b.x-b.r<l+bw&&b.y+b.r>t&&b.y-b.r<t+16))continue;
          boxes.push({x:l,y:t,w:bw});
          g.fillStyle=inks.bg;g.globalAlpha=.94;g.fillRect(l,t,bw,16);
          g.fillStyle=near.has(p.c.sym)?inks.blue:inks.ink;g.globalAlpha=1;g.fillText(p.c.sym,l+4,t+8.5);break;
        }
      }
    }
    const text=st.k.toFixed(1)+'×';if(zoom.textContent!==text)zoom.textContent=text;
    const lng=bearing(st.lon);
    const position=Math.abs(st.lat).toFixed(1)+'°'+(st.lat>=0?' N':' S')+'   '+Math.abs(lng).toFixed(1)+'°'+(lng>=0?' E':' W');
    if(coords.textContent!==position)coords.textContent=position;
    dirty=false;
  }

  function arrows(t) {
    f.clearRect(0,0,width,height);
    f.strokeStyle=inks.blue;f.lineWidth=1.8;
    for(const path of flow){
      const fraction=reduced() ? .50:(t/2650)%1;
      const u=clamp(fraction*(path.length-1),.025,path.length-1.025),i=Math.floor(u);
      const a=path[i],b=path[i+1];
      if(!a||!b)continue;
      const dx=b[0]-a[0],dy=b[1]-a[1];
      if(Math.hypot(dx,dy)<.8)continue;
      f.save();f.translate(a[0]+(u-i)*dx,a[1]+(u-i)*dy);
      f.rotate(Math.atan2(dy,dx));f.beginPath();f.moveTo(-4,-4);f.lineTo(2,0);f.lineTo(-4,4);f.stroke();f.restore();
    }
  }
  function request(){
    dirty=true;
    if(!rotation&&!signal.aborted&&!document.hidden)rotation=requestAnimationFrame(frame);
  }
  function frame(t){
    rotation=0;
    if(signal.aborted||document.hidden)return;
    const dt=last?clamp(t-last,0,40):0;last=t;
    if(st.move){
      const m=st.move,u=reduced()?1:clamp((t-m.start)/410,0,1),v=1-(1-u)**3;
      st.lon=m.lon+m.dx*v;st.lat=m.lat+m.dy*v;st.k=m.k+m.dk*v;
      if(u>=1)st.move=null;
      dirty=true;
    }else if(!reduced()&&st.spin&&!st.drag&&!st.hover){
      st.lon=bearing(st.lon+.0045*dt);dirty=true;
    }
    if(dirty)draw(t);
    arrows(t);
    if(!reduced()&&(st.move||flow.length||(st.spin&&!st.drag&&!st.hover)))rotation=requestAnimationFrame(frame);
  }
  function spinState(on){
    st.spin=on&&!reduced();spin.disabled=reduced();
    spin.title=reduced()?'Spin requires Motion On':'Spin the globe';
    spin.setAttribute('aria-pressed',String(st.spin));
    spin.textContent=st.spin?'Pause':'Spin';request();
  }
  function fly(lat,lon,k,animate=true){
    spinState(false);
    const dx=bearing(lon-st.lon),dy=clamp(lat,-87,87)-st.lat,dk=clamp(k,.7,ZMAX)-st.k;
    if(!animate||reduced()){
      st.move=null;st.lat+=dy;st.lon=bearing(st.lon+dx);st.k+=dk;
    }else st.move={start:performance.now(),lat:st.lat,lon:st.lon,k:st.k,dx,dy,dk};
    request();
  }
  function camera(c,p,animate=true){
    let {dl:lat,dn:lon}=c,scale=1.21;
    if(p){
      // A spherical midpoint, so the two selected endpoints both remain on
      // the visible hemisphere even where a link crosses the date line.
      const [x,y,z]=c.xyz.map((v,i)=>v+p.xyz[i]);
      lat=Math.atan2(y,Math.hypot(x,z))/D2R;lon=Math.atan2(x,z)/D2R;
      scale=Math.min(2.7,1.09/Math.max(.1,Math.hypot(...c.xyz.map((v,i)=>v-p.xyz[i]))/2));
    }
    fly(lat,lon,scale,animate);
  }
  function volumeNote(){
    const total=directory.filter(inGroup).length;
    volume.textContent=fmt(total)+' HQs';
    for(const el of qa('[data-layer]')){
      el.setAttribute('aria-pressed',String(layers[el.dataset.layer]));
      if(el.dataset.layer==='peers'&&!classes.length){el.disabled=true;el.title='Category register unavailable';}
    }
  }
  function listRows(rows){
    matches=rows;
    list.innerHTML=rows.length?rows.slice(0,80).map(c=>`<button data-locate="${esc(c.sym)}" title="${esc(c.name)}">
      <b>${esc(c.sym)}</b><span>${esc(c.city)}</span></button>`).join('')+
      (rows.length>80?'<p>First 80 by size. Refine the search to see more.</p>':''):'<p>No matches. Try a different symbol or city.</p>';
    list.scrollTop=0;
  }
  function overview(){
    matches=[];st.selection=null;st.peer=null;
    const all=directory.filter(inGroup),regions=REGIONS.map(([id,title])=>[id,title,all.filter(c=>c.reg===id)]).filter(d=>d[2].length);
    const links=roads.filter(e=>inGroup(e.a)&&inGroup(e.b)).length,peers=classes.filter(e=>inGroup(e.a)&&inGroup(e.b)).length;
    side.innerHTML=`<div class="a-sub">Coverage</div><h2>${fmt(all.length)} companies</h2>
      <div class="a-totals"><div><b>${fmt(links)}</b><span>Disclosures</span></div><div><b>${fmt(peers)}</b><span>Category pairs</span></div></div>
      <p>Counts include only pairs with mapped HQs. Arrows run from supplier to user.</p>
      <p>Dashed lines mean shared industry, or sector and region. Not a business link.</p>`;
    list.innerHTML=`<div class="a-sub">Fly to region</div>${regions.sort((a,b)=>b[2].length-a[2].length).map(([id,title,rows])=>
      `<button data-region="${id}"><b>${esc(title)}</b><span>${fmt(rows.length)}</span></button>`).join('')}
      <div class="a-sub">Largest by estimate</div>${all.slice(0,12).map(c=>`<button data-locate="${esc(c.sym)}"><b>${esc(c.sym)}</b><span>${esc(cap(c))}</span></button>`).join('')}`;
    list.scrollTop=0;request();
  }

  function clearSearch(){input.value='';matches=[];tip.hidden=true;st.hover=null;}
  function select(c,preferred='',animate=true,focusRow=false){
    if(!c)return;
    clearSearch();
    if(!inGroup(c)){st.group=null;filter.value='all';volumeNote();}
    const links=layers.links?graph.links.filter(e=>related(e,c.sym)):[];
    const peers=layers.peers?graph.classes.filter(e=>related(e,c.sym)):[];
    const rows=[...links,...peers];
    const chosen=rows.find(e=>other(e,c.sym)===preferred)||links.find(e=>index.has(other(e,c.sym)))||rows[0];
    st.selection=c;st.peer=chosen?other(chosen,c.sym):null;
    const category=chosen&&chosen.length===3;
    const target=index.get(st.peer);
    let reason='';
    if(!chosen)reason=`<p>${!layers.links||!layers.peers?'No matches in the enabled layers.':'No reviewed ties available.'} No commercial link inferred.</p>`;
    else if(category){
      reason=`<div class="a-notice"><b>${esc(c.sym)} ↔ ${esc(st.peer)}</b><p>${esc(chosen[2])}. A classification match only. Not a supply or competitor claim.</p></div>`;
    } else {
      const [a,b,role,k]=chosen,[source,when,url,confidence]=graph.evidence[k];
      reason=`<div class="a-notice"><b>${esc(a)} → ${esc(b)}</b><p>${esc(role)}${confidence==='Named in list'?' · named in a list':''}</p>
        <a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(source)} ${date(when)} ↗</a>
        ${target?'':'<p>Other HQ not in directory. No arc.</p>'}</div>`;
    }
    side.innerHTML=`<div class="a-sub"><button data-a="network">← All companies</button><span>${esc(c.sym)}</span></div>
      <h2>${esc(c.name)}</h2><p>${esc(c.city)} · ${esc(c.sector)} · ${cap(c)}</p>
      ${reason}
      <div class="a-actions">${target?button('Center on '+esc(target.sym),'follow','Focus '+esc(target.sym)+' →'):''}
       ${button('Open price history for '+esc(c.sym),'chart',esc(c.sym)+' chart ↗')}</div>`;
    const row=e=>{
      const symbol=other(e,c.sym),partner=index.get(symbol);
      const icon=e.length===3?'↔':c.sym===e[0]?'→':'←';
      return `<button data-related="${esc(symbol)}" aria-pressed="${e===chosen}" title="${esc(e[2])}">
          <b>${icon} ${esc(symbol)}</b><span>${esc(partner?.city||'No location')}</span></button>`;
    };
    list.innerHTML=`<div class="a-sub">Disclosures <span>${layers.links?links.length:'Off'}</span></div>${links.map(row).join('')}
      <div class="a-sub">Category peers <span>${layers.peers?peers.length:'Off'}</span></div>${peers.map(row).join('')}`;
    if(focusRow){
      const btn=list.querySelector('[aria-pressed=true]');
      btn?.focus({preventScroll:true});if(btn)btn.scrollIntoView({block:'nearest'});
    } else list.scrollTop=0;
    camera(c,target,animate);
  }
  function group(rows,title) {
    if(!rows.length)return;
    clearSearch();st.selection=null;st.peer=null;
    let latitude=0,dx=0,dz=0;
    for(const c of rows){latitude+=c.dl;dx+=c.xyz[0];dz+=c.xyz[2];}
    const k=title==='Grouped HQs'?Math.min(st.k*2.1,10):2.1;
    fly(latitude/rows.length,Math.atan2(dx,dz)/D2R,k);
    side.innerHTML=`<div class="a-sub"><button data-a="network">← All companies</button></div>
      <h2>${esc(title)}</h2><p>${fmt(rows.length)} company headquarters. Choose a ticker to explore its disclosures.</p>`;
    listRows(rows);
  }
  function reset(clearGroup=false){
    clearSearch();
    if(clearGroup){st.group=null;filter.value='all';}
    overview();volumeNote();fly(origin.lat,origin.lon,1);
  }
  function zoomBy(k){
    spinState(false);st.move=null;st.k=clamp(st.k*k,.7,ZMAX);unhover();request();
  }
  function choose(e){
    const btn=e.target.closest('button');if(!btn)return;
    const {a,layer,region,locate,related}=btn.dataset;
    if(layer){
      layers[layer]=!layers[layer];volumeNote();
      if(st.selection)select(st.selection,st.peer,false);
      request();return;
    }
    if(locate){select(index.get(locate));return;}
    if(related){select(st.selection,related,true,true);return;}
    if(region){group(directory.filter(c=>inGroup(c)&&c.reg===region),REGIONS.find(r=>r[0]===region)[1]);return;}
    switch(a){
      case 'spin':spinState(!st.spin);break;
      case 'network':reset();break;
      case 'reset':reset(true);break;
      case 'follow':select(index.get(st.peer),st.selection.sym);break;
      case 'chart':ctx.go('chart',st.selection.sym);break;
      case 'plus':zoomBy(1.35);break;
      case 'minus':zoomBy(1/1.35);break;
    }
  }
  function nearest(e){
    const box=canvas.getBoundingClientRect();
    const px=(e.clientX-box.left)*width/box.width,py=(e.clientY-box.top)*height/box.height;
    let best=null,score=Infinity;
    for(let i=hits.length-1;i>=0;i--){
      const hit=hits[i],dist=Math.hypot(hit.x-px,hit.y-py);
      if(dist<hit.r+4&&dist<score){score=dist;best=hit;}
    }
    return best;
  }
  function unhover(){tip.hidden=true;st.hover=null;if(st.spin)request();}
  canvas.onpointerdown=e=>{
    if(e.button!==0)return;
    st.drag={id:e.pointerId,x:e.clientX,y:e.clientY,lat:st.lat,lon:st.lon,moved:false};
    st.move=null;spinState(false);unhover();canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove=e=>{
    if(st.drag){
      const d=st.drag;if(e.pointerId!==d.id)return;
      const dx=e.clientX-d.x,dy=e.clientY-d.y;
      if(!d.moved&&Math.hypot(dx,dy)<4)return;
      d.moved=true;
      const speed=120/(Math.min(width,height)*st.k);
      st.lon=bearing(d.lon-dx*speed);st.lat=clamp(d.lat+dy*speed,-87,87);
      request();return;
    }
    const hit=nearest(e);st.hover=hit;
    if(!hit){canvas.style.cursor='grab';unhover();return;}
    canvas.style.cursor='pointer';
    tip.textContent=hit.c?hit.c.sym+' · '+hit.c.city+' · '+cap(hit.c):
      hit.members.length+' HQs · '+hit.members.slice(0,3).map(c=>c.sym).join(', ');
    tip.hidden=false;
    tip.style.left=clamp(hit.x+15,4,width-tip.offsetWidth-4)+'px';
    tip.style.top=clamp(hit.y-39,4,height-tip.offsetHeight-4)+'px';
  };
  canvas.onpointerup=e=>{
    const drag=st.drag;if(!drag||drag.id!==e.pointerId)return;
    st.drag=null;request();
    if(drag.moved)return;
    const hit=nearest(e);
    if(hit?.members)group(hit.members,'Grouped HQs');else if(hit?.c)select(hit.c);
  };
  canvas.onpointerleave=unhover;
  canvas.onpointercancel=canvas.onlostpointercapture=()=>{if(st.drag){st.drag=null;request();}};
  canvas.addEventListener('wheel',e=>{
    if(e.ctrlKey||e.metaKey)return;
    e.preventDefault();zoomBy(Math.exp(clamp(-.0016*e.deltaY,-.38,.38)));
  },{passive:false,signal});
  canvas.onkeydown=e=>{
    const step=12/st.k;
    const offsets={ArrowLeft:[-step,0],ArrowRight:[step,0],ArrowDown:[0,-step],ArrowUp:[0,step]};
    if(offsets[e.key]){
      const [dx,dy]=offsets[e.key];fly(st.lat+dy,st.lon+dx,st.k,false);
    }else if(e.key==='+'||e.key==='=')zoomBy(1.35);
    else if(e.key==='-')zoomBy(1/1.35);
    else if(e.key==='0'||e.key==='Escape')reset(true);
    else if(e.key==='Enter'&&matches.length)select(matches[0]);
    else return;
    e.preventDefault();e.stopPropagation();
  };
  q('.a-atlas').addEventListener('click',choose,{signal});
  filter.onchange=()=>{st.group=GROUPS.find(s=>s[0]===filter.value)?.[2]||null;reset();};
  input.oninput=()=>{
    const word=input.value.trim().toLowerCase();
    if(!word){if(st.selection)select(st.selection,st.peer,false);else overview();return;}
    const found=directory.filter(c=>c.search.includes(word)).sort((a,b)=>
        Number(b.sym.toLowerCase()===word)-Number(a.sym.toLowerCase()===word));
    side.innerHTML='<div class="a-sub">Company search</div><h2>'+fmt(found.length)+' matches</h2><p>Across all sectors. Select a company to move to its headquarters.</p>';
    listRows(found);
  };
  input.onkeydown=e=>{
    if(e.key==='Enter'){e.preventDefault();select(matches[0]);}
    if(e.key==='Escape'){e.stopPropagation();e.preventDefault();input.value='';input.oninput();}
  };
  const ro=new ResizeObserver(resize);ro.observe(stage);
  const theme=new MutationObserver(()=>{colors();resize();request();});
  theme.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
  window.addEventListener('vnext:motion',()=>{spinState(false);request();},{signal});
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden){cancelAnimationFrame(rotation);rotation=0;last=0;}else request();
  },{signal});
  signal.addEventListener('abort',()=>{ro.disconnect();theme.disconnect();cancelAnimationFrame(rotation);},{once:true});
  colors();resize();spinState(false);volumeNote();
  const first=index.get(ctx.symbol);
  if(first)select(first,'',false);else overview();
  q('.a-atlas').dataset.ready='true';
}
