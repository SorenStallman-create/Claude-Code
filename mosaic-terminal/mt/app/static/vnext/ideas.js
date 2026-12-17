// A read-only methods notebook. No trial, portfolio, or forecast inputs are
// embedded here. The gate is the evidence required, not a study result.
const stages=['Data','Rules','Coded','Backtest','Validate','Live'];
const studies=[
  {title:'Cross-asset trend',stage:0,problem:'Independent history',question:'Can trend rules reduce portfolio losses?',
    answer:'A new lookback does not turn a familiar historical period into an independent test.',
    next:'Reserve an untouched period and verify each instrument’s costs.'},
  {title:'Earnings revisions',stage:0,problem:'Publication times',question:'Do revised earnings estimates move prices later?',
    answer:'Reconstructed estimates can reflect information not yet public on the trade date.',
    next:'Obtain dated estimate versions, release times and delisting records.'},
  {title:'Managed futures',stage:4,problem:'Matched controls',question:'Can managed futures limit losses more than Treasury bills?',
    answer:'Compare the same portfolio with either a managed-futures sleeve or bills. Keep weights and trading dates matched.',
    next:'Require multiple independent stress periods and a full accounting of trading costs.',evidence:'hedge'},
  {title:'Risk parity',stage:1,problem:'Mandate definition',question:'Who must trade when risk contributions drift?',
    answer:'A rule about capital weights is not necessarily a rule about risk contributions.',
    next:'Identify the affected investor, exact mandate and timing of any rebalance.'},
  {title:'Volatility curve',stage:1,problem:'Market-close timing',question:'Does volatility pricing identify pressure on equities?',
    answer:'A late index release can include information unavailable at the equity close.',
    next:'Reconcile timestamps and establish the reason for related equity flows.'},
  {title:'Spin-offs',stage:0,problem:'Complete price paths',question:'Do spun-off shares recover after initial selling?',
    answer:'Missing prices and delistings can systematically exclude difficult outcomes.',
    next:'Collect all original event notices and verify the first tradable dates.'},
  {title:'Index deletions',stage:0,problem:'Event notices',question:'Do removals create temporary imbalances?',
    answer:'A calendar alone does not identify which companies left the index or when investors knew it.',
    next:'Use original membership notices and distinguish migrations from true removals.'},
  {title:'Risk estimates',stage:4,problem:'Independent evaluation',question:'Do risk intervals cover unseen outcomes?',
    answer:'A forecast must be issued before its outcome. Coverage improves mechanically if the interval widens.',
    next:'Compare coverage, interval width and tail errors on matched future observations.',evidence:'bands'}
].map(s=>({...s,status:'Unproven'}));
const id=i=>String(i+1).padStart(2,'0');
const frame=(title,sub,actions,content,source)=>`<section class="ix" data-ready="true" aria-labelledby="ix-title">
<header class="ix-head"><div><h1 id="ix-title">${Array.from(title).map((c,i)=>/[A-Za-z]/.test(c)?'<span class="ix-char" style="--i:'+i+'">'+c+'</span>':c).join('')}</h1><p>${sub}</p></div>${actions}</header>
${content}<footer class="ix-foot">${source}</footer></section>`;
let selected=2,study='hedge';
function wire(root,select,hover=false){
  const items=[...root.querySelectorAll('[data-study]')];
  for(const button of items){
    const i=+button.dataset.study;
    button.onclick=()=>select(i,true);
    if(hover){button.onpointerenter=()=>select(i,false);button.onfocus=()=>select(i,false);}
    button.onkeydown=e=>{
      if(!['ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
      const j=e.key==='Home'?0:e.key==='End'?items.length-1:
        (i+(['ArrowLeft','ArrowUp'].includes(e.key)?-1:1)+items.length)%items.length;
      e.preventDefault();e.stopPropagation();items[j].focus({preventScroll:true});select(j,true);
    };
  }
}
function research(ctx){
  const v=ctx.container;
  const steps=stages.map((name,i)=>{
    const group=studies.filter(s=>s.stage===i);
    return `<div class="ix-step" data-step="${i}"><span class="ix-stamp">${name}</span>
      <div class="ix-node" title="${group.length} studies at this gate">${group.map(s=>`<i data-dot="${studies.indexOf(s)}"></i>`).join('')}</div>
      <span class="ix-count">${group.length?group.length+' here':'None'}</span></div>`;
  }).join('');
  const rows=studies.map((s,i)=>`<button data-study="${i}" aria-pressed="${i===selected}" class="ix-row">
    <span class="ix-number">${id(i)}</span><b>${s.title}</b><span class="ix-gate">${stages[s.stage]}</span>
    <span class="ix-problem">${s.problem}</span><span class="ix-status ${''}">${'◇'} ${s.status}</span>
    </button>`).join('');
  v.innerHTML=frame('Research methods','Choose a question to see what evidence it needs.',
    `<div class="ix-verdict"><strong>0</strong><span>of ${studies.length} methods<br>cleared for live use</span></div>`,
    `<div class="ix-rail" aria-label="Current gate counts. Gates shown are not approvals.">${steps}</div>
      <div class="ix-body"><div class="ix-table"><div class="ix-keys"><span>Ref</span><span>Study</span><span class="ix-gate">Gate</span><span class="ix-problem">Constraint</span><span>Verdict</span></div>
      <div class="ix-rows" role="group" aria-label="Select a study. Up and down step through studies.">${rows}</div></div>
        <article class="ix-dossier" aria-live="polite" aria-atomic="true"></article></div>`,
    `<span>Mosaic · methods only · no results attached</span><span>Stages show the current hurdle, not an approval</span>`);
  const panel=v.querySelector('.ix-dossier');
  let anim;
  const cancel=()=>{anim?.cancel();anim=null;};
  window.addEventListener('vnext:motion',cancel,{signal:ctx.signal});
  ctx.signal.addEventListener('abort',cancel,{once:true});
  function show(i,move){
    const row=studies[i],prev=studies[selected].stage;
    const old=v.querySelector('[data-dot="'+selected+'"]');
    const a=old.getBoundingClientRect();
    selected=i;
    for(const el of v.querySelectorAll('[data-study]'))el.setAttribute('aria-pressed',String(+el.dataset.study===i));
    for(const el of v.querySelectorAll('[data-step]'))el.classList.toggle('is-chosen',+el.dataset.step===row.stage);
    for(const el of v.querySelectorAll('[data-dot]'))el.classList.toggle('is-chosen',+el.dataset.dot===selected);
    panel.innerHTML=`<div class="ix-meta">${id(i)} / ${stages[row.stage]} <span class="${''}">${row.status}</span></div>
      <h2>${row.question}</h2><p>${row.answer}</p>
      <h3>What’s missing</h3><p>${row.next}</p>
      ${row.evidence?'<button class="ix-cta">Evidence requirements →</button>':''}
      <div class="ix-source">Methods only · no results attached</div>`;
    const action=panel.querySelector('.ix-cta');
    if(action)action.onclick=()=>{study=row.evidence;ctx.go('check');};
    cancel();
    if(move&&prev!==row.stage&&!ctx.reduced()&&document.documentElement.dataset.theme!=='amber'){
      const marked=v.querySelector('[data-dot="'+i+'"]'),b=marked.getBoundingClientRect();
      const theme=document.documentElement.dataset.theme,flat=['swiss','absolute','hud'].includes(theme);
      const timing={cupertino:340,absolute:32,hud:250,tape:325,aurora:360,swiss:270};
      anim=marked.animate([{transform:'translate('+(a.x-b.x)+'px,'+(a.y-b.y)+'px)'},
        {transform:flat?'translate('+(a.x-b.x)*.5+'px,'+(a.y-b.y)*.5+'px)':'perspective(300px) translateX('+(a.x-b.x)*.5+'px) translateZ(70px)'},
        {transform:'none'}],{duration:timing[theme]||300,easing:theme==='absolute'?'steps(1,end)':getComputedStyle(marked).getPropertyValue('--ease').trim()||'ease-out'});
    }
  }
  wire(v.querySelector('.ix-rows'),show);show(selected,false);
}
function evidence(ctx){
  const v=ctx.container;
  function draw(){
    const hedge=study==='hedge',record=hedge?studies[2]:studies[7];
    const options=`<div class="ix-seg" role="group" aria-label="Evidence method">
      <button data-test="hedge" aria-pressed="${hedge}">Crash hedge</button><button data-test="bands" aria-pressed="${!hedge}">Risk calibration</button></div>`;
    const checks=hedge?[
      ['Define the comparison','Keep the asset mix and rebalance dates the same except for the hedge under test.'],
      ['Lock stress windows','Identify the benchmark and define stress periods before viewing the hedge results.'],
      ['Compare net outcomes','Deduct trading costs and fees. Report both the typical result and adverse cases.']
    ]:[
      ['Freeze the issued forecast','Store the band and its publication time before the evaluation period starts.'],
      ['Match eligible dates','Compare the proposed model with a simple reference on identical observations.'],
      ['Check width and coverage','Measure missed extremes and interval widths together, not coverage alone.']
    ];
    v.innerHTML=frame('Evidence requirements',record.question,options,
      `<div class="ix-proof ix-hedge"><article class="ix-chart">
        <div class="ix-finding"><div><b>Results unavailable</b><p>This preview contains methods, not validated outcomes.</p></div></div>
        ${checks.map(([label,body])=>'<h3>'+label+'</h3><p class="ix-note">'+body+'</p>').join('')}
      </article><aside class="ix-dossier" aria-live="polite"><div class="ix-meta">${record.title} <span>◇ Unproven</span></div>
      <h2>${record.question}</h2><p>${record.answer}</p><h3>What’s missing</h3><p>${record.next}</p>
      <div class="ix-source">A method is not a trading signal.</div></aside></div>`,
      '<span>Mosaic · methods only · no results attached</span><button class="ix-back">← All methods</button>');
    for(const button of v.querySelectorAll('[data-test]'))button.onclick=()=>{study=button.dataset.test;draw();v.querySelector('[data-test="'+study+'"]').focus({preventScroll:true});};
    v.querySelector('.ix-back').onclick=()=>{selected=hedge?2:7;ctx.go('picks');};
  }
  draw();
}
export function mount(ctx){if(ctx.route==='picks')research(ctx);else if(ctx.route==='check')evidence(ctx);}

