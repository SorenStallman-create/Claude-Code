// Bring new data into the live DOM synchronously. The old, already disposed
// view lives briefly in an inert, clipped compositor layer. No visual work
// needs to delay new prices, and the old canvas or SVG stays intact.
const referenceAttributes = 'fill stroke filter mask clip-path marker-start marker-mid marker-end href xlink:href style'.split(' ');
const urlRef = /url\(["']?#([^)"']+)["']?\)/g;
export function createDepth(root, content, reduced) {
  const retired = document.querySelector('.depth-outlet');
  const mark = document.querySelector('.depth-mark');
  let current, generation = 0;

  function clear(state) {
    if (state !== current) return;
    current = null;
    if (state.raf) cancelAnimationFrame(state.raf);
    if (state.primed) for (const key of ['transform','opacity','transform-origin']) state.primed.style.removeProperty(key);
    retired.replaceChildren();
    delete root.dataset.depth;
    delete root.dataset.depthKind;
    delete root.dataset.depthDir;
    delete root.dataset.depthDetail;
  }

  function cancel() {
    if (!current) return;
    const state = current;
    for (const film of state.films) film.cancel();
    clear(state);
  }

  function isolate(old) {
    // The old view is detached while the new one mounts. Rename only its
    // conflicting IDs and visual fragment references before attaching again.
    const live = new Set([...content.querySelectorAll('[id]')].map(node=>node.id));
    const changed = new Map();
    for (const node of old.querySelectorAll('[id]')) {
      if (!live.has(node.id)) continue;
      const id = node.id;
      node.id = 'depth-retired-' + generation + '-' + id;
      changed.set(id,node.id);
    }
    if (!changed.size) return;
    for (const node of old.querySelectorAll(referenceAttributes.map(name=>'['+name.replace(':','\\:')+']').join(','))) {
      for (const attr of referenceAttributes) {
        const before = node.getAttribute(attr);
        if (!before) continue;
        const after = before.replace(urlRef,(original,id)=>changed.has(id)?'url(#'+changed.get(id)+')':original);
        if (before !== after) node.setAttribute(attr,after);
        else if ((attr === 'href' || attr === 'xlink:href') && before[0] === '#' && changed.has(before.slice(1))) {
          node.setAttribute(attr,'#'+changed.get(before.slice(1)));
        }
      }
    }
  }

  function swap(update, {kind, direction} = {}) {
    cancel();
    const old = content.firstElementChild;
    if (!kind || reduced() || document.visibilityState === 'hidden' || !old?.animate) return update();
    const savedScroll = content.scrollTop;
    const focused = old.contains(document.activeElement);
    old.remove();
    update();
    const next = content.firstElementChild;
    if (!next || next === old || reduced()) return;
    if (focused) content.focus({preventScroll:true});

    const state = current = {films:[]}; generation++;
    root.dataset.depth = 'true';
    root.dataset.depthKind = kind;
    root.dataset.depthDir = direction;
    const style = getComputedStyle(root);
    const read = (prop) => style.getPropertyValue('--depth-'+prop).trim();
    const duration = parseFloat(read('ms'));
    const origin = read('origin');
    const animate = (node,key,frames,easing) => {
      const film = node.animate(frames,{duration,easing,fill:'both'});
      film.id = 'observatory-depth-' + key;
      state.films.push(film);
    };
    const play = () => {
      if (current !== state || reduced()) return;
      if (state.primed) for (const key of ['transform','opacity','transform-origin']) state.primed.style.removeProperty(key);
      state.primed = null;
      isolate(old);
      old.style.top = -savedScroll + 'px';
      retired.append(old);
      animate(old,'recede',[
        {opacity:.82,transform:'none',transformOrigin:origin},
        {opacity:.08,transform:read('out'),offset:.28},{opacity:0,transform:read('out'),offset:.52},
        {opacity:0,transform:read('out'),transformOrigin:origin},
      ],'cubic-bezier(.25,.62,.35,1)');
      animate(next,'settle',[
        {opacity:Number(read('alpha')),transform:read('in'),transformOrigin:origin},
        {opacity:1,transform:'none',transformOrigin:origin},
      ],read('ease'));
  
      const detail = read('detail').split(/\s+/);
      if (detail.length === 2) {
        root.dataset.depthDetail = 'true';
        animate(mark,'detail',[
          {opacity:0,transform:detail[0]}, {opacity:.55,offset:.24},
          {opacity:0,transform:detail[1]},
        ],'ease-out');
      }
      Promise.allSettled(state.films.map(film=>film.finished)).then(() => {
        // Explicitly cancel the fill so a finished transform cannot stay behind.
        if (current === state) cancel();
      });
    };
    // The new quote owns the first painted frame. Layered themes stage the
    // decorative old plane after that, while snap/slide already need one layer.
    if (!['absolute','swiss'].includes(root.dataset.theme)) {
      state.primed = next;
      next.style.transform = read('in');
      next.style.transformOrigin = origin;
      next.style.opacity = read('alpha');
      state.raf = requestAnimationFrame(() => {state.raf = requestAnimationFrame(play);});
    } else play();
  }

  return { cancel, swap };
}
