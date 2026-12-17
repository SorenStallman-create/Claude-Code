"""No pre-migration browser forecast may survive an outage as a trusted quote."""
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_forecast_cache_namespace():
    script = r"""
import assert from 'node:assert/strict';
const path = '/api/forecast?sym=QQQ&h=21', bars = '/api/bars?sym=QQQ&range=3mo';
const stored = new Map();
globalThis.location = { search: '' };
globalThis.localStorage = {
  get length() { return stored.size; }, key: i => [...stored.keys()][i],
  getItem: k => stored.get(k) ?? null,
  setItem: (k, v) => stored.set(k, v), removeItem: k => stored.delete(k)
};
for (const prefix of ['mosaic.c.', 'mosaic.m.']) {
  stored.set(prefix + path, JSON.stringify({t: Date.now(), env: {ok:true, data:{price:123.45}}}));
  stored.set(prefix + bars, JSON.stringify({t: Date.now(), env: {ok:true, data:{close:[1,2,3]}}}));
}
globalThis.fetch = async () => { throw new TypeError('offline'); };
const {peek,api} = await import('./api.js');
assert.equal(await peek(a => a(path)), null);
await assert.rejects(api(path), /server unreachable/);
assert.deepEqual((await api(bars)).data.close, [1,2,3]);
const real = await import('./cache.js');
real.put(path, {ok:true,data:{price:200}});
location.search = '?mock=1';
const mock = await import('./cache.js?demo');
assert.equal(mock.get(path), null);
assert.deepEqual(mock.get(bars).env.data.close, [1,2,3]);
mock.put(path, {ok:true,data:{price:300}});
assert.equal((await import('./cache.js?demo-reload')).get(path).env.data.price, 300);
location.search = '';
assert.equal((await import('./cache.js?real-reload')).get(path).env.data.price, 200);
"""
    static = Path(__file__).resolve().parents[1] / "mt" / "app" / "static"
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=static, check=True, timeout=15)
