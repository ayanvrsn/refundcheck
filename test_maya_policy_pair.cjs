const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(__dirname + '/index.html', 'utf8');
const start = source.indexOf('async function fetchReport(');
const end = source.indexOf('async function checkRequest(', start);
assert(start >= 0 && end > start);

const baseline = { refundTxid: 'example', zats: 400000, received: true, shielded: true,
  providerPrivate: false, requireProviderPrivate: false, passed: true };
const strict = { ...baseline, requireProviderPrivate: true, passed: false };

function moduleWith(fetch) {
  return vm.runInNewContext(source.slice(start,end) + '\n({fetchMayaPolicyPair,compareMayaPolicies})', {fetch});
}

test('both API calls differ only by policy and preserve selected export', async () => {
  const inputs = [];
  const mod = moduleWith(async (url, req) => {
    assert.equal(url, '/api/demo/maya');
    const payload = JSON.parse(req.body);
    inputs.push(payload);
    return { ok:true, json: async () => payload.requireProviderPrivate ? strict : baseline };
  });
  const report = await mod.fetchMayaPolicyPair('/api/demo/maya', {requireProviderPrivate:true,adjustReceipt:false});
  assert.deepEqual(inputs, [
    {requireProviderPrivate:false,adjustReceipt:false},
    {requireProviderPrivate:true,adjustReceipt:false},
  ]);
  assert.equal(report.passed,false);
  assert.equal(report.pair.baselinePassed,true);
  assert.equal(report.pair.strictPassed,false);
});

test('different transaction or amount does not get a combined verdict', () => {
  const { compareMayaPolicies } = moduleWith();
  assert.equal(compareMayaPolicies(baseline,{...strict,refundTxid:'different'}),null);
  assert.equal(compareMayaPolicies(baseline,{...strict,zats:399999}),null);
});

test('a failed request does not produce a partial verdict', async () => {
  const { fetchMayaPolicyPair } = moduleWith(async (_url, req) => {
    const p=JSON.parse(req.body);
    return p.requireProviderPrivate
      ? {ok:false,json:async()=>({error:'receipt mismatch'})}
      : {ok:true,json:async()=>baseline};
  });
  await assert.rejects(fetchMayaPolicyPair('/api/demo/maya',{requireProviderPrivate:false,adjustReceipt:true}),
    /receipt mismatch/);
});
