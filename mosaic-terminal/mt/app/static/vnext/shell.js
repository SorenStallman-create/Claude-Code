import '../titlebar.js';
import { icon } from './icons.js';
import { api, peek, isReplay } from './data.js';
import { mount as home } from './home.js';
import { createDepth } from './depth.js';

// One manifest: section order, sub-tabs, URL routing and keyboard hints all derive from this.
const SECTIONS = [
  { id:'home', name:'Home', tabs:[{id:'overview',title:'Overview',digit:'1',chord:'O'}, {id:'about',title:'About',chord:'A'}] },
  { id:'markets', name:'Markets', mod:'markets', tabs:[{id:'chart',title:'Chart',digit:'2',chord:'C'},{id:'forecast',title:'Forecast',digit:'3',chord:'F'},{id:'scout',title:'Scout',digit:'4',chord:'U'}] },
  { id:'map', name:'Map', mod:'map', tabs:[{id:'globe',title:'Constellation',digit:'5',chord:'G'},{id:'web',title:'Supply web',chord:'W'},{id:'graphs',title:'Atlas',chord:'V'}] },
];
const ROUTES = SECTIONS.flatMap((section) => section.tabs.map((tab) => ({ ...tab, section })));
const loads = { markets:() => import('./markets.js'), map:() => import('./map.js') };
const modules = new Map();
const pending = new Map();
const root = document.documentElement;
const content = document.getElementById('vnext-content');
const q = (s, el = document) => el.querySelector(s);
const all = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' })[c]);
const symbolOk = (s) => /^(?=.*[A-Z0-9])[A-Z0-9^.=\-]{1,12}$/.test(s);
const modHint = /Mac/.test(navigator.platform || '') ? '⌘ K' : 'Ctrl K';
const KEYS = { theme:'vnext.theme', quiet:'vnext.motion', symbol:'vnext.symbol' };
const get = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const save = (key, value) => { try { localStorage.setItem(key, value); } catch { /* session only */ } };
const safeSymbol = (value, fallback = 'QQQ') => { const s = String(value || '').toUpperCase(); return symbolOk(s) ? s : fallback; };
const symbolView = (id) => id === 'chart' || id === 'forecast' || id === 'scout' || id === 'globe' || id === 'graphs';
const rxSymbol = safeSymbol(get(KEYS.symbol));
const stage = { key:'', targetKey:'', targetSymbol:rxSymbol, section:null, route:null, symbol:rxSymbol, ctl:null, dispose:null, sequence:0 };
const lastViews = new Map();
const announcer = q('#vnext-announcer');
const replayNote = q('.shell-label');
if (isReplay) {
  replayNote.title = 'Historical replay. No figure here is a live quote.';
}
q('#vnext-jump kbd').textContent = modHint;
q('#vnext-jump').title = 'Jump (' + modHint + ')';
q('#vnext-theme').title = 'Choose theme (T)';


const THEMES = [
  ['cupertino','Cupertino','Frosted graphite · soft depth','#14181f','#e9f2ff'],
  ['absolute','Absolute','Brutalist grid · hard snap','#f3f1ea','#070707'],
  ['hud','HUD Node','Black console · cyan scan','#060708','#7fe2fe'],
  ['tape','Paper Tape','Warm ink · editorial columns','#eee8dc','#2c2a26'],
  ['aurora','Aurora','Navy horizon · quiet glow','#182440','#c0b2ff'],
  ['swiss','Swiss','Asymmetric grid · orange anchor','#f5f4ee','#a44121'],
  ['amber','Terminal Amber','Phosphor type · character grid','#242318','#f3d395'],
];
const systemMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
let localQuiet = get(KEYS.quiet) === 'off';
export const reduced = () => localQuiet || !!systemMotion?.matches;
const depth = createDepth(root,content,reduced);
function setMotion() {
  const quiet = reduced(), system = !!systemMotion?.matches, btn = q('#vnext-motion');
  if (quiet) {
    root.dataset.quiet = 'true'; depth.cancel(); modalFilm?.cancel(); menuFilm?.cancel();
    // Finish any finite decorative view animation before suppressing it; data must stay visible.
    for (const animation of document.getAnimations?.() || []) {
      try { if (animation.effect?.getTiming().iterations === Infinity) animation.cancel(); else animation.finish(); } catch { animation.cancel(); }
    }
  }
  else delete root.dataset.quiet;
  btn.setAttribute('aria-checked', String(!quiet)); btn.setAttribute('aria-disabled', String(system));
  btn.title = system ? 'Motion: Off in system settings' : quiet ? 'Motion: Off for Amon Sûl' : 'Motion: On';
  q('#vnext-motion-note').textContent = system ? 'Off in system settings. The workspace does not override that setting.' : quiet ? 'Off for Amon Sûl. Press to follow system settings.' : 'Follows system settings.';
  window.dispatchEvent(new CustomEvent('vnext:motion', {detail:{reduced:quiet}}));
}
function toggleMotion() {
  if (systemMotion?.matches) { announcer.textContent = 'Motion is off in system settings.'; return; }
  localQuiet = !localQuiet; save(KEYS.quiet, localQuiet ? 'off' : 'system'); setMotion();
}
function setTheme(id) {
  const theme = THEMES.find((t) => t[0] === id);
  if (!theme) return;
  depth.cancel(); root.dataset.theme = id; save(KEYS.theme, id);
  q('#vnext-theme').title = theme[1] + ' theme. Choose theme (T)';
  announcer.textContent = theme[1] + ' theme';
  window.dispatchEvent(new CustomEvent('vnext:theme',{detail:{theme:id}}));
}

// Keep the Home path free of Map and Markets CSS, including its parse and
// selector cost. Warm styles with their module and wait for both before mount.
const styles = new Map();
function stylesheet(mod) {
  if (!styles.has(mod)) {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = new URL('./' + mod + '.css', import.meta.url).href;
    styles.set(mod, new Promise((resolve,reject) => {
      link.onload = () => resolve();
      link.onerror = () => {
        link.remove();
        styles.delete(mod);
        reject(new Error('Could not load ' + mod + ' styles.'));
      };
    }));
    document.head.append(link);
  }
  return styles.get(mod);
}

function loader(mod) {
  if (modules.has(mod)) return Promise.resolve(modules.get(mod));
  if (!pending.has(mod)) {
    pending.set(mod, Promise.all([loads[mod](), stylesheet(mod)]).then(([{mount}]) => {
      if (typeof mount !== 'function') throw new Error('No view is available in this module.');
      modules.set(mod,mount); pending.delete(mod); return mount;
    }).catch((error) => { pending.delete(mod); throw error; }));
  }
  return pending.get(mod);
}
function parse() {
  const [id, part] = location.hash.slice(1).split('/');
  let symbol = stage.targetSymbol;
  if (part) { try { symbol = safeSymbol(decodeURIComponent(part),symbol); } catch { /* ignore a broken link */ } }
  const tab = ROUTES.find((entry) => entry.id === id);
  if (!tab && id) history.replaceState(null,'','#overview');
  return { tab:tab || ROUTES[0], symbol };
}
function href(tab,symbol = stage.symbol) {
  return '#' + tab.id + (symbolView(tab.id) ? '/' + encodeURIComponent(symbol) : '');
}
export function go(id, symbol) {
  const tab = ROUTES.find((x) => x.id === id);
  if (!tab) return;
  const destination = href(tab, safeSymbol(symbol, stage.targetSymbol));
  if (location.hash !== destination) history.pushState(null,'',destination);
  render();
}
function about({container}) {
  container.innerHTML = '<article class="shell-error"><p class="command-kicker">Home / Workspace</p><h1>About Amon Sûl</h1><p>A read-only market research workspace. Quotes, research and model records display their source and date. It does not place orders.</p><p class="about-controls"><button type="button" class="utility" data-about-help>Keyboard shortcuts</button><button type="button" class="utility" data-about-theme>Choose theme</button><button type="button" class="utility" data-about-home>Open Home</button></p></article>';
  q('[data-about-help]',container).onclick = openHelp;
  q('[data-about-theme]',container).onclick = openThemes;
  q('[data-about-home]',container).onclick = () => go('overview');
}
function syncNav(tab) {
  const sec = tab.section, index = SECTIONS.indexOf(sec) + 1;
  q('#vnext-coordinate').innerHTML = `<span>0${index}</span><i></i><span>${esc(sec.name)}</span>`;
  for (const node of all('#vnext-nav a[data-sec]')) {
    const nav = SECTIONS.find((s) => s.id === node.dataset.sec);
    const next = lastViews.get(nav.id) || ROUTES.find((r) => r.section === nav);
    node.href = href(next);
    if (nav === sec) node.setAttribute('aria-current','page'); else node.removeAttribute('aria-current');
  }
  q('#vnext-tabs').innerHTML = ROUTES.filter((r) => r.section === sec).map((r) => `<a href="${esc(href(r))}" data-view="${r.id}"${r.id === tab.id ? ' aria-current="page"' : ''}><span>${esc(r.title)}</span>${r.digit ? '<kbd aria-hidden="true">' + r.digit + '</kbd>' : ''}</a>`).join('');
  const tabStrip = q('#vnext-tabs'), home = q('[data-section-item="' + sec.id + '"]');
  home.append(tabStrip);

}
function focusOpen(el) { el?.focus({preventScroll:true}); }
function render() {
  const {tab,symbol} = parse();
  const key = tab.id + '/' + (symbolView(tab.id) ? symbol : '');
  if (key === stage.targetKey) return;
  stage.targetKey = key; stage.targetSymbol = symbol;
  depth.cancel();
  if (key === stage.key) return;
  const previous = stage.route, oldSection = stage.section;
  const kind = !previous ? '' : oldSection !== tab.section ? 'section' : previous.id !== tab.id ? 'view' : stage.symbol !== symbol ? 'symbol' : '';
  const direction = (kind === 'symbol' ? symbol.localeCompare(stage.symbol) < 0 : previous && ROUTES.indexOf(tab) < ROUTES.indexOf(previous)) ? 'back' : 'forward';
  const mount = tab.id === 'overview' ? home : tab.id === 'about' ? about : modules.get(tab.section.mod);
  depth.swap(() => { if (stage.targetKey === key) commit(tab,symbol,key,mount); }, {kind:mount ? kind : '',direction});
}
function commit(tab,symbol,key,mount) {
  stage.key = key; stage.route = tab; stage.section = tab.section; stage.symbol = symbol;
  if (symbolView(tab.id)) save(KEYS.symbol, symbol);
  lastViews.set(tab.section.id, tab);
  document.title = 'Amon Sûl · ' + tab.title;
  syncNav(tab);
  stage.ctl?.abort();
  if (typeof stage.dispose === 'function') { try { stage.dispose(); } catch (error) { console.warn('View cleanup',error); } }
  stage.dispose = null;
  const seq = ++stage.sequence, ctl = new AbortController(); stage.ctl = ctl;
  const container = Object.assign(document.createElement('div'),{className:'view-stage'});
  container.dataset.route = tab.id;
  content.replaceChildren(container); content.scrollTop = 0;
  const fail = (error) => {
    if (ctl.signal.aborted || seq !== stage.sequence) return;
    console.error('View could not mount',tab.id,error);
    container.innerHTML = `<article class="shell-error"><p class="command-kicker">${esc(tab.section.name)}</p><h1>${esc(tab.title)} couldn’t open</h1><p>No data was shown. Try this view again or return to Home.</p><p class="about-controls"><button type="button" class="utility" data-retry-view>Try again</button><button type="button" class="utility" data-home-view>Open Home</button></p></article>`;
    q('[data-retry-view]',container).onclick = () => { stage.targetKey = stage.key = ''; render(); };
    q('[data-home-view]',container).onclick = () => go('overview');
  };
  const enter = (mount) => {
    if (ctl.signal.aborted || seq !== stage.sequence) return;
    try { container.replaceChildren(); stage.dispose = mount({container,api,peek,go,route:tab.id,symbol,signal:ctl.signal,reduced}); }
    catch (error) { fail(error); return; }
  };
  if (mount) enter(mount);
  else {
    container.innerHTML = '<div class="boot-note" role="status">Opening ' + esc(tab.title) + '…</div>';
    loader(tab.section.mod).then(enter,fail);
  }
  announcer.textContent = tab.title;
}
function warm(el) {
  const section = SECTIONS.find((s) => s.id === el.dataset.sec) || ROUTES.find((r) => r.id === el.dataset.view)?.section;
  if (section?.mod) loader(section.mod).catch(() => {});
}
for (const nav of all('.primary-nav')) {
  nav.addEventListener('pointerover', (e) => { const el = e.target.closest('a'); if (el) warm(el); });
  nav.addEventListener('focusin', (e) => { const el = e.target.closest('a'); if (el) warm(el); });
  nav.addEventListener('click',(e) => {
    const el = e.target.closest('a'); if (!el || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button !== 0) return;
    const section = SECTIONS.find((s) => s.id === el.dataset.sec);
    const tab = section ? (lastViews.get(section.id) || ROUTES.find((r)=>r.section === section)) : ROUTES.find((r)=>r.id === el.dataset.view);
    if (!tab) return;
    e.preventDefault();
    if (nav.id === 'vnext-nav' && el.dataset.sec && !drawerOpen()) openDrawer(e.pointerType === 'touch' ? 'touch' : e.detail === 0 ? 'keyboard' : 'click',false);
    go(tab.id);
    if (el.dataset.view) closeDrawer(document.activeElement?.closest('#vnext-menu') != null);
  });
}
window.addEventListener('popstate',render);
window.addEventListener('hashchange',render);
q('.skip').addEventListener('click',(e) => { e.preventDefault(); focusOpen(content); });
q('.mast').addEventListener('click',(e) => { if (!e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey && e.button === 0) { e.preventDefault(); go('overview'); } });

// Drawer/command also honor the selected style while retaining one focus contract.
const chromeMotion = {
  cupertino:[200,245,'cubic-bezier(.21,1.08,.29,1)','perspective(1200px) translateX(-17px) rotateY(-5deg)','perspective(1200px) translateY(-4px) translateZ(-26px) rotateX(-4deg)'],
  absolute:[34,34,'steps(1,jump-end)','translateX(-8px)','translateY(-4px)'],
  hud:[175,215,'cubic-bezier(.16,.7,.25,1)','translateX(-16px)','translateY(-7px)'],
  tape:[225,255,'cubic-bezier(.21,.69,.31,1)','perspective(1200px) translateX(-14px) rotateY(-7deg)','perspective(1200px) rotateY(-8deg) translateX(7px)'],
  aurora:[220,280,'cubic-bezier(.2,.72,.25,1)','perspective(1200px) translateX(-15px) rotateY(-4deg)','perspective(1200px) translateZ(-18px) translateY(8px)'],
  swiss:[180,190,'cubic-bezier(.22,.8,.3,1)','translateX(-21px)','translateX(19px)'],
  amber:[175,200,'steps(2,jump-end)','translateX(-12px)','translateY(-5px)'],
};
function chromeFilm(element, mode) {
  if (reduced() || !element.animate) return null;
  const [drawerMs,commandMs,easing,drawerStart,commandStart] = chromeMotion[root.dataset.theme] || chromeMotion.cupertino;
  const drawer = mode === 'drawer', origin = drawer ? '0 48px' : '50% 10%';
  return element.animate([
    {opacity:.88,transform:drawer ? drawerStart : commandStart,transformOrigin:origin},
    {opacity:1,transform:'none',transformOrigin:origin},
  ],{duration:drawer ? drawerMs : commandMs,easing});
}

/* Collapsed icons stay in a fixed 48px rail. Expansion changes only the overlay width. */
const drawer = q('#vnext-menu'), menuTrigger = q('#vnext-menu-trigger');
const drawerOpen = () => drawer.dataset.expanded === 'true';
let enterTimer = 0, leaveTimer = 0, menuFilm = null, menuOpener = null, pointerWithin = false, hoverDismissed = false;
const cancelDwell = () => { clearTimeout(enterTimer); clearTimeout(leaveTimer); enterTimer = leaveTimer = 0; };
function openDrawer(method, setFocus = false) {
  cancelDwell();
  if (q('#vnext-command').open) return;
  if (method !== 'hover') menuOpener = document.activeElement;
  if (!drawerOpen()) {
    drawer.dataset.expanded = 'true';
    drawer.dataset.openedBy = method;
    menuTrigger.setAttribute('aria-expanded','true');
    menuTrigger.setAttribute('aria-label','Close navigation menu');
    menuFilm = chromeFilm(drawer,'drawer');
  } else if (method !== 'hover') drawer.dataset.openedBy = method;
  if (setFocus) focusOpen(q('#vnext-nav [data-sec][aria-current=page]') || q('#vnext-nav [data-sec]'));
}
function closeDrawer(restoreFocus = false, explicitDismiss = false) {
  cancelDwell();
  if (!drawerOpen()) return;
  if (explicitDismiss && pointerWithin) hoverDismissed = true;
  menuFilm?.cancel(); delete drawer.dataset.expanded; delete drawer.dataset.openedBy;
  menuTrigger.setAttribute('aria-expanded','false');
  menuTrigger.setAttribute('aria-label','Open navigation menu');
  if (restoreFocus) {
    const target = menuOpener?.isConnected && menuOpener !== document.body && !q('#vnext-tabs')?.contains(menuOpener) ? menuOpener : menuTrigger;
    focusOpen(target);
  }
  menuOpener = null;
}
drawer.addEventListener('pointerenter', (e) => {
  if (e.pointerType !== 'mouse' || e.buttons) return;
  pointerWithin = true;
  clearTimeout(leaveTimer); leaveTimer = 0;
});
drawer.addEventListener('pointermove', (e) => {
  // A cold document may acquire a stationary pointer at (0,0). That is not an intent to open.
  if (!e.isTrusted || e.pointerType !== 'mouse' || e.buttons) return;
  pointerWithin = true; clearTimeout(leaveTimer); leaveTimer = 0;
  if (!drawerOpen() && !enterTimer && !hoverDismissed) enterTimer = setTimeout(() => {
    enterTimer = 0;
    if (pointerWithin) openDrawer('hover');
  },130);
});
drawer.addEventListener('pointerleave', (e) => {
  if (e.pointerType !== 'mouse') return;
  pointerWithin = false; hoverDismissed = false;
  clearTimeout(enterTimer); enterTimer = 0;
  leaveTimer = setTimeout(() => { if (!pointerWithin && !['keyboard','touch'].includes(drawer.dataset.openedBy)) closeDrawer(drawer.contains(document.activeElement)); },210);
});
menuTrigger.onclick = (e) => {
  if (drawerOpen() && drawer.dataset.openedBy !== 'hover') closeDrawer(true,true);
  else openDrawer(e.pointerType === 'touch' ? 'touch' : e.detail === 0 ? 'keyboard' : 'click',e.detail === 0);
};
q('[data-close-menu]').onclick = () => closeDrawer(true,true);
drawer.addEventListener('keydown',(e) => {
  if (e.isComposing) return;
  if (e.key === 'Escape' && drawerOpen()) { e.preventDefault(); e.stopPropagation(); closeDrawer(true,true); return; }
  const move = { ArrowDown:1, ArrowUp:-1, Home:-100, End:100 }[e.key];
  if (!move || e.ctrlKey || e.metaKey || e.altKey) return;
  const links = all(drawerOpen() ? 'a[data-sec], #vnext-tabs a' : 'a[data-sec]',drawer);
  const i = links.indexOf(document.activeElement);
  if (i < 0) return;
  e.preventDefault(); focusOpen(links[Math.min(links.length-1,Math.max(0,i+move))]);
});
drawer.addEventListener('focusout', (e) => {
  if (drawerOpen() && !drawer.contains(e.relatedTarget) && !pointerWithin) closeDrawer(false);
});
document.addEventListener('pointerdown',(e) => {
  if (drawerOpen() && !drawer.contains(e.target)) closeDrawer(false);
},true);

/* Command scene: trusted actions, isolated input and exact ticker selection. */
const command = q('#vnext-command'), cmdContent = q('#vnext-command-content'), cmdTitle = q('#vnext-command-title');
let modalFilm = null, restore = null, dialogSeq = 0, cmdAbort = null;
function closeCommand(useFocus = true) {
  ++dialogSeq; cmdAbort?.(); cmdAbort = null; modalFilm?.cancel();
  if (command.open) command.close();
  if (useFocus && restore?.isConnected) focusOpen(restore);
}
function openCommand(title) {
  if (command.open) closeCommand(false); else restore = document.activeElement;
  if (drawerOpen()) closeDrawer(false);
  cmdTitle.textContent = title; cmdContent.replaceChildren();
  command.showModal();
  modalFilm = chromeFilm(command,'command');
}
q('[data-close-command]').onclick = () => closeCommand();
command.addEventListener('cancel',(e) => { e.preventDefault(); closeCommand(); });
command.addEventListener('keydown',(e) => {
  if (!e.isComposing && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeCommand(); }
});
command.addEventListener('click',(e) => {
  if (e.target !== command) return;
  const r = command.getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) closeCommand();
});
function symbolsQuery(text) {
  return symbolOk(text.toUpperCase()) && (text === text.toUpperCase() || text.length <= 4);
}
// Start the bundled directory on search intent. An archived view must never
// silently mix current symbols into an archived result.
let lookup, directoryLoad;
function loadDirectory() {
  if (isReplay) return Promise.resolve();
  return directoryLoad ??= import('../globe-data.js')
    .then(m => { lookup=m.searchCompanies; })
    .catch(() => { directoryLoad=null; });
}
q('#vnext-jump').addEventListener('pointerenter',loadDirectory);
q('#vnext-jump').addEventListener('focus',loadDirectory);

function openJump(onlySymbols = false) {
  openCommand(onlySymbols ? 'Find a company' : 'Jump to');
  cmdContent.innerHTML = `<label class="cmd-entry">${icon('jump')}<input type="search" role="combobox" aria-label="Symbol, company, or destination" aria-autocomplete="list" aria-controls="vnext-results" aria-expanded="true" spellcheck="false" autocomplete="off" id="vnext-search" maxlength="40" placeholder="${onlySymbols ? 'Company name or ticker' : 'Type a ticker, view or command'}"><button data-clear-query class="clear-query" type="button" aria-label="Clear search" hidden>Clear</button></label><ul class="cmd-results" role="listbox" aria-label="Results" id="vnext-results"></ul><p class="cmd-none" id="vnext-nohits" hidden>No matching command or symbol.</p><footer class="cmd-foot" aria-hidden="true"><span><kbd>↑ ↓</kbd> Select</span><span><kbd>Enter</kbd> Open</span><span><kbd>Esc</kbd> Close</span>${isReplay ? '<span class="console-replay">Archive fixture</span>' : ''}</footer>`;
  const inp = q('#vnext-search'), list = q('#vnext-results'), empty = q('#vnext-nohits'), clear = q('[data-clear-query]');
  clear.onclick = () => { inp.value = ''; change(); focusOpen(inp); };
  let options = [], sel = 0, request = 0, timer = 0, chosen = false;
  const token = dialogSeq;
  cmdAbort = () => { ++request; clearTimeout(timer); };
  loadDirectory();
  const symbolDest = () => ['chart','forecast','scout'].includes(stage.route?.id) ? stage.route.id : 'chart';
  const symItem = (sym,name,desc = 'Symbol') => ({ key:'ticker:'+sym, title:sym, desc:name || desc, run:() => go(symbolDest(),sym) });
  const recent = () => [...new Set([stage.symbol,'QQQ','QLD','SPY'])].map((sym) => symItem(sym,sym === stage.symbol ? 'Current symbol' : 'Index fund'));
  const navigation = [
    ...ROUTES.map((r) => ({key:'route:'+r.id,title:r.title,desc:r.section.name,digit:r.digit,chord:r.chord,run:() => go(r.id)})),
    {key:'theme',title:'Choose theme',desc:'Appearance',digit:'T',run:openThemes},
    {key:'motion',title:systemMotion?.matches ? 'Motion: off in system settings' : reduced() ? 'Motion: turn on' : 'Motion: turn off',desc:'Accessibility',run:toggleMotion},
    {key:'help',title:'Keyboard shortcuts',desc:'Help',digit:'?',run:openHelp},
  ];
  const run = () => {
    const item = options[sel];
    if (!item) return;
    closeCommand();
    item.run();
  };
  const select = (n, scroll = true) => {
    sel = Math.min(Math.max(n,0),options.length - 1);
    all('[role=option]',list).forEach((el,i) => el.setAttribute('aria-selected',String(i === sel)));
    const id = 'vnext-option-' + sel;
    if (options[sel]) {
      inp.setAttribute('aria-activedescendant',id);
      if (scroll) document.getElementById(id)?.scrollIntoView({block:'nearest'});
    } else inp.removeAttribute('aria-activedescendant');
  };
  const paint = (newOptions,previous = '') => {
    options = newOptions;
    list.innerHTML = options.map((item,i) => {
      const hints = [item.digit,'G '+(item.chord || '')].filter((k) => k && k !== 'G ');
      return `<li role="option" id="vnext-option-${i}" data-result="${i}" aria-selected="false"><span class="command-ind">${icon('arrow',12)}</span><b class="cmd-primary">${esc(item.title)}</b><span class="cmd-meta">${esc(item.desc || '')}</span><span class="cmd-keys">${hints.map((k) => '<kbd>' + esc(k) + '</kbd>').join(' ')}</span></li>`;
    }).join('');
    empty.hidden = !!options.length;
    select(previous ? options.findIndex((item) => item.key === previous) : 0, !!previous);
  };
  function change() {
    const text = inp.value.trim(), term = text.toLowerCase(), searchId = ++request;
    clearTimeout(timer); chosen = false; clear.hidden = !text;
    const methods = onlySymbols ? [] : navigation.filter((item) => !term || (item.title + ' ' + item.desc).toLowerCase().includes(term));
    const tick = text && symbolsQuery(text);
    const base = !text ? (onlySymbols ? recent() : navigation.slice(0,8).concat(recent())) :
      [...methods, ...(tick ? [symItem(text.toUpperCase(),'Typed ticker')] : [])];
    if (text.length < 2) return paint(base);
    let source = [];
    const show = () => {
      if (token !== dialogSeq || searchId !== request) return;
      const previous = chosen ? options[sel]?.key : '';
      const local = (lookup?.(text) || []).filter(x=>symbolOk(x.sym))
        .map(x=>symItem(x.sym,x.name + ' · directory'));
      const resolved = source.map(x=>symItem(x.sym,x.name));
      // Keep typed tickers and keyboard selections stable when a response arrives.
      const items = [...new Map([...base,...local,...resolved].map(r=>[r.key,r])).values()];
      const exact = items.find(x=>x.key === 'ticker:'+text.toUpperCase());
      if (exact && !tick) {
        items.splice(items.indexOf(exact),1);
        items.splice(methods.length,0,exact);
      }
      paint(items,previous);
    };
    show();
    if (!lookup && !isReplay) loadDirectory().then(show);
    timer = setTimeout(async () => {
      try {
        const env = await api('/api/search?q=' + encodeURIComponent(text));
        if (!env?.ok || !Array.isArray(env.data?.results)) return;
        source = env.data.results.filter(x=>symbolOk(String(x.sym))).slice(0,8);
        show();
      } catch { /* Bundled matches, typed symbols and view names remain usable. */ }
    },140);
  }
  inp.addEventListener('input',change);
  inp.addEventListener('keydown',(e) => {
    if (e.isComposing) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault(); chosen = true; select(sel + (e.key === 'ArrowDown' ? 1 : -1));
    } else if (e.key === 'Enter') { e.preventDefault(); run(); }
  });
  list.addEventListener('mousedown',(e) => { if (e.target.closest('[data-result]')) e.preventDefault(); });
  list.addEventListener('mousemove',(e) => {
    const hit = e.target.closest('[data-result]');
    if (hit) { chosen = true; select(Number(hit.dataset.result),false); }
  });
  list.addEventListener('click',(e) => {
    const hit = e.target.closest('[data-result]'); if (!hit) return;
    select(Number(hit.dataset.result),false); run();
  });
  change(); focusOpen(inp);
}
function openThemes() {
  openCommand('Choose theme');
  cmdContent.innerHTML = `<div class="theme-grid" aria-label="Themes">${THEMES.map(([id,name,label,bg,ink]) => `<button class="theme-choice" type="button" data-theme-id="${id}" aria-pressed="${root.dataset.theme === id}"><span class="theme-swatch" aria-hidden="true" style="--preview-bg:${bg};--preview-ink:${ink}">Aa</span><span><strong>${name}</strong><small>${label}</small></span><span aria-hidden="true">${root.dataset.theme === id ? '✓' : ''}</span></button>`).join('')}</div>`;
  const buttons = all('[data-theme-id]',cmdContent);
  focusOpen(q('[aria-pressed=true]',cmdContent));
  for (const [i,button] of buttons.entries()) {
    button.onclick = () => { setTheme(button.dataset.themeId); closeCommand(); };
    button.onkeydown = (e) => {
      const step = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-2,ArrowDown:2}[e.key];
      if (!step) return;
      e.preventDefault(); focusOpen(buttons[(i + step + buttons.length) % buttons.length]);
    };
  }
}
function openHelp() {
  openCommand('Keyboard shortcuts');
  cmdContent.innerHTML = `<div class="cmd-foot"><span>${esc(modHint)} · Jump</span><span>/ · Symbol search</span><span>M · Menu</span><span>T · Theme</span></div><ul class="cmd-results">${ROUTES.map((r) => `<li><span></span><b>${esc(r.title)}</b><span class="cmd-meta">${r.section.name}</span><span class="cmd-keys">${r.digit ? '<kbd>' + r.digit + '</kbd> ' : ''}<kbd>G</kbd> <kbd>${r.chord}</kbd></span></li>`).join('')}</ul>`;
  focusOpen(q('[data-close-command]'));
}
q('#vnext-jump').onclick = () => openJump();
q('#vnext-theme').onclick = openThemes;
q('#vnext-motion').onclick = toggleMotion;
if (systemMotion?.addEventListener) systemMotion.addEventListener('change',setMotion);
else systemMotion?.addListener?.(setMotion);
setMotion();
let chordUntil = 0;
document.addEventListener('keydown',(e) => {
  if (e.defaultPrevented || e.isComposing) return;
  const k = e.key.toUpperCase(), mod = e.metaKey || e.ctrlKey, typing = e.target?.closest?.('input, select, textarea, [contenteditable=true]');
  if (mod && k === 'K') {
    e.preventDefault(); chordUntil = 0;
    if (command.open) closeCommand(); else openJump();
    return;
  }
  if (e.key === 'Escape' && drawerOpen()) { e.preventDefault(); closeDrawer(drawer.contains(document.activeElement),true); chordUntil = 0; return; }
  if (e.key === 'Escape' || typing || mod || e.altKey || command.open) { chordUntil = 0; return; }
  const getRoute = (shortcut) => ROUTES.find((r) => r[shortcut] === k);
  const next = Date.now() < chordUntil ? getRoute('chord') : getRoute('digit');
  chordUntil = 0;
  if (next) { e.preventDefault(); closeDrawer(false); go(next.id); focusOpen(content); return; }
  if (k === 'G') { chordUntil = Date.now() + 1400; return; }
  if (k === 'M') { e.preventDefault(); drawerOpen() ? closeDrawer(true,true) : openDrawer('keyboard',true); return; }
  if (k === 'T') { e.preventDefault(); openThemes(); return; }
  if (k === '/' || k === '?') { e.preventDefault(); k === '/' ? openJump(true) : openHelp(); }
});
render();

