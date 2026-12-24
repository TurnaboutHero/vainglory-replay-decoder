// Optional offline Chromium test. Only the generated recordings below are used.
'use strict';

const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const generate = String.raw`
from pathlib import Path
import json
import sys
from zipfile import ZipFile

from tests.test_history_data import fixture, labels
from tests.test_native_stats import resource
from vg.decoder_v2.match_history import main

root = Path(sys.argv[1])
a, one = fixture(root, 'first', label='별빛')
b, two = fixture(root, 'second', 5, middle=True, label='</script><img src=x onerror=alert(1)>')
c, three = fixture(root, 'third', 5, label='Mix［한Ａ］', extra=resource(189, 8, 7, entity=70000))
one.update(winner_side='orange', winner_basis='documented_screen_side')
manifest = labels(root, one, two, three)
empty = root / 'empty.0.vgr'
empty.write_bytes(b'')
args = list(map(str, (a,b,c,a,empty,'--private-names','--observations',manifest,'--screens',root/'screens')))
main([str(empty),'-o',str(root/'empty.html')])
main([str(a),'-o',str(root/'aliases.html')])
main([*args,'-o',str(root/'history.html')])
main([*args,'--format','zip','-o',str(root/'report.zip')])
with ZipFile(root/'report.zip') as z:
    for name in ('index.html','matches/M001.html','matches/M002.html','history.json'):
        dest = root / name
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(z.read(name))
main(['--from-index',str(root/'history.json'),'--private-names','-o',str(root/'data.html')])
s = (root/'history.html').read_text(encoding='utf-8')
at = s.index('<script id="history-pages"')
start = s.index('>', at)+1
stop = s.index('</script>', start)
packed = json.loads(s[start:stop])
packed['shell'][0] += ' '
(root/'changed.html').write_text(s[:start]+json.dumps(packed).replace('<', r'\u003c')+s[stop:], encoding='utf-8')
`;

async function checks(browser, dir, width) {
  const mobile = width <= 880, errors = [];
  const ctx = await browser.newContext({offline:true, serviceWorkers:'block', locale:'ko-KR',
    viewport:{width,height:860}, hasTouch:mobile, isMobile:mobile});
  ctx.setDefaultTimeout(10000);
  ctx.on('request', r => { if (!/^(file|blob):/.test(r.url())) errors.push('external request'); });
  ctx.on('page', page => {
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type()==='error') errors.push(m.text()); });
    page.on('dialog', async d => { errors.push('script dialog'); await d.dismiss(); });
  });
  const page = await ctx.newPage();
  const local = name => pathToFileURL(path.join(dir,name)).href;
  const find = s => page.locator(s);
  const press = async loc => mobile ? loc.tap() : loc.press('Enter');
  const activate = s => press(find(s));
  const count = async n => {
    assert.equal(await find('#count').textContent(), String(n));
    assert.equal(await find('.result').count(), n);
  };
  const fits = async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
  const query = find('#query');
  const sections = {timeline:'chart-title',flow:'flow-title',growth:'g-title',items:'g-build-title'};
  try {
    await page.goto(local('empty.html'));
    assert.ok(await find('#empty').isVisible());
    await activate('#audit');
    assert.match(await find('#notes-body').textContent(), /빈 조각/);
    await activate('#notes .close');
    await page.goto(local('aliases.html'));
    await query.fill('ｐ２');
    await count(1);
    assert.doesNotMatch(await page.locator('body').innerText(), /별빛/);
    await page.goto(local('history.html'));
    await count(3);
    await fits();
    await activate('#help');
    assert.match(await find('#notes-body').textContent(), /계정/);
    await page.keyboard.press('Escape');
    await activate('[data-size="5"]');
    await count(2);
    await find('#stage').selectOption('mid');
    await count(1);
    await find('#evidence').selectOption('known');
    await count(0);
    await activate('#again');
    await count(3);
    await find('#evidence').selectOption('unknown');
    await count(2);
    await activate('#reset');
    await query.fill('.*');
    await count(0);
    await query.fill('ＭＩＸ[한a]');
    await count(1);
    await query.fill('<img');
    await count(1);
    assert.equal(await find('img').count(),0);
    await activate('[data-match=M002]');
    assert.match(await find('.ident-text bdi').first().textContent(), /<img/);
    assert.equal(await find('img').count(),0);
    assert.match(await find('#stamp').textContent(), /기록 1:10/);
    await fits();
    await activate('#basis');
    assert.match(await find('#notes-body').textContent(), /중간 화면 요청 1:13/);
    await activate('#notes .close');
    if (mobile) await activate('#back');
    await activate('#clear');
    await query.blur();
    await page.keyboard.press('/');
    assert.ok(await query.evaluate(n=>n===document.activeElement));
    await query.fill('별');
    await count(1);
    await query.fill('  '+'별빛'.normalize('NFD')+'  ');
    await count(1);
    assert.equal(await find('.found').count(),2);
    if (mobile) await activate('[data-match=M001]');
    else {
      await query.press('ArrowDown');
      await page.keyboard.press('Enter');
      assert.equal(await page.evaluate(()=>document.activeElement.id),'match-title');
    }
    assert.equal(await find('.person.hit').count(),2);
    assert.match(await find('#certainty').textContent(),/2팀/);
    await activate('[data-key=P2]');
    assert.equal(await find('.person[aria-expanded=true]').getAttribute('data-key'),'P2');
    assert.match(await find('#inventory').textContent(), /구매/);
    await activate('.jump-up');
    assert.ok(await find('#moment').evaluate(e=>document.activeElement===e));
    await find('#moment').selectOption('1');
    assert.ok(await find('#point-note').isVisible());
    await fits();
    const tick = (await find('#stamp').textContent()).match(/tick (\d+)/)[1];
    for (const [section,id] of Object.entries(sections)) {
      await activate('[data-view='+section+']');
      const frame = page.frameLocator('#frame iframe');
      await frame.locator('#g-tick').waitFor({state:'attached'});
      assert.equal(await frame.locator('#g-a').inputValue(),'P2');
      assert.equal(await frame.locator('#g-tick').textContent(),'Tick '+tick);
      assert.equal(await frame.locator('#'+id).getAttribute('tabindex'),'-1');
      assert.equal(await find('#frame iframe').getAttribute('sandbox'),'allow-scripts');
      await activate('#viewer .close');
      await find('iframe').waitFor({state:'detached'});
    }
    if (mobile) {
      await page.keyboard.press('/');
      assert.ok(await query.isVisible());
    }
    await page.goto(local('data.html'));
    await activate('[data-match=M001]');
    assert.equal(await find('[data-view]').count(),0);
    await page.goto(local('changed.html'));
    await activate('[data-match=M001]');
    await activate('[data-view=timeline]');
    await page.waitForFunction(()=>document.getElementById('loading').textContent.includes('무결성'));
    assert.equal(await find('iframe').count(),0);
    await activate('#viewer .close');

    await page.goto(local('index.html'));
    await activate('[data-match=M002]');
    await activate('[data-key=P10]');
    const link = find('[data-view=flow]');
    const href = await link.getAttribute('href');
    assert.match(href,/^matches\/M002\.html#tick=\d+&player=P10&view=flow$/);
    const [detail] = await Promise.all([ctx.waitForEvent('page'),press(link)]);
    await detail.waitForLoadState();
    assert.equal(await detail.locator('#g-a').inputValue(),'P10');
    assert.equal(await detail.locator('#g-tick').innerText(), 'Tick '+href.match(/tick=(\d+)/)[1]);
    assert.equal(await detail.evaluate(()=>document.activeElement.id),'flow-title');
    const first = local('matches/M002.html') + '#tick=0&player=P1&view=timeline';
    await detail.goto(first);
    await detail.waitForFunction(()=>document.getElementById('g-tick').textContent==='Tick 0');
    for (const bad of ['tick=1&player=P99&view=items','tick=999999&player=P2&view=timeline',
                       'tick=3&player=P2&view=other','tick=6&player=P2&view=flow&extra=1']) {
      await detail.goto(first.split('#')[0]+'#'+bad);
      assert.equal(await detail.locator('#g-tick').textContent(),'Tick 0');
    }
    await detail.close();
    assert.deepEqual(errors,[]);
  } finally {
    await ctx.close();
  }
}

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'history-test-'));
  try {
    execFileSync(process.env.PYTHON || 'python', ['-X','utf8','-B','-c',generate,dir],
      {cwd:path.resolve(__dirname,'..')});
    const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    try {
      for (const width of [1360, 390, 320]) await checks(browser,dir,width);
    } finally {
      await browser.close();
    }
    console.log('Offline search, filters, local labels, integrity, keyboard/touch and exact jumps passed.');
  } finally {
    fs.rmSync(dir,{recursive:true,force:true});
  }
})().catch(e=>{ console.error(e); process.exitCode=1; });
