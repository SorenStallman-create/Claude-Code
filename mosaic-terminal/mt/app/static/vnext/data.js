// Read-only adapter. Archive, offline, synthetic, and ordinary data must never share a cache.
export const isReplay = new URLSearchParams(location.search).get('replay') === '1';
const key = 'mosaic.vnext.' + (isReplay ? 'archive.' : 'market.');
const cache = new Map(), inflight = new Map();
const routeAllowlist = new Set(['bars','search','forecast','forward','globe/links']);
const ttl = 10000;
const clone = x => typeof structuredClone==='function' ? structuredClone(x) : JSON.parse(JSON.stringify(x));
function validPath(path) {
  if (typeof path !== 'string' || !/^\/api\/(?:[a-z_]+|globe\/links)(?:\?[^#]*)?$/.test(path)) return false;
  const url=new URL(path,location.href);
  return url.origin===location.origin && !url.hash && routeAllowlist.has(url.pathname.slice(5)) && url.pathname.startsWith('/api/');
}
function safe(env) {
  return !!(env && env.ok===true && env.data!=null && (env.fixture===true)===isReplay && (isReplay||(!env.data?.fixture&&!env.data?.archive&&!env.archive&&!/archive|fixture|replay/i.test(String(env.source||'')))) &&
    !/mock|synthetic/i.test(String(env.source||'')) && !env.data?.mock);
}
function recall(path) {
  if (!validPath(path)) return null;
  let obj = cache.get(path);
  if (!obj && path.startsWith('/api/bars?')) {
    try { obj=JSON.parse(sessionStorage.getItem(key+path)); } catch { return null; }
    if (obj && safe(obj.env)) cache.set(path,obj);
  }
  if (!obj || !safe(obj.env) || !Number.isFinite(obj.t)) return null;
  const age=Date.now()-obj.t;
  if (age<0 || age>86400000) return null;
  return obj;
}
function keep(path,env) {
  if (env.stale||env.offline||env.data?.stale||!safe(env)||path.startsWith('/api/search?')) return;
  const obj={env,t:Date.now()};
  cache.set(path,obj);
  if (cache.size>100) cache.delete(cache.keys().next().value);
  // Persist only bounded, public price bars in this tab, not searches, holdings or account data.
  if (/^\/api\/bars\?sym=[A-Z0-9.^=-]{1,12}&range=3mo$/.test(path)) {
    try {sessionStorage.setItem(key+path,JSON.stringify(obj));} catch { /* in-memory fallback */ }
  }
}
export function peek(path) {
  const hit=recall(path);
  if (!hit) return null;
  const env=clone(hit.env);
  env.cachedAt=hit.t;
  if (Date.now()-hit.t>=ttl) env.stale=true;
  return env;
}
async function network(path) {
  const c=new AbortController(), timer=setTimeout(()=>c.abort(),15000);
  try {
    // Replay routes do not exist on a normal server. Appending ?replay=1 to a
    // production URL must never read an account or fall through to live services.
    const endpoint=isReplay ? path.replace('/api/','/api/vnext_archive/') : path;
    const response=await fetch(endpoint,{method:'GET',credentials:'omit',redirect:'error',signal:c.signal});
    if(!response.ok) throw Error('Data unavailable (HTTP '+response.status+').');
    const env=await response.json();
    if (!env.ok) throw Error(typeof env.error==='string'?env.error:'Data unavailable.');
    if (!safe(env)) throw Error(isReplay?'This endpoint did not return archived data.':'Unexpected fixture or invalid response.');
    keep(path,env);return env;
  } finally { clearTimeout(timer); }
}
export async function api(path,{force=false}={}) {
  if(!validPath(path)) throw Error('This data endpoint is not available in read-only vNext.');
  const hit=recall(path);
  if (!force&&hit&&Date.now()-hit.t<ttl) return clone(hit.env);
  if (!inflight.has(path)) inflight.set(path,network(path).finally(()=>inflight.delete(path)));
  // No implicit stale fallback: callers choose how to label/reveal an older copy via peek().
  return clone(await inflight.get(path));
}

