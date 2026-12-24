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
from tests.test_flow_export import sample
from tests.test_player_state_service import recording
from tests.test_native_stats import attribute, resource
from tests.test_player_state_actor_evidence import create_recording
from vg.decoder_v2.decode_match import main

root = Path(sys.argv[1])
data, ids = create_recording(5)
data += attribute(1, entity=ids[0]) + attribute(1, -1, entity=ids[0]) + grant(2, actor=ids[0])
tail = anchor(2, 1.5, b'*GameMode_5v5_Ranked*') + attribute(2, 2, entity=ids[0]) + packet(4, 1)
(root / 'sample.0.vgr').write_bytes(data)
(root / 'sample.1.vgr').write_bytes(tail)
main([str(root), '--format', 'timeline-html', '-o', str(root / 'view.html')])

def flow(name, data, tail=b''):
    start = root / (name + '.0.vgr')
    start.write_bytes(data)
    if tail:
        (root / (name + '.1.vgr')).write_bytes(tail)
    main([str(start), '--format', 'flow-html', '-o', str(root / (name + '.html'))])

data, ids = sample()
flow('normal', data)
flow('partial', data + resource(181, float('nan'), 7, entity=ids[0]))
flow('mixed', data, data)
flow('unknown', recording())
flow('unmapped', data, anchor(181, 400, b'*GameMode_HF_Ranked*'))
flow('split', data + packet(250, 0xffff))
flow('same', data + attribute(180, 1, entity=ids[0]), anchor(180, 179.5, b'*GameMode_HF_Ranked*') + attribute(180, 7, entity=ids[-1]))
from tests.test_growth_export import recording as growth_sample
for size in (3, 5):
    start = root / f'pair{size}.0.vgr'
    start.write_bytes(growth_sample(size)[0])
    main([str(start), '--format', 'growth-html', '-o', str(root / f'pair{size}.html')])
for source, name in [('partial', 'partial'), ('unmapped', 'raw'), ('split', 'gap'), ('mixed', 'mixed'), ('same', 'same')]:
    main([str(root / (source + '.0.vgr')), '--format', 'growth-html', '-o', str(root / ('growth-' + name + '.html'))])
`;

async function open(browser, file, options = {}) {
  const errors = [];
  const context = await browser.newContext({...options, offline: true, serviceWorkers: 'block'});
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

  return {page, find, text, jump, close: async () => {
    await context.close();
    assert.deepEqual(errors, []);
  }};
}

async function check(browser, file) {
  const {page, find, text, jump, close} = await open(browser, file);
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
  await close();
}

async function checkFlow(browser, url, mobile) {
  const options = mobile ? {viewport: {width: 320, height: 740}, isMobile: true, hasTouch: true} : {};
  const {page, find, text, close} = await open(browser, url('normal'), options);
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  assert.ok(await fits());
  assert.equal(await find('#flow-list li').count(), 1);
  assert.equal(await find('#flow-chart [data-lead]').count(), 2);
  assert.match(await text('#flow-rule'), /500.*20/);
  for (const [name, second, tick] of [['start', '0:30.00', 6], ['confirmed', '0:50.00', 10], ['end', '3:00.00', 36]]) {
    const target = find('#flow-list [data-jump=' + name + ']');
    if (mobile) await target.tap();
    else await target.press('Enter');
    assert.equal(await text('#record'), second);
    assert.equal(await text('#flow-record'), second);
    assert.equal(await text('#flow-game'), await text('#projected'));
    assert.equal(await text('#score1'), await text('#flow-one'));
    assert.equal(await text('#flow-tick'), 'Tick ' + tick);
    assert.ok((await text('#table-time')).includes(second));
    assert.equal(await target.getAttribute('aria-current'), 'time');
  }
  await find('[data-flow-metric=kills]').click();
  assert.equal(await find('[data-metric=kills]').getAttribute('aria-pressed'), 'true');
  await find('#flow-kinds [data-kind=recoveries]').click();
  assert.match(await text('#flow-list'), /추격/);
  await find('#flow-list [data-jump=start]').first().click();
  assert.equal(await text('#flow-record'), '0:35.00');
  await find('#locale').click();
  assert.ok(await fits());
  assert.match(await text('#flow-list'), /closed by 4/);
  await find('[data-metric=gold_balance]').click();
  assert.equal(await find('[data-flow-metric=kills]').getAttribute('aria-pressed'), 'true');
  await find('#flow-list [data-jump=end]').first().click();
  assert.equal(await text('#record'), '1:35.00');
  assert.equal(await text('#flow-one'), await text('#score1'));
  await find('#seek').press('Home');
  assert.equal(await text('#flow-record'), '0:00.00');
  await find('#flow-chart').click({position: {x: 20, y: 90}});
  assert.equal(await text('#record'), '0:00.00');
  await find('[data-metric=net_worth]').click();
  await find('[data-kind=swings]').click();
  await find('#flow-list [data-jump=end]').first().click();
  assert.equal(await text('#flow-record'), '1:00.00');
  assert.ok(await fits());
  if (mobile) {
    await find('[data-focus=flow-title]').tap();
    assert.equal(await page.evaluate(() => document.activeElement.id), 'flow-title');
  }
  await close();
}

async function checkLimits(browser, url) {
  const partial = await open(browser, url('partial'));
  assert.ok(await partial.find('[data-flow-metric=net_worth]').isDisabled());
  assert.equal(await partial.find('[data-flow-metric=kills]').getAttribute('aria-pressed'), 'true');
  assert.equal(await partial.find('[data-metric=kills]').getAttribute('aria-pressed'), 'true');
  await partial.find('#flow-list [data-jump=confirmed]').first().click();
  assert.equal(await partial.text('#score1'), await partial.text('#flow-one'));
  await partial.close();
  const mixed = await open(browser, url('mixed'));
  assert.match(await mixed.text('#notice'), /mixed_segments/);
  assert.ok(await mixed.find('#workspace').isHidden());
  await mixed.close();
  const unknown = await open(browser, url('unknown'));
  assert.ok(await unknown.find('#flow-grid').isHidden());
  assert.match(await unknown.text('#flow-status'), /unresolved_roster/);
  await unknown.close();
  const raw = await open(browser, url('unmapped'));
  assert.ok(await raw.find('#basis option[value="2"]').isDisabled());
  assert.equal(await raw.text('#flow-game'), '미확정');
  await raw.close();
  const split = await open(browser, url('split'));
  const chart = split.find('#flow-chart');
  await chart.click({position: {x: (await chart.boundingBox()).width * .9, y: 90}});
  assert.equal(await split.text('#record'), '4:10.00');
  assert.match(await split.text('#flow-request'), /비교할 수 없는/);
  await split.close();
  const same = await open(browser, url('same'));
  await same.find('#flow-list [data-jump=end]').first().click();
  assert.equal(await same.text('#flow-tick'), 'Tick 37');
  assert.equal(await same.text('#flow-game'), '2:59.50');
  await same.find('#category').selectOption('all');
  await same.find('#prev').click();
  assert.equal(await same.text('#flow-record'), await same.text('#record'));
  assert.equal(await same.text('#flow-tick'), 'Tick 36');
  assert.match(await same.text('#flow-request'), /후속 기록/);
  await same.close();
}

async function checkGrowth(browser, file, mobile) {
  const options = mobile ? {viewport: {width: 320, height: 740}, isMobile: true, hasTouch: true} : {};
  const {page, find, text, close} = await open(browser, file, options);
  const activate = selector => mobile ? find(selector).tap() : find(selector).click();
  const tick = async expected => {
    assert.equal(await text('#g-tick'), 'Tick ' + expected);
    assert.equal(await text('#flow-tick'), 'Tick ' + expected);
    assert.equal(await text('#record'), await text('#g-record'));
    assert.equal(await text('#projected'), await text('#g-projected'));
  };
  const cell = field => text('#g-body [data-field=' + field + '] td.ga');
  const fits = async () => assert.ok(await page.evaluate(() =>
    document.documentElement.scrollWidth <= document.documentElement.clientWidth));
  await fits();
  await tick(42);
  assert.equal(await find('#g-b option').count(), mobile ? 5 : 3);
  await activate('[data-scope=same]');
  assert.equal(await find('#g-b option').count(), mobile ? 4 : 2);
  await find('#g-b').selectOption('P3');
  await activate('#g-swap');
  assert.equal(await find('#g-a').inputValue(), 'P3');
  assert.equal(await find('#g-b').inputValue(), 'P1');
  await activate('[data-scope=all]');
  assert.equal(await find('#g-b option').count(), mobile ? 9 : 5);
  await find('#g-a').selectOption('P1');
  assert.notEqual(await find('#g-b').inputValue(), 'P1');
  await activate('[data-scope=other]');
  await find('#g-b').selectOption(mobile ? 'P10' : 'P6');
  await activate('#g-start');
  await tick(0);
  assert.equal(await cell('net_worth_rate'), '—');
  await activate('#g-pin');
  await activate('#g-best [data-tick="12"]');
  await tick(12);
  assert.equal(await cell('net_worth'), '5,000');
  assert.equal(await cell('net_worth_rate'), '5,000');
  await find('#g-seek').press('PageDown');
  await tick(10);
  assert.equal(await cell('net_worth_rate'), '—');
  await activate('#g-pin');
  await activate('#g-pin');
  await find('#g-seek').press('Home');
  await tick(0);
  assert.equal(await cell('kills'), '32');
  await activate('#g-anchor');
  await tick(10);
  assert.equal(await cell('kills'), '—');
  await activate('#g-pin');
  await activate('#g-zoom');
  assert.equal(await find('#g-zoom').getAttribute('aria-pressed'), 'true');
  await activate('#g-fields [data-field=kills]');
  assert.equal(await text('#g-value-a'), '32');
  await find('#g-basis').selectOption('2');
  await find('#g-target').fill('1:02');
  await find('#g-target').press('Enter');
  await tick(12);
  assert.match(await text('#g-request'), /1:02.*1:00/);
  await find('#g-target').fill('8:00');
  await find('#g-target').press('Enter');
  assert.ok(await text('#g-error'));
  await tick(12);
  await find('#target').fill('0:20');
  await find('#target').press('Enter');
  await tick(4);
  assert.equal(await find('#g-target').inputValue(), '0:20');
  await find('#target').fill('invalid');
  await find('#target').press('Enter');
  assert.equal(await text('#g-error'), await text('#error'));
  assert.equal(await text('#g-request'), '');
  await tick(4);
  await activate('#g-next');
  await tick(37);
  assert.match(await text('#g-holdings'), /Weapon Blade.*2칸/);
  await activate('#g-next');
  await tick(39);
  assert.match(await text('#g-holdings'), /수량 0\/1/);
  await find('#g-search').fill('none');
  assert.equal(await find('#g-list li').count(), 0);
  await find('#g-search').fill('wEapOn');
  await find('#g-person').selectOption('0');
  assert.equal(await find('#g-list li').count(), 3);
  await find('#g-list button').first().press('Enter');
  await tick(37);
  await find('#g-filter').selectOption('combat');
  assert.ok(await find('#g-search').isDisabled());
  await activate('#g-prev');
  await tick(6);
  await activate('#locale');
  await tick(6);
  assert.equal(await text('#g-title'), 'Compare players');
  assert.equal(await find('#g-filter').inputValue(), 'combat');
  await fits();
  await activate('[data-focus=g-build-title]');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'g-build-title');
  await activate('#locale');
  await find('#seek').press('End');
  await tick(42);
  await find('#flow-list [data-jump=start]').first().click();
  assert.equal(await text('#g-tick'), await text('#flow-tick'));
  await close();
}

async function checkGrowthLimits(browser, url) {
  const partial = await open(browser, url('growth-partial'));
  assert.equal(await partial.text('#g-value-a'), '—');
  await partial.find('#g-fields [data-field=kills]').click();
  assert.equal(await partial.text('#g-value-a'), '32');
  await partial.close();
  const mixed = await open(browser, url('growth-mixed'));
  assert.ok(await mixed.find('#workspace').isHidden());
  await mixed.close();
  const gap = await open(browser, url('growth-gap'));
  assert.equal(await gap.text('#g-value-a'), '—');
  assert.match(await gap.text('#g-status'), /공백/);
  await gap.find('#g-pin').click();
  await gap.find('#g-start').click();
  assert.equal(await gap.text('#g-body [data-field=net_worth] td.ga'), '—');
  await gap.close();
  const same = await open(browser, url('growth-same'));
  await same.find('#category').selectOption('all');
  await same.find('#prev').click();
  assert.equal(await same.text('#g-tick'), 'Tick 36');
  assert.equal(await same.text('#g-value-a'), '—');
  assert.ok(await same.find('#g-pin').isDisabled());
  assert.match(await same.text('#g-coverage'), /후속 기록/);
  await same.close();
  const raw = await open(browser, url('growth-raw'));
  assert.ok(await raw.find('#g-basis option[value="2"]').isDisabled());
  assert.equal(await raw.text('#g-projected'), '미확정');
  await raw.close();
}

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vgr-view-'));
  try {
    execFileSync(process.env.PYTHON || 'python', ['-X', 'utf8', '-B', '-c', fixture, dir],
      {cwd: path.resolve(__dirname, '..')});
    const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH});
    try {
      const url = name => pathToFileURL(path.join(dir, name + '.html')).href;
      await check(browser, url('view'));
      await checkFlow(browser, url, false);
      await checkFlow(browser, url, true);
      await checkLimits(browser, url);
      await checkGrowth(browser, url('pair3'), false);
      await checkGrowth(browser, url('pair5'), true);
      await checkGrowthLimits(browser, url);
    } finally {
      await browser.close();
    }
    console.log('Offline timeline, team flow and player growth checks passed.');
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
