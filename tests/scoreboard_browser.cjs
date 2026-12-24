// Optional. Run against a checkout or set VGR_WEB to the installed command.
// All requests are to the viewer we launch. All inputs are synthetic.
'use strict';
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {once} = require('node:events');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright');

const cwd = path.resolve(__dirname, '..');
const python = process.env.PYTHON || 'python';
const source = String.raw`
import base64, json
from tests.test_scoreboard_summary import section, attribute, end, resource, packet
marker = b'<img src="bad"> & Hello'
examples = {
    'first': section(name=marker) + attribute(1, entity=100),
    'next': section(2, name=marker) + attribute(3, entity=100) + end(3),
    'partial': section(size=5) + resource(1, float('nan'), 11, entity=100),
    'mixed': section(2, name=b'other'),
    'gap': section() + packet(1, 1) + attribute(9, entity=100) + end(9),
    'malformed': b'not a recording',
}
print(json.dumps({k:base64.b64encode(v).decode() for k,v in examples.items()}))
`;
const example = JSON.parse(execFileSync(python, ['-B', '-X', 'utf8', '-c', source], {cwd}));
const files = (...items) => items.map(([name, id]) => ({
  name, mimeType:'application/octet-stream', buffer:Buffer.from(example[id], 'base64')
}));

async function check(page) {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert(await page.evaluate(() => !localStorage.length && !sessionStorage.length && !document.cookie));
  assert.equal(await page.locator('#tables img').count(), 0);
}

async function exercise(browser, url, mobile) {
  const context = await browser.newContext({
    viewport:mobile ? {width:390,height:844} : {width:1440,height:960},
    isMobile:mobile, hasTouch:mobile, serviceWorkers:'block', reducedMotion:'reduce', locale:'ko-KR'
  });
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  const external = [], exceptions = [];
  let hold, refuse = false, posts = 0;
  await context.route('**/*', async route => {
    const req = route.request();
    if (new URL(req.url()).origin !== url) {
      external.push(req.method());
      return route.abort();
    }
    if (req.method() === 'POST') {
      posts++;
      if (refuse) return route.abort();
      if (hold) await hold;
    }
    return route.continue();
  });
  page.on('pageerror', e => exceptions.push(e.message));
  page.on('dialog', dialog => { exceptions.push('dialog'); dialog.dismiss(); });
  const visible = id => page.locator(id).waitFor({state:'visible'});
  const text = id => page.locator(id).innerText();
  const focused = id => page.locator(id).evaluate(el => document.activeElement === el);
  const pick = (...input) => page.locator('#files').setInputFiles(files(...input));
  const submit = async (selector = '#result') => {
    await page.click('#submit');
    await visible(selector);
    await check(page);
  };
  try {
    await page.goto(url);
    assert.equal(await page.locator('html').getAttribute('lang'), 'ko');
    assert(await page.locator('#submit').isDisabled());
    assert(await page.locator('#browse').evaluate(el => {
      const s = getComputedStyle(el);
      return s.color !== s.backgroundColor && el.getBoundingClientRect().height >= 44;
    }));
    await check(page);
    if (!mobile) {
      await page.keyboard.press('Tab');
      assert(await focused('#demo'));
      await page.keyboard.press('Enter');
    } else await page.tap('#demo');
    await visible('#result');
    assert(await focused('#title'));
    assert.match(await text('#sample'), /합성/);
    assert.equal(await text('#left'), '14');
    assert.equal(await text('#right'), '9');
    assert.equal(posts, 0);
    await check(page);
    await page.click('#reset');
    const chooser = page.waitForEvent('filechooser');
    await page.locator('#browse').focus();
    await page.keyboard.press('Enter');
    const opened = await chooser;
    assert(opened.isMultiple());
    await opened.setFiles(files(['별과 달.1.vgr','next'], ['별과 달.0.vgr','first']));
    assert.match(await text('#selection'), /2개/);
    let release;
    hold = new Promise(resolve => { release = resolve; });
    await page.click('#submit');
    try {
      await visible('#waiting');
      assert(await page.locator('#browse').isDisabled());
      assert(await page.locator('#submit').isDisabled());
      assert.equal(await page.locator('#setup').getAttribute('aria-busy'), 'true');
    } finally {
      hold = null;
      release();
    }
    await visible('#result');
    assert.equal(await text('#left'), '5');
    assert.equal(await page.locator('tbody tr').count(), 6);
    assert.match(await text('#tables'), /Weapon Blade/);
    assert.match(await text('.legend'), /승패 미확인/);
    assert.doesNotMatch(await text('body'), /Hello|별과 달/);
    await page.click('#evidence summary');
    assert.match(await text('#facts'), /tick 3/);
    await check(page);

    await page.click('#change');
    assert(await focused('#time'));
    await page.fill('#time', '0:60');
    await page.keyboard.press('Enter');
    await visible('#error');
    assert(await focused('#time'));
    assert.equal(posts, 1);
    await page.fill('#time', '0:01');
    await page.check('#names');
    await submit();
    assert.match(await text('#position'), /요청 00:01/);
    assert.equal(await text('#left'), '4');
    assert.equal(await page.locator('.name').first().textContent(), '<img src="bad"> & Hello');
    assert.equal(await page.locator('.alias').last().textContent(), 'P6');
    assert.equal(await page.locator('img').count(), 0);
    for (const w of mobile ? [320,360,412,768] : [761,920,1024,1280]) {
      await page.setViewportSize({width:w,height:840});
      await check(page);
    }
    await page.click('#reset');
    assert(await page.locator('#submit').isDisabled());
    assert(!(await page.isChecked('#names')));
    assert.equal(await page.locator('tbody tr').count(), 0);
    const drop = await page.evaluateHandle(b64 => {
      const d = new DataTransfer();
      const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
      d.items.add(new File([bytes], 'unlisted.vgr'));
      return d;
    }, example.partial);
    await page.dispatchEvent('#drop', 'dragover', {dataTransfer:drop});
    assert(await page.locator('#drop.over').count());
    await page.dispatchEvent('#drop', 'drop', {dataTransfer:drop});
    await drop.dispose();
    await submit();
    assert.equal(await text('#mode'), '5v5');
    assert.equal(await text('#left'), '—');
    assert.equal(await page.locator('tbody tr').count(), 10);
    assert.match(await text('#warnings'), /번호가 없는.*종료 신호/s);
    assert.doesNotMatch(await text('#result'), /unlisted|Hello/);
    await page.click('#reset');

    await pick(['one.0.vgr','gap']);
    await submit();
    assert.match(await text('#warnings'), /기록 공백/);
    assert.equal(await text('#left'), '—');
    await page.click('#change');
    await page.fill('#time', '00:05');
    await submit('#error');
    assert.match(await text('#error'), /공백/);
    await page.click('#last');
    await pick(['bad.png','first']);
    await visible('#error');
    assert(await page.locator('#submit').isDisabled());
    for (const [input, hint] of [
      [[['bad.0.vgr','malformed']], /끊긴/],
      [[['only.1.vgr','first']], /번호/],
      [[['same.0.vgr','first'], ['same.1.vgr','first']], /겹치/],
      [[['same.0.vgr','first'], ['same.1.vgr','mixed']], /명단/]
    ]) {
      await pick(...input);
      await submit('#error');
      assert.match(await text('#error'), hint);
      assert(await page.locator('#result').isHidden());
    }
    refuse = true;
    await pick(['one.0.vgr','first']);
    await submit('#error');
    assert.match(await text('#error'), /연결/);
    refuse = false;
    await submit();
    await check(page);
    await page.reload();
    assert(await page.locator('#submit').isDisabled());
    assert.deepEqual(exceptions, []);
    assert.deepEqual(external, []);
    console.log(mobile ? 'Mobile emulation' : 'Desktop', 'passed', posts, 'POST attempts, no external requests');
  } finally {
    await context.close();
  }
}

(async () => {
  const executable = process.env.VGR_WEB;
  const app = spawn(executable || python, executable ? ['--no-browser'] :
    ['-B', '-m', 'vg.scoreboard', '--no-browser'],
    {cwd:executable ? os.tmpdir() : cwd, stdio:['ignore','pipe','inherit']});
  let browser;
  try {
    const first = await Promise.race([
      once(app.stdout, 'data').then(([c]) => String(c).split(/\s+/)[0]),
      once(app, 'exit').then(() => { throw Error('viewer did not start'); })
    ]);
    assert.match(first, /^http:\/\/127\.0\.0\.1:[0-9]+$/);
    browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    for (const mobile of [false, true]) await exercise(browser, first, mobile);
  } finally {
    app.kill();
    if (browser) await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
