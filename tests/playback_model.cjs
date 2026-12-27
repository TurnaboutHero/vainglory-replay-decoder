'use strict';
// Pure embedded reader model. No browser, renderer or replay client.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { readIndex } = require('../vg/decoder_v2/record_playback/player.js');
const { data, rows, windows, traces } = JSON.parse(fs.readFileSync(0, 'utf8'));
const model = readIndex(data);
function sorted(map) {
  return Array.from(map).sort(([a],[b]) => String(a)<String(b) ? -1 : String(a)>String(b) ? 1 : 0);
}
for (const [n, part, index, byte, tick, tie, before, after] of rows) {
  const p = model.locate(n);
  assert.deepEqual([p.section,p.index,p.offset,p.g,p.tie], [part,index,byte,tick,tie]);
  assert.equal(model.address('tick', tick+':'+tie), n);
  assert.equal(model.address('part', part+':'+index), n);
  assert.equal(model.step(n,'row',-1), n===0 ? null : n-1);
  assert.equal(model.step(n,'tick',1), p.end===rows.length ? null : p.end);
  assert.equal(model.address('tick', tick+':'+(p.end-p.first)), null);
  assert.deepEqual(sorted(model.state(n,true)), before);
  assert.deepEqual(sorted(model.state(n)), after);
  assert.equal(model.find(n,'opaque','all'), !p.form.typed_fields);
  assert.equal(model.find(n,'pools','all'),
               Object.keys(data.rows[n]||{}).some(key=>key.endsWith('.pool_candidate')));
}
for (const [origin,expected] of Object.entries(traces)) {
  assert.deepEqual(model.trace(Number(origin)),expected);
}
assert.throws(()=>model.trace(0));
for (const expected of windows) {
  const w = model.windowAt(expected.axis,expected.second);
  for (const key of Object.keys(w)) assert.deepEqual(w[key],expected[key]);
}
assert.equal(model.address('row','-1'),null);
assert.equal(model.address('row','0:1'),null);
assert.equal(model.address('part','0:-1'),null);
assert.equal(model.address('tick','4.5'),null);
assert.equal(model.address('part','0:9999999999999999999'),null);
assert.throws(()=>model.locate(rows.length));
assert.throws(()=>model.state(-1));
data.parts[0].framed++;
assert.throws(()=>readIndex(data));
