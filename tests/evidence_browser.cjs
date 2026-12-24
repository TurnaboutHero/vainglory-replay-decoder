// Optional end-to-end browser check. Only generated sections and tiny synthetic PNGs.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

function python(dir, code) {
  execFileSync(process.env.PYTHON || 'python', ['-X','utf8','-B','-c',code,dir],
    {cwd:path.resolve(__dirname, '..')});
}
const fixture = String.raw`
from pathlib import Path
from tempfile import TemporaryDirectory
import sys, struct, zlib
from zipfile import ZipFile
from tests.test_native_stats import packet
from tests.test_screen_evidence import case, manifest
from vg.decoder_v2.review_evidence import main

out = Path(sys.argv[1])
_, a = case(out, name='first')
_, b = case(out, 5, name='second', stage='mid')
a.update(winner_side='orange', winner_basis='documented_screen_side')
a['review'].update(banner='surrender', display_seconds=8)
a['review']['events'] = [dict(kind='objective', status='ambiguous')]

def chunk(label, raw):
    return struct.pack('>I', len(raw)) + label + raw + struct.pack('>I', zlib.crc32(label + raw))

for i in range(3):
    header = chunk(b'IHDR', struct.pack('>2I5B', 1, 1, 8, 0, 0, 0, 0))
    data = chunk(b'IDAT', zlib.compress(bytes([0, 50 + i * 80])))
    png = b'\x89PNG\r\n\x1a\n' + header + data + chunk(b'IEND', b'')
    (out / 'screens' / f'{i}.png').write_bytes(png)

options = [str(out), '--observations', str(manifest(out)), '--screens', str(out/'screens')]
main(options + ['-o',str(out/'empty.html')])
manifest(out, a, b)
main(options + ['-o',str(out/'local.html')])
main(options + ['--format','zip','-o',str(out/'case.zip')])
with ZipFile(out/'case.zip') as z:
    for name in z.namelist():
        if name.endswith('.html'):
            (out/name).parent.mkdir(exist_ok=True)
            (out/name).write_bytes(z.read(name))

with TemporaryDirectory() as folder:
    root = Path(folder)
    _, first = case(root, name='first')
    _, other = case(root, name='other', reason=2)
    first.update(winner_side='blue', winner_basis='documented_screen_side')
    other.update(screen_sha256=first['screen_sha256'], winner_side='orange', winner_basis='documented_screen_side')
    _, mid = case(root, 5, name='gap', tail=packet(25, 0xffff))
    mid.update(stage='mid', at_game_time=11)
    mid['review'].update(banner='in_play', display_seconds=11)
    main([str(root), '--observations', str(manifest(root, first, other, mid)), '--screens', str(root/'screens'),
          '-o', str(out/'excluded.html')])
`;
const compare = String.raw`
from pathlib import Path
import sys, json
from vg.decoder_v2.screen_evidence import audit_screens
from tests.test_screen_evidence import manifest
root = Path(sys.argv[1])
f = root/'observations.json'
a,b = json.loads(f.read_bytes())['observations']
b['review']['events'] = [json.loads((root/'draft.json').read_bytes())]
result, guard = audit_screens([root], manifest(root,a,b), root/'screens')
assert result['agreement']['counter_bracket']['matched'] == 1
assert result['games'][1]['events'][0]['ticks'] == [2,4,6]
assert result['event_labels']['kill']['precision'] is None
`;

async function verify(browser, dir, width) {
  const mobile = width < 600;
  const local = pathToFileURL(dir).href + '/';
  const errors = [];
  const ctx = await browser.newContext({offline:true, serviceWorkers:'block', isMobile:mobile,
    hasTouch:mobile, viewport:{width, height:810}, locale:'ko-KR'});
  await ctx.route('**/*', route => {
    if (route.request().url().startsWith(local)) return route.continue();
    errors.push('unexpected outbound request');
    return route.abort();
  });
  ctx.on('page', page => {
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  });
  try {
    const p = await ctx.newPage();
    p.setDefaultTimeout(4500);
    const $ = selector => p.locator(selector);
    const press = loc => mobile ? loc.tap() : loc.press('Enter');
    const fits = page => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
    await p.goto(local + 'empty.html');
    assert.ok(await $('#detail').isHidden());
    await p.goto(local + 'excluded.html');
    assert.ok(await $('#detail').isHidden());
    await press($('#input-audit summary'));
    const reasons = await $('#sources').textContent();
    assert.equal(reasons.match(/관측 충돌/g)?.length, 2);
    assert.match(reasons, /요청 시점 불명확/);
    assert.ok(await fits(p));
    await p.goto(local + 'local.html');
    assert.equal(await $('.event a, #blank').count(), 0);
    await p.goto(local + 'index.html');
    assert.ok(await fits(p));
    assert.equal(await p.evaluate(() => navigator.onLine), false);
    assert.match(await $('#board').textContent(), /항복/);
    assert.match(await $('#events').textContent(), /모호/);
    await $('#focus').selectOption('winner');
    assert.equal(await $('#match option').count(), 1);
    await $('#size').selectOption('5');
    assert.ok(await $('#detail').isHidden());
    await press($('#reset'));
    if (mobile) await press($('#forward'));
    else await $('#step').press('ArrowRight');
    assert.match(await $('#instant').textContent(), /tick 9/);
    await $('#pattern').selectOption('same_tick');
    assert.equal(await $('.event').count(), 2);
    if (mobile) await $('#match').selectOption('M002');
    else await press($('#list button').last());
    assert.ok(await $('#boundary').isHidden());
    await $('#actor').selectOption('P6');
    assert.ok(await fits(p));
    const [detail] = await Promise.all([p.waitForEvent('popup'), press($('.event a').last())]);
    await detail.waitForLoadState();
    assert.equal(await detail.locator('#g-tick').textContent(), 'Tick 4');
    assert.equal(await detail.locator('#g-a').inputValue(), 'P6');
    const last = await detail.locator('#timeline').evaluate(n => JSON.parse(n.textContent).clock.ticks.at(-1)[1]);
    assert.equal(last, 7);
    await detail.close();

    const [form] = await Promise.all([p.waitForEvent('popup'), press($('#blank'))]);
    form.setDefaultTimeout(4500);
    await form.waitForLoadState();
    const get = id => form.locator('#' + id);
    const select = (id, value) => get(id).selectOption(value);
    const submit = async () => {
      await press(form.locator('[type=submit]'));
      return get('output').inputValue();
    };
    assert.deepEqual(JSON.parse(await submit()), {kind:'kill', status:'not_covered'});
    await select('status','observed');
    await select('size','5');
    assert.equal(await submit(), '');
    for (const [i, key] of ['before','during','after'].entries()) {
      await get(key).setInputFiles(path.join(dir,'screens', i + '.png'));
      await get(key + '-view').waitFor({state:'visible'});
      await get(key + '-time').fill('0:0' + (2 + i * 2));
    }
    await select('killer','P1');
    await select('victim','P6');
    await select('killer-side','blue');
    await select('victim-side','orange');
    for (const [key,value] of Object.entries({'killer-before':0,'victim-before':1,'killer-after':1,'victim-after':2})) {
      await get(key).fill(String(value));
    }
    assert.equal(await submit(), '');
    for (const key of ['rosters','continuous','direct']) await get(key).check();
    const valid = await submit();
    assert.equal(JSON.parse(valid).victim, 'P6');
    assert.ok(!valid.includes('.png'));
    assert.ok(await fits(form));
    fs.writeFileSync(path.join(dir,'draft.json'),valid);
    python(dir, compare);
    await get('victim-after').fill('4');
    assert.equal(await get('output').inputValue(), '');
    assert.equal(await submit(), '');
    await select('kind','objective');
    await select('target','blackclaw:captured');
    for (const key of ['rosters','direct']) await get(key).check();
    assert.equal(JSON.parse(await submit()).credited_side, null);
    await select('size','3');
    assert.equal(await get('target').locator('option[value="blackclaw:captured"]').count(), 0);
    await select('kind','ending');
    await select('cue','crystal_shards');
    for (const key of ['rosters','direct']) await get(key).check();
    assert.equal(JSON.parse(await submit()).cue, 'crystal_shards');
    await get('after').setInputFiles(path.join(dir, 'screens', '0.png'));
    await get('after-view').waitFor({state:'visible'});
    assert.ok(!await get('direct').isChecked());
    for (const key of ['rosters','continuous','direct']) await get(key).check();
    assert.equal(await submit(), '');
    await press(form.locator('[type=reset]'));
    assert.equal(await get('output').inputValue(), '');
    assert.ok(await get('full').isHidden());
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    for (const width of [1280, 360]) {
      const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'review-'));
      try {
        python(dir, fixture);
        await verify(browser, dir, width);
      } finally {
        fs.rmSync(dir, {recursive:true, force:true});
      }
    }
  } finally {
    await browser.close();
  }
  console.log('Offline event labels, evidence filters, keyboard, touch and detail jumps passed.');
})().catch(e => { console.error(e); process.exitCode = 1; });
