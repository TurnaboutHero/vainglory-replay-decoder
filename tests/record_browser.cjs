// Optional, offline interaction checks. All replays here are synthetic.
'use strict';
const {chromium} = require('playwright');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const assert = require('node:assert/strict');
const {pathToFileURL} = require('node:url');

const generate = String.raw`
from pathlib import Path
import struct, sys
from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_native_stats import resource, attribute
from tests.test_record_fields import hero, delta
from vg.decoder_v2.inspect_records import main
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_view import render

d = Path(sys.argv[1])
p = d / 'x.0.vgr'
h = bytearray(hero())
struct.pack_into('>II', h, 10, 243, 42)
s = bytearray(hero(2, 7, 10))
struct.pack_into('>II', s, 10, 243, 42)
struct.pack_into('>f', s, 10 + 298, 1)  # repeated snapshot agrees with the last kill counter
bad = b'</script><script>alert("injected")</script>'
p.write_bytes(anchor(0,0) + roster(7,b'PrivateName') + h + attribute(1, 0, mode=1)
              + attribute(1, 1) + resource(1,17,index=8) + delta() + s
              + packet(2,0xffff,bad) * 2048 + packet(3,0x043f,struct.pack('>II26x',7,0xffffffff))
              + attribute(3, 0))  # a zero delta is not a fresh measurement
# Stamp the model operations and check at the same time, in the original order.
p.write_bytes(p.read_bytes().replace(delta(), packet(1, 0x0434, delta()[10:]), 1)
              .replace(s, packet(1, 0x03f3, s[10:]), 1))
def export(file, *opts):
    assert main([str(p), '--format', 'html', '-o', str(d / file), *opts]) == 0
export('private.html','--raw')
x = Inspection(p)
x.state.profiles[0]['hero'] = bad.decode()
(d/'main.html').write_text(render(x), encoding='utf-8')
p.write_bytes(anchor(0, 10) + packet(2,7))
p.with_name('x.1.vgr').write_bytes(anchor(2, 3))
export('mixed.html')
p.with_name('x.1.vgr').write_bytes(b'')
p.write_bytes(b'bad')
export('empty.html')
from tests.test_evidence_view import example
p = d / 'research.0.vgr'
example(p)
export('research.html','--field-evidence')
from tests.test_packed_sections import block
p = d / 'packed.0.vgr'
p.write_bytes(block() + block(1))
export('packed.html', '--packed')
(d/'boundary').write_text(str(len(block())), encoding='ascii')
from tests.test_progression_evidence import hero as baseline, grant, step, close
p = d / 'progression.0.vgr'
p.write_bytes(anchor(0, 0) + roster(7) + roster(8) + baseline() + baseline(actor=8))
# Both players close at #10, but the action observed at #9 belongs to P2.
p.with_name('progression.1.vgr').write_bytes(
    anchor(1, 1) + baseline(1) + baseline(1, actor=8, ranks=(0,0,1), xp=1)
    + step(1, actor=8) + grant(1, actor=8) + close(2))
export('progression.html', '--progression-evidence')
from tests.test_observation_windows import snapshot
p.with_name('progression.2.vgr').write_bytes(
    anchor(3, 3) + baseline(3) + snapshot(3, actor=8, ranks=(0,0,1), xp=1, counters=(0,0,0,3)) + close(4))
export('changes.html', '--progression-evidence')
from tests.test_synchronous_xp import headers, group
p = d / 'sync.0.vgr'
p.write_bytes(headers() + group(1) + group(2.25) + close(3))
export('sync.html', '--progression-evidence')
from tests.test_combat_cli import sample
from tests.test_combat_evidence import signed, player
a, b = sample()
p = d / 'combat.0.vgr'
p.write_bytes(a)
p.with_name('combat.1.vgr').write_bytes(b[:-len(close(2.5))] + signed(2, -1) + close(2.5))
p.with_name('combat.2.vgr').write_bytes(anchor(3, 103) + player(3, hp=2) + close(3.5))
export('combat.html', '--combat-evidence')
p.with_name('combat.2.vgr').write_bytes(anchor(3, 103) + player(3, hp=2 + 2**-22) + close(3.5))
export('precision.html', '--combat-evidence')
p.with_name('combat.2.vgr').write_bytes(anchor(3, 1))
export('broken.html', '--combat-evidence')
from tests.test_status_cli import status_sample
a, b = status_sample()
p = d / 'lifetime.0.vgr'
p.write_bytes(a)
p.with_name('lifetime.1.vgr').write_bytes(b)
export('status.html', '--status-evidence')
p.with_name('lifetime.1.vgr').write_bytes(b + b'x')
export('status-cut.html', '--status-evidence')
from tests.test_transition_cli import transition_sample
p = d / 'switch.0.vgr'
for inverse, page in ((False, 'chains.html'), (True, 'losses.html')):
    a, b = transition_sample(inverse)
    p.write_bytes(a)
    p.with_name('switch.1.vgr').write_bytes(b)
    export(page, '--transition-evidence')
p.with_name('switch.1.vgr').write_bytes(b + b'x')
export('chopped.html', '--transition-evidence')
from tests.test_score_cli import sample as score_sample, long_sample
p = d / 'score.0.vgr'
p.write_bytes(score_sample())
export('scores.html', '--score-evidence')
p.write_bytes(score_sample(140))
export('resource-amounts.html', '--score-evidence')
p.write_bytes(score_sample()+b'x')
export('no-scores.html', '--score-evidence')
from tests.test_score_evidence import expire as score_end
p.write_bytes(long_sample() + score_end(6.5))
export('earlier.html', '--score-evidence')
`;

async function test(browser, dir, width) {
  const mobile = width < 700;
  const context = await browser.newContext({offline:true, locale:'ko-KR', serviceWorkers:'block',
    isMobile:mobile, hasTouch:mobile, viewport:{width, height:900}});
  const page = await context.newPage(), errors = [];
  page.setDefaultTimeout(9000);
  page.on('pageerror', e => errors.push(e.name));
  page.on('dialog', async dialog => { errors.push('dialog'); await dialog.dismiss(); });
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('request', req => {if (!/^(file|blob):/.test(req.url())) errors.push('network');});
  const el = id => page.locator(id);
  const run = id => mobile ? el(id).tap() : el(id).press('Enter');
  const go = async (file,hash='') => {
    await page.goto(pathToFileURL(path.join(dir,file)).href + hash);
    await page.waitForSelector('#app');
  };
  const at = async n => page.waitForSelector('#detail[data-record="' + n + '"]');
  const jump = async (axis, value) => {
    await el('#axis').selectOption(axis);
    await el('#where').fill(String(value));
    await run('#jump button');
  };
  const fit = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  try {
    await go('main.html','#record=2049');
    await at(2049);
    await fit();
    await run('#tickFirst');
    await at(8);
    await run('#tickLast');
    await at(2055);
    await run('#next');
    await at(2056);
    await run('#body button[title]');
    await at(2);
    await jump('offset','0/0');
    await at(0);
    await jump('tick',1);
    await at(3);
    if (!mobile) {
      await page.keyboard.press('ArrowRight');
      await at(4);
    }
    await jump('time',1);
    await at(7);
    await run('[data-tab="xp"]');
    assert.equal(await el('#body tr').count(),4);
    assert.equal(await el('#body td').getByText('일치',{exact:true}).count(),3);
    assert((await el('#body').textContent()).includes('후속 관측'));
    await fit();
    await el('#group').selectOption('unchanged');
    await el('#metric').selectOption('kills');
    await el('#ref').fill('p1');
    await at(3);
    assert.equal(await el('#list button').count(),2);
    await run('[data-tab="state"]');
    assert((await el('#body').textContent()).includes('동일값'));
    await jump('seq',2057);
    await at(2057);
    assert((await el('#body table tbody tr:first-child').textContent()).includes('이전값'));
    await jump('seq',3);
    await at(3);
    await el('#ref').fill('missing');
    await page.waitForSelector('#detail',{state:'hidden'});
    assert((await el('#list').textContent()).includes('없습니다'));
    await run('#clear');
    await at(3);
    await run('[data-tab="fields"]');
    await el('#group').selectOption('opaque');
    await at(8);
    await run('#forward');
    await at(20);
    await run('#back');
    await at(8);
    assert.equal(await el('[data-tab="raw"]').isVisible(),false);
    await run('#audit');
    assert((await el('#help').textContent()).includes('페이로드'));
    assert((await el('#help').textContent()).includes('갱신하지 않은 연산 1건'));
    await run('#close');
    await go('private.html','#record=8');
    await at(8);
    await run('[data-tab="raw"]');
    assert((await el('#body pre').textContent()).includes('3c 2f'));
    await fit();
    await go('mixed.html');
    await at(0);
    assert((await el('#warning').textContent()).includes('시계'));
    await jump('game',10);
    assert((await el('#notice').textContent()).includes('시계'));
    await go('empty.html');
    assert(await el('#empty').isVisible());
    await run('#audit');
    assert((await el('#help').textContent()).includes('truncated_header'));
    await go('research.html','#record=6');
    await at(6);
    await run('#body .evidence-band button');
    await at(5);
    await el('#ref').fill('B1');
    await at(3);
    assert.equal(await el('#list button').count(),2);
    await run('#clear');
    await el('#group').selectOption('drift');
    await at(9);
    await run('[data-tab="xp"]');
    assert((await el('#body').textContent()).includes('구간 대조'));
    await run('#next');
    await at(12);
    await run('[data-tab="vectors"]');
    assert.equal(await el('#body svg circle').count(),1);
    for (const control of ['#save','#exportPage']) {
      const saved = page.waitForEvent('download');
      await run(control);
      const content = fs.readFileSync(await (await saved).path(),'utf8');
      const entry = control === '#save' ? JSON.parse(content) :
        content.trim().split('\n').map(line => JSON.parse(line)).find(r => r.seq === 12);
      assert(Object.is(entry.vector_samples.P1.values[1], -0), 'signed zero in snapshot');
      assert(Object.is(entry.fields.find(f => f.name === 'component_2').value, -0), 'signed zero in operands');
    }
    await fit();
    await run('[data-step="-1"]');
    await at(9);
    await run('[data-step="1"]');
    await at(12);
    assert(await el('[data-step="1"]').isDisabled());
    await run('[data-tab="evidence"]');
    assert((await el('#body').textContent()).includes('보류'));
    await fit();
    await go('packed.html', '#record=0');
    await at(0);
    const boundary = Number(fs.readFileSync(path.join(dir, 'boundary'), 'utf8'));
    await jump('physical',boundary);
    await at(21);
    assert((await el('#facts').textContent()).includes('파일 내 오프셋'));
    await jump('physical',boundary+1);
    assert((await el('#notice').textContent()).includes('시작 위치'));
    await fit();
    await go('progression.html');
    await at(9);
    assert.equal(await el('.picker .token').textContent(), 'P2');
    assert((await el('.target-slot').textContent()).includes('번호 8'));
    await fit();
    await run('.witness button[title="#10"]');
    await at(10);
    assert.equal(await el('.picker .token').textContent(), 'P2');
    assert.equal(await el('#body table').count(), 2);
    assert((await el('#body').textContent()).includes('묶음 끝'));
    const file = page.waitForEvent('download');
    await run('#save');
    const check = JSON.parse(fs.readFileSync(await (await file).path(), 'utf8'));
    assert.equal(check.advancement_before.profile, 'unobserved');
    assert.equal(check.advancement_after.profile, 'wide_tick');
    assert.deepEqual(check.advancement.checks[1].ranks.wide_tick_sources, [9]);
    await run('.witness button[title="#9"]');
    await at(9);
    await el('#group').selectOption('profile');
    await at(10);
    await el('#group').selectOption('progression-review');
    await page.waitForSelector('#detail', {state:'hidden'});
    await el('#group').selectOption('skills');
    await at(3);
    await fit();
    await go('changes.html');
    await el('#group').selectOption('unexplained');
    await at(14);
    assert.equal(await el('.picker .token').textContent(), 'P2');
    assert((await el('#body .warning').textContent()).includes('미확정'));
    assert((await el('#body table').first().textContent()).includes('CS'));
    await fit();
    await go('sync.html');
    await el('#group').selectOption('synchronous-xp');
    await at(19);
    await run('#next');
    await at(25);
    assert((await el('#body').textContent()).includes('1.250초'));
    await fit();
    await run('#body .witness button:has-text("P3 #21")');
    await at(21);
    assert.equal(await el('[data-tab="fields"]').getAttribute('aria-pressed'), 'true');
    await go('combat.html');
    await at(10);
    assert.equal(await el('[data-tab="combat"]').getAttribute('aria-pressed'), 'true');
    assert((await el('#body').textContent()).includes('사망 기록의 출처 대조'));
    await fit();
    await run('[data-jump="9"]');
    await at(9);
    assert((await el('#body').textContent()).includes('영점 도달'));
    await run('[data-jump="10"]');
    await at(10);
    await run('[data-pool-filter="projectile"]');
    await at(7);
    await el('#ref').fill('T2'); // fifth reference in the extended directory
    await at(7);
    assert((await el('#body').textContent()).includes('투사체 참조 대조'));
    await run('[data-jump="6"]');
    await at(6);
    await run('[data-pool-filter="timing-distinct"]');
    await at(18);
    await run('.pool-overview summary');
    await fit();
    const download = page.waitForEvent('download');
    await run('#save');
    const timing = JSON.parse(fs.readFileSync(await (await download).path(), 'utf8'));
    assert.deepEqual(timing.pool_timing[0].matches, [true, false]);
    assert.equal(timing.combat_before.P1.value[0], 2);
    assert.equal(timing.combat_after.P1.source, 17);
    assert(!JSON.stringify(timing).includes('HIDDEN_LABEL'));
    await el('#group').selectOption('combat-mismatch');
    await at(13);
    await fit();
    // Opening another bookmark in the same file does not reload the page.
    await page.goto(pathToFileURL(path.join(dir, 'combat.html')).href + '#record=17');
    await at(17);
    assert.equal(await el('#group').inputValue(), '');
    assert.equal(await el('#detail').getAttribute('data-record'), '17');
    await page.goto(pathToFileURL(path.join(dir, 'combat.html')).href + '#record=70000');
    await page.waitForFunction(() => document.getElementById('notice').textContent.includes('벗어'));
    assert.equal(await el('#detail').getAttribute('data-record'), '17');
    assert(page.url().endsWith('#record=17'));
    await page.goto(pathToFileURL(path.join(dir, 'combat.html')).href + '#record=0');
    await at(0);
    const jumpFile = page.waitForEvent('download');
    await run('#save');
    const firstRow = JSON.parse(fs.readFileSync(await (await jumpFile).path(), 'utf8'));
    assert.equal(firstRow.seq, 0);
    await page.goto(pathToFileURL(path.join(dir, 'combat.html')).href + '#record=3.5');
    await page.waitForFunction(() => location.hash === '#record=0');
    assert.equal(await el('#detail').getAttribute('data-record'), '0');
    await go('precision.html', '#record=17');
    await at(17);
    // The two distinct f32 words would both be rounded to "2" at four decimals.
    assert((await el('#body').textContent()).includes('2.000000238418579'));
    await fit();
    await go('broken.html', '#record=9');
    await at(9);
    assert((await el('#body').textContent()).includes('계산을 보류'));
    await fit();
    await go('status.html');
    await at(21);
    assert.equal(await el('[data-tab="status"]').getAttribute('aria-pressed'), 'true');
    const selector = '[aria-label="대조할 상태 키"]';
    assert.equal(await el(selector).inputValue(), '0');
    assert((await el('.status-observation').textContent()).includes('다른 키 시간값'));
    await fit();
    await run('[data-status-jump="timer"]');
    await at(9);
    await run('[data-status-jump="earlier"]');
    await at(5);
    await run('[data-status-jump="close"]');
    await at(21);
    await run('[aria-label="다음 키"]');
    assert.equal(await el(selector).inputValue(), '1');
    assert((await el('.status-observation').textContent()).includes('0443 수량 대입'));
    await run('[data-status-jump="repeat"]');
    await at(20);
    await run('[data-status-jump="prior"]');
    await at(21);
    assert.equal(await el(selector).inputValue(), '1');
    await el(selector).selectOption('0');
    await el('.status-scope').selectOption('status-quantity');
    assert.equal(await el(selector).inputValue(), '1');
    assert.equal(await el(selector + ' option').count(), 1);
    await el('.status-scope').selectOption('all');
    await run('[data-status-filter="status-mismatch"]');
    await at(21);
    assert.equal(await el(selector).inputValue(), '1');
    await run('[data-status-jump="previous"]');
    await at(7);
    await run('[data-status-jump="opening"]');
    await at(6);
    await run('[data-status-jump="next"]');
    await at(7);
    await run('[data-status-filter="source-review"]');
    await at(13);
    assert((await el('#body').textContent()).includes('단일 참조'));
    await run('[data-status-jump="input"]');
    await at(12);
    await run('[data-status-jump="later"]');
    await at(13);
    await fit();
    const sourceDownload = page.waitForEvent('download');
    await run('#save');
    const saved = JSON.parse(fs.readFileSync(await (await sourceDownload).path(), 'utf8'));
    assert.equal(saved.status_evidence.source.candidate_equal, true);
    assert.equal(saved.combat.source_check.equal, false);
    assert.equal(saved.status_evidence.source.crossing, 8);
    assert.equal(saved.wire_hex, undefined);
    await run('[data-tab="combat"]');
    assert.equal(await el('[data-tab="combat"]').getAttribute('aria-pressed'), 'true');
    await el('#group').selectOption('status-marker');
    await at(11);
    assert((await el('#body').textContent()).includes('0446 표식'));
    await run('[data-tab="fields"]');
    await fit();
    await go('status-cut.html', '#record=5');
    await at(5);
    assert((await el('#body').textContent()).includes('비교를 보류'));
    await fit();
    await go('chains.html');
    await at(20);
    const pair = '.transition-comparison';
    assert.equal(await el('.status-scope').inputValue(), 'timer-peer');
    assert.equal(await el(pair).getAttribute('data-opening'), '5');
    assert((await el(pair).textContent()).includes('불일치 → 일치'));
    assert.equal(await el('.transition-route b').count(), 3);
    await run('.transition-calculation summary');
    assert((await el('.transition-calculation').textContent()).includes('허용차  0.05초'));
    await run('[data-transition-jump="candidate"]');
    await at(12);
    assert((await el('#body').textContent()).includes('보조 수치'));
    await run('[data-status-jump="transition-return"]');
    await at(20);
    assert.equal(await el(pair).getAttribute('data-opening'), '5');
    await run('[data-status-filter="key-switch"]');
    await page.waitForSelector(pair + '[data-opening="6"]');
    await run('[data-transition-jump="selected"]');
    await at(9);
    await run('[data-status-jump="transition-return"]');
    await at(20);
    assert.equal(await el(selector).inputValue(), '1');
    await run('[data-status-filter="transition-held"]');
    await page.waitForSelector(pair + '[data-opening="7"]');
    assert((await el(pair).textContent()).includes('±0.05초'));
    await run('.transition-summary summary');
    assert((await el('.transition-summary').textContent()).includes('끝이 가장 늦은'));
    await fit();
    await go('losses.html');
    await at(20);
    await run('[data-status-filter="transition-hurt"]');
    await page.waitForFunction(()=>document.querySelector('.status-scope')?.value === 'transition-hurt');
    assert.equal(await el(selector + ' option').count(), 2);
    assert((await el(pair).textContent()).includes('일치 → 불일치'));
    await run('[aria-label="다음 키"]');
    assert((await el(pair).textContent()).includes('일치 → 불일치'));
    const checkFile = page.waitForEvent('download');
    await run('#save');
    const checked = JSON.parse(fs.readFileSync(await (await checkFile).path(), 'utf8'));
    assert.equal(checked.transition_evidence[0].timing.after, false);
    assert.equal(checked.transition_evidence[1].key.after, false);
    assert.equal(checked.transition_evidence[2].key.after, null);
    assert(!JSON.stringify(checked).includes('HIDDEN_LABEL'));
    await fit();
    await go('chopped.html', '#record=5');
    await at(5);
    assert((await el('#body').textContent()).includes('비교를 보류'));
    assert.equal(await el(pair).count(), 0);
    await fit();
    await go('scores.html');
    await at(19);
    assert.equal(await el('[data-tab="scores"]').getAttribute('aria-pressed'), 'true');
    assert((await el('.score-strip').textContent()).includes('영웅 외'));
    await fit();
    await run('[data-score-jump="15"]');
    await at(15);
    await run('[data-score-jump="19"]');
    await at(19);
    await run('[data-score-filter="assist-prediction"]');
    await at(23);
    const firstWeight = page.waitForEvent('download');
    await run('#save');
    const prediction = JSON.parse(fs.readFileSync(await (await firstWeight).path(), 'utf8'));
    assert.equal(prediction.score_evidence.forecast.remaining, 1);
    assert(!('share' in prediction.score_evidence));
    assert(!JSON.stringify(prediction).includes('HIDDEN_LABEL'));
    await run('[data-score-jump="27"]');
    await at(27);
    assert((await el('.score-card').textContent()).includes('어시스트 입력 수'));
    await run('.score-notes summary');
    await fit();
    await run('[data-score-jump="25"]');
    await at(25);
    await run('[data-score-filter="score-change"]');
    await at(19);
    await run('[data-tab="status"]');
    assert.equal(await el('.score-card').count(), 0);
    await go('resource-amounts.html', '#record=22');
    await at(22);
    assert((await el('.score-card').textContent()).includes('보조값을 읽기 전'));
    assert((await el('.score-card').textContent()).includes('n = 2'));
    await run('[data-score-jump="18"]');
    await at(18);
    await run('[data-score-jump="22"]');
    await at(22);
    await run('[data-score-jump="23"]');
    await at(23);
    assert((await el('.score-card').textContent()).includes('보조값의 n'));
    await run('[data-score-filter="amount-prior"]');
    await at(22);
    await run('[data-score-jump="27"]');
    await at(27);
    assert((await el('.score-card').textContent()).includes('구간 안 A 개수'));
    await fit();
    await go('earlier.html', '#record=17');
    await at(17);
    assert((await el('.score-card').textContent()).includes('앞선 5초'));
    await run('[data-score-jump="14"]');
    await at(14);
    await run('[data-score-jump="17"]');
    await at(17);
    await run('[data-score-jump="29"]');
    await at(29);
    assert((await el('.score-card').textContent()).includes('누락 1명'));
    assert((await el('.score-card').textContent()).includes('이 행부터 집계에서 제외'));
    assert((await el('.score-card').textContent()).includes('최대 0.1초'));
    await fit();
    await run('[data-score-jump="30"]');
    await at(30);
    await run('[data-score-filter="actor-difference"]');
    await at(29);
    await run('[data-score-jump="17"]');
    await at(17);
    await run('[data-score-filter="actor-prior"]');
    await at(17);
    await run('.score-notes summary');
    assert((await el('.score-notes').textContent()).includes('발신 후보'));
    await fit();
    await go('no-scores.html', '#record=19');
    await at(19);
    assert((await el('#body').textContent()).includes('점수 연결을 보류'));
    await fit();
    assert.deepEqual(errors, []);
    console.log('record inspector offline viewport',width,'passed');
  } finally { await context.close(); }
}
(async()=>{
  const dir = fs.mkdtempSync(path.join(os.tmpdir(),'inspection-'));
  try {
    execFileSync(process.env.PYTHON || 'python3',['-B','-c',generate,dir],
                 {cwd:path.resolve(__dirname,'..')});
    const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    try {
      for(const w of [1440,390,320]) await test(browser,dir,w);
    } finally { await browser.close(); }
  } finally { fs.rmSync(dir,{force:true, recursive:true}); }
})().catch(e=>{console.error(e);process.exitCode=1;});
