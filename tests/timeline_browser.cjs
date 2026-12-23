// Optional offline interaction smoke test. Requires Node, Playwright and a local Chromium.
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
from tests.test_native_inventory import anchor, grant, packet
from tests.test_native_stats import attribute
from tests.test_player_state_actor_evidence import create_recording
from vg.decoder_v2.decode_match import main

root = Path(sys.argv[1])
data, ids = create_recording(5)
data += attribute(1, entity=ids[0]) + attribute(1, -1, entity=ids[0]) + grant(2, actor=ids[0])
tail = anchor(2, 1.5, b'*GameMode_5v5_Ranked*') + attribute(2, 2, entity=ids[0]) + packet(4, 1)
(root / 'sample.0.vgr').write_bytes(data)
(root / 'sample.1.vgr').write_bytes(tail)
main([str(root), '--format', 'timeline-html', '-o', str(root / 'view.html')])
`;

async function check(browser, file) {
  const errors = [];
  const context = await browser.newContext({offline: true, serviceWorkers: 'block'});
  await context.route('**/*', route => {
    if (route.request().url() === file) return route.continue();
    errors.push('unexpected resource request');
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => {
    if (message.type() === 'error') errors.push(message.text());
  });
  await page.goto(file);
  const find = selector => page.locator(selector);
  const text = selector => find(selector).textContent();
  const jump = async (basis, time) => {
    await find('#basis').selectOption(basis);
    await find('#target').fill(time);
    await find('#target').press('Enter');
  };

  assert.equal(await text('#record'), '0:04.00');
  await jump('2', '1.75');
  assert.ok(await text('#error'));
  assert.equal(await text('#record'), '0:04.00');
  await jump('1', '2.25');
  assert.match(await text('#request'), /0:02\.25.*0:02\.00/);
  assert.equal(await text('#projected'), '0:01.50');
  await find('[data-metric="kills"]').click();
  assert.equal(await text('#score1'), '12');
  await find('#seek').press('ArrowRight');
  assert.equal(await text('#record'), '0:04.00');
  await find('#seek').press('Home');
  await find('#next').click();
  assert.equal(await text('#count'), '1 / 4');
  await find('#locale').click();
  assert.equal(await text('#count'), '1 / 4');
  await find('#next').click();
  assert.equal(await text('#count'), '2 / 4');
  assert.equal(await text('#record'), '0:01.00');
  await find('#category').selectOption('items');
  await find('#next').click();
  assert.equal(await text('#projected'), '0:02.00');
  assert.match(await find('tbody').first().textContent(), /Weapon Blade/);
  await find('tbody button').last().click();
  assert.equal(await text('#count'), '0 / 0');
  await find('#clear').click();
  assert.equal(await text('#count'), '1 / 1');
  await page.setViewportSize({width: 360, height: 740});
  await find('[data-focus="table-title"]').click();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'table-title');
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
}

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vgr-view-'));
  try {
    execFileSync(process.env.PYTHON || 'python', ['-X', 'utf8', '-B', '-c', fixture, dir],
      {cwd: path.resolve(__dirname, '..')});
    const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH});
    try {
      await check(browser, pathToFileURL(path.join(dir, 'view.html')).href);
    } finally {
      await browser.close();
    }
    console.log('Offline timeline viewer passed.');
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
