// Optional offline interaction test. Uses synthetic recordings in a temporary directory.
'use strict';

const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const fixture = String.raw`
from pathlib import Path
import sys
from zipfile import ZipFile
from tests.test_growth_export import recording
from vg.decoder_v2.compare_matches import main

out = Path(sys.argv[1])
for n in (3, 5):
    (out / f'input{n}.0.vgr').write_bytes(recording(n)[0])
damaged = out / 'empty.0.vgr'
damaged.write_bytes(b'')
main([str(damaged), '--format', 'html', '-o', str(out / 'empty.html')])
main([str(out), '--format', 'html', '-o', str(out / 'standalone.html')])
main([str(out), '--format', 'zip', '-o', str(out / 'test.zip')])
with ZipFile(out / 'test.zip') as z:
    for name in z.namelist():
        if name.endswith('.html'):
            p = out / name
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(z.read(name))
`;

async function check(browser, dir, width) {
  const mobile = width < 500;
  const ctx = await browser.newContext({offline: true, serviceWorkers: 'block', isMobile: mobile, hasTouch: mobile,
    viewport: {width, height: 850}});
  const errors = [];
  const local = pathToFileURL(dir).href + '/';
  await ctx.route('**/*', route => {
    if (route.request().url().startsWith(local)) return route.continue();
    errors.push('unexpected request');
    return route.abort();
  });
  ctx.on('page', page => {
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  });
  const p = await ctx.newPage();
  p.setDefaultTimeout(5000);
  const find = sel => p.locator(sel);
  const activate = async loc => mobile ? loc.tap() : loc.press('Enter');
  const fits = async () => assert.ok(await p.evaluate(() =>
    document.documentElement.scrollWidth <= innerWidth + 1));
  try {
    await p.goto(local + 'empty.html');
    assert.ok(await find('#work').isHidden());
    assert.match(await find('#decisions').textContent(), /빈 조각/);
    await p.goto(local + 'standalone.html');
    assert.equal(await find('#cohorts button').count(), 2);
    await activate(find('[data-view=evidence]'));
    assert.equal(await find('.open').count(), 0);
    await activate(find('#changes button').first());
    assert.equal(await find('#point').getAttribute('data-tick'), await find('#changes button').first().getAttribute('data-tick'));
    await p.goto(local + 'index.html');
    await fits();
    const doc = await find('#comparison').evaluate(e => JSON.parse(e.textContent));
    for (const [i, c] of doc.cohorts.entries()) {
      await activate(find('#cohorts button').nth(i));
      await activate(find('[data-view=metrics]'));
      await activate(find('#dimensions button').nth(2));
      assert.match(await find('#coverage').textContent(), /미확인/);
      assert.ok(await find('#right').isDisabled());
      assert.match(await find('#details-a').textContent(), /승률 미표시/);
      await activate(find('#dimensions button').nth(1));
      await activate(find('[data-stat=median]'));
      assert.equal(await find('[data-stat=median]').getAttribute('aria-pressed'), 'true');
      await find('#left').selectOption('1');
      assert.equal(await find('#right').inputValue(), '0');
      await activate(find('#rows .measure.b').first());
      assert.equal(await find('#subject option').count(), c.size);
      await activate(find('[data-view=inventory]'));
      await find('#item-filter').fill('zzzzzzzz');
      assert.equal(await find('#build-rows button').count(), 0);
      await find('#item-filter').fill('');
      await activate(find('[data-build=sets]'));
      await activate(find('#build-rows button.b').first());
      await find('#subject').selectOption('0');
      await activate(find('#changes button').nth(1));
      const tick = await find('#point').getAttribute('data-tick');
      const link = await find('.open').getAttribute('href');
      assert.equal(link, 'matches/' + c.ids[0] + '.html#tick=' + tick + '&player=P1');
      if (!mobile) await find('#mark').press('Home');
      await find('#mark').selectOption({index: 0});
      const end = doc.games.find(g => g.id === c.ids[0]).at.tick;
      assert.equal(await find('#point').getAttribute('data-tick'), String(end));
      await fits();
      const [detail] = await Promise.all([p.waitForEvent('popup'), activate(find('.open'))]);
      await detail.waitForLoadState();
      const current = () => detail.locator('#g-tick').textContent();
      assert.equal(await current(), 'Tick ' + end);
      assert.equal(await detail.locator('#g-a').inputValue(), 'P1');
      await detail.goto(local + link.split('#')[0] + '#tick=0&player=P2');
      await detail.waitForFunction(() => document.getElementById('g-a').value === 'P2');
      assert.equal(await current(), 'Tick 0');
      for (const bad of ['tick=4&player=unknown', 'tick=999999&player=P1', 'tick=-1&player=P2']) {
        await detail.goto(local + link.split('#')[0] + '#' + bad);
        assert.equal(await current(), 'Tick 0');
      }
      await detail.close();
    }
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
}

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'comparison-'));
  try {
    execFileSync(process.env.PYTHON || 'python', ['-X', 'utf8', '-B', '-c', fixture, dir],
      {cwd: path.resolve(__dirname, '..')});
    const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH});
    try {
      for (const width of [1280, 360]) await check(browser, dir, width);
    } finally {
      await browser.close();
    }
    console.log('Offline comparison, keyboard, touch layout and detail jumps passed.');
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
})().catch(e => {
  console.error(e);
  process.exitCode = 1;
});
