// A fixed data plane and a separate, finite emphasis plane. Never animate prices
// through invented intermediate values; roll only the actual previous and latest closes.
let firstHome = true;
const theme = () => document.documentElement.dataset.theme;
const profile = () => {
  const id = theme();
  return {
    snap:id==='absolute', flat:id==='swiss', paper:id==='tape', hud:id==='hud', amber:id==='amber',
    duration:({absolute:32,swiss:300,hud:270,tape:360,aurora:420,amber:280})[id] || 340,
    easing:({absolute:'steps(1,start)',swiss:'cubic-bezier(.16,.87,.22,1)',hud:'cubic-bezier(.22,.8,.4,1)',tape:'cubic-bezier(.24,.9,.34,1)',aurora:'cubic-bezier(.2,.62,.27,1)',amber:'steps(7,end)'})[id] || 'cubic-bezier(.2,1.13,.37,1)'
  };
};

export function mountDepth(root, reduced) {
  const q = s => root.querySelector(s);
  const stage = q('.h-hero'), plate = q('.h-lead'), floor = q('.h-depth-base'), glass = q('.h-glass');
  const light = q('.h-light'), dial = q('.h-sheen'), readout = q('#home-price'), ray = q('.h-ray');
  const aperture = q('.h-aperture'), ink = q('.h-ink'), figure = q('.h-roll'), previous=q('.h-previous'), link=q('.h-btn');
  const ctl = new AbortController(), options = { signal: ctl.signal };
  const films = new Map();
  let hot = false, mouseHere = false, raf = 0, point = null, rect, disposed = false;
  const quiet = () => disposed || reduced() || !plate.animate;

  function play(node,frames,duration,easing,tag,props='transform') {
    if (!node || quiet()) return;
    films.get(node)?.cancel();
    node.style.willChange=props;
    const film=node.animate(frames,{duration,easing});
    film.id='home-'+tag;
    films.set(node,film);
    const done=()=>{
      if(films.get(node)!==film)return;
      node.style.removeProperty('will-change');
      films.delete(node);
    };
    film.onfinish=film.oncancel=done;
    return film;
  }
  function clearAll() {
    cancelAnimationFrame(raf);raf=0;
    for (const [node,film] of films) { film.cancel();node.style.removeProperty('will-change'); }
    films.clear();
    for (const node of [plate,floor,glass,light,dial,readout,ray,link]) {
      node?.style.removeProperty('transform');node?.style.removeProperty('opacity');
    }
    hot=false;mouseHere=false;point=null;delete root.dataset.lifted;
  }
  function change(node,to,tag,duration,curve) {
    if(!node||quiet())return;
    const computed=getComputedStyle(node);
    const from = Object.fromEntries(Object.keys(to).map(prop=>[prop,computed[prop]]));
    Object.assign(node.style,to);
    play(node,[from,to],duration,curve,tag,Object.keys(to).join(', '));
  }
  function completeIntro() {
    for (const n of [aperture,ink,figure,previous])films.get(n)?.finish();
  }
  function show(enabled) {
    if(enabled===hot||quiet())return;
    hot=enabled;
    const {duration,easing,snap,flat,paper,hud,amber}=profile();
    const time=snap?32:enabled?duration:250, ease=snap?'steps(1,start)':enabled?easing:'cubic-bezier(.18,.8,.31,1)';
    if(enabled)root.dataset.lifted='true';else delete root.dataset.lifted;
    const lens=paper?'perspective(1200px) translateZ(16px) rotateY(-3.6deg)':
      flat||snap||hud||amber?'none':
      'perspective(1200px) translateZ(28px) rotateX(2.1deg) rotateY(-1.7deg)';
    const pose=flat?'translate3d(6px,0,0)':snap?'translate3d(-4px,-4px,0)':
      hud?'translate3d(0,-2px,0)':'translate3d(0,-4px,0)';
    change(plate,{transform:enabled?pose:'none'},'lift',time,ease);
    change(floor,{transform:enabled?'translate3d(4px,6px,0) scale(1.009)':'none',opacity:enabled?'1':'.36'},'contact',time,ease);
    change(glass,{transform:enabled?lens:'none',opacity:enabled||snap?'1':flat?'.3':theme()==='cupertino'?'.88':hud?'.65':'.48'},'edge',time,ease);
    change(light,{opacity:enabled?'.96':'.56'},'glow',time,ease);
    if(enabled&&theme()==='cupertino')play(ray,[
      {transform:'translateX(-92%)',opacity:0},{opacity:1,offset:.36},
      {transform:'translateX(130%)',opacity:0}],335,'cubic-bezier(.18,.55,.5,1)','reflection','transform, opacity');
    if(enabled&&hud)play(dial,[{transform:'translateY(-100%)',opacity:0},{opacity:.9,offset:.43},{transform:'translateY(100%)',opacity:0}],300,'linear','scan','transform, opacity');
    if(!enabled) {
      cancelAnimationFrame(raf); raf=0;point=null;
      for(const node of [dial,readout,link])change(node,{transform:'none'},'rest',time,ease);
    }
  }
  function sample(){
    raf=0;if(!point||quiet()||!hot)return;
    const {snap,flat,paper,hud}=profile();
    if(flat||snap)return;
    const u=point.x,v=point.y;
    readout.style.transform='translate3d(' + Math.round(u*3)+'px,'+Math.round(v*2)+'px,0)';
    if(!hud)dial.style.transform='translate3d('+(u*4).toFixed(2)+'px,'+(v*3).toFixed(2)+'px,0)';
    if(point.button) {
      const b=link.getBoundingClientRect();
      const dx=Math.max(-3,Math.min(3,(point.clientX-b.x-b.width/2)*.08));
      const dy=Math.max(-2,Math.min(2,(point.clientY-b.y-b.height/2)*.14));
      link.style.transform='translate3d('+dx.toFixed(2)+'px,'+dy.toFixed(2)+'px,0)';
    }else if(link.style.transform&&link.style.transform!=='none')change(link,{transform:'none'},'release',180,'ease-out');
  }
  function pointAt(e){
    if(e.pointerType==='touch'||quiet()||!mouseHere)return;
    if(!rect)rect=stage.getBoundingClientRect();
    point={x:Math.max(-1,Math.min(1,2*(e.clientX-rect.left)/rect.width-1)),
      y:Math.max(-1,Math.min(1,2*(e.clientY-rect.top)/rect.height-1)),
      clientX:e.clientX,clientY:e.clientY,button:link.contains(e.target)};
    if(!raf)raf=requestAnimationFrame(sample);
  }
  stage.addEventListener('pointerenter',e=>{
    if(e.pointerType==='touch'||quiet())return;
    mouseHere=true;rect=stage.getBoundingClientRect();show(true);pointAt(e);
  },options);
  stage.addEventListener('pointermove',pointAt,options);
  stage.addEventListener('pointerleave',()=>{
    mouseHere=false;if(!stage.matches(':focus-within'))show(false);
  },options);
  stage.addEventListener('focusin',()=>{completeIntro(); show(true);},options);
  stage.addEventListener('focusout',e=>{if(!mouseHere&&!stage.contains(e.relatedTarget))show(false);},options);
  stage.addEventListener('pointerdown',completeIntro,options);
  window.addEventListener('resize',()=>{rect=null;},options);
  window.addEventListener('vnext:motion',clearAll,options);
  window.addEventListener('vnext:theme',clearAll,options);
  if(firstHome&&!quiet()){
    const {easing,snap,flat,amber,hud,paper}=profile();
    // Matched translations expose the real path behind a moving aperture. Its
    // vertices never slide in price or time. Neither mask nor SVG is repainted.
    const draw=snap?'steps(1,start)':hud?'steps(32,end)':flat?'cubic-bezier(.16,.8,.28,1)':amber?'steps(16,end)':'cubic-bezier(.32,.54,.26,1)';
    const speed=snap?32:hud?315:flat?275:paper?380:amber?245:theme()==='aurora'?445:410;
    play(aperture,[{transform:'translateX(-97%)'},{transform:'none'}],speed,draw,'aperture');
    play(ink,[{transform:'translateX(97%)'},{transform:'none'}],speed,draw,'ink');
    if(amber){
      const text=q('.h-story>span>span');
      if(text&&!/\d/.test(text.textContent)){
        const curve='steps('+Math.max(1,text.textContent.length)+',end)';
        play(text.parentElement,[{transform:'translateX(-100%)'},{transform:'none'}],395,curve,'print-window');
        play(text,[{transform:'translateX(100%)'},{transform:'none'}],395,curve,'print-text');
      }
    }
    if(hud)play(dial,[{transform:'translateY(-50%)',opacity:0},{opacity:.72,offset:.31},{transform:'translateY(50%)',opacity:0}],305,'linear','scan','transform, opacity');
    if(!amber&&figure?.dataset.direction && figure.dataset.direction!=='flat'){
      const axis=figure.dataset.direction==='up'?1:-1;
      const duration=snap?32:285;
      const roll=snap?'steps(1,start)':'cubic-bezier(.2,.72,.35,1)';
      play(figure,[{transform:'translateY('+(axis*35)+'%)',opacity:0},
        {opacity:0,offset:.22},{transform:'none',opacity:1}],duration,roll,'price','transform, opacity');
      play(previous,[{transform:'none',opacity:1},{transform:'translateY('+(-axis*42)+'%)',opacity:0,offset:.22},
        {transform:'translateY('+(-axis*42)+'%)',opacity:0}],duration,roll,'prior','transform, opacity');
    }
  }
  firstHome=false;
  return () => {disposed=true;ctl.abort();clearAll();};
}

