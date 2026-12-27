// Optional integration test. Creates only synthetic recordings in a disposable directory.
'use strict';
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright');

const generate=String.raw`
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from tests.test_history_data import fixture, labels
from tests.test_match_timeline import end
from tests.test_native_inventory import grant, packet
from tests.test_native_stats import resource
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.history_db import main
from vg.decoder_v2.history_ingest import ingest

root=Path(sys.argv[1])
db=root/'owner.db'
a,x=fixture(root,'long',label='별빛')
data=a.read_bytes()
assert data.endswith(end(189))
data=(data[:-len(end(189))]+grant(189,definition=459,instance=2300,actor=70000)
      +b''.join(packet(t,0xffff) for t in range(190,620,5))+end(620))
a.write_bytes(data)
x.update(replay_scope=frame_scope([(0,data)]),version=dict(value='2.9',source='explicit_label'))
b,y=fixture(root,'short',label='Mix［한Ａ］',extra=resource(189,8,7,entity=70000))
c,z=fixture(root,'mid',5,middle=True,label='</script><img src=x onerror=alert(1)>')
ingest(db,[a,b,c,a],observations=labels(root,x,y,z),screens=root/'screens',private_names=True)
proof=root/'patches.json'
proof.write_text(json.dumps(dict(schema_version='vg.history-patches.v1',patches=[dict(
    replay_scope=x['replay_scope'],screen_sha256=x['screen_sha256'],
    source='visible_patch_on_paired_screen',patch='2.9')])))
args=['heroes','--db',str(db),'--private-names','--patch-evidence',str(proof)]
for fmt in ('html','zip'):
    assert main([*args,'--format',fmt,'-o',str(root/('report.'+fmt))])==0
with ZipFile(root/'report.zip') as z:
    for name in ('index.html','matches/M001.html','heroes.json'):
        dest=root/name
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(z.read(name))
empty=root/'empty.db'
assert main(['init','--db',str(empty)])==0
assert main(['heroes','--db',str(empty),'-o',str(root/'empty.html')])==0
`;

async function exercise(browser, root, width, embedded) {
  const small=width<=880, faults=[];
  const ctx=await browser.newContext({offline:true,serviceWorkers:'block',locale:'ko-KR',isMobile:small,
    hasTouch:small,viewport:{width,height:900}});
  ctx.setDefaultTimeout(10000);
  ctx.on('request',r=>{if(!/^(file|blob):/.test(r.url())) faults.push('network');});
  ctx.on('page',p=>{
    p.on('pageerror',e=>faults.push(e.message));
    p.on('dialog',async d=>{faults.push('dialog');await d.dismiss();});
    p.on('console',m=>{if(m.type()==='error') faults.push(m.text());});
  });
  const p=await ctx.newPage(), node=s=>p.locator(s);
  const click=s=>small?node(s).tap():node(s).press('Enter');
  const fits=async()=>assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  const open=async name=>{
    await p.goto(pathToFileURL(path.join(root,name)).href);
    await node('#hh-app[data-ready=true]').waitFor();
  };
  try {
    await open('empty.html');
    assert.ok(await node('#hh-blank').isVisible());
    await open(embedded?'report.html':'index.html');
    await fits();
    await click('#hh-audit');
    assert.match(await node('#notes-body').innerText(),/총 3개/);
    await click('#notes .close');
    await click('#hh-sizes [value="5"]');
    assert.equal(await node('#hh-stage').inputValue(),'mid');
    await node('#hh-person').fill('</scr');
    assert.equal(await node('.hh-row').count(),2);
    assert.equal(await node('img').count(),0);
    await click('.hh-row[data-slot=P1] .hh-identity');
    assert.match(await node('#who').textContent(),/<\/script>/);
    assert.equal(await node('img').count(),0);
    await click('.hh-backlink');
    await click('#hh-sizes [value="3"]');
    const patch=node('#hh-patch');
    assert.equal(await patch.locator('option').count(),2);
    await patch.selectOption({label:'패치 미상'});
    await node('#hh-person').fill('한a');
    assert.equal(await node('.hh-row').count(),2);
    await patch.selectOption({label:'패치 2.9 · 화면 표기'});
    if (!small) {
      await node('#hh-home').focus();
      await p.keyboard.press('/');
      assert.equal(await p.evaluate(()=>document.activeElement.id),'hh-query');
    }
    await node('#hh-query').fill('없는 영웅');
    assert.ok(await node('#hh-none').isVisible());
    await click('#hh-clear');
    await node('#hh-query').fill('링');
    assert.match(await node('#hh-title').innerText(),/링고/);
    assert.equal(await node('.hh-row').count(),6);
    await click('[data-pane=items]');
    assert.equal(await node('#hh-when').inputValue(),'1');
    await node('#hh-bags').selectOption('pairs');
    assert.equal(await node('.hh-itemcount').textContent(),'1/6');
    await click('.hh-item');
    assert.equal(await node('.hh-row').count(),1);
    assert.equal(await node('#hh-track b').allTextContents().then(a=>a.join(',')),'1 / 6,1 / 6,— / 0,— / 0');
    await click('#hh-track button:nth-child(3)');
    assert.equal(await node('.hh-row').count(),0);
    await click('#hh-track button:nth-child(2)');
    await click('.hh-path summary');
    assert.equal(await node('.hh-path [data-jump]').count(),2);
    await fits();
    const point=JSON.parse(fs.readFileSync(path.join(root,'heroes.json'))).mapped.M001[1].at;
    const link='.hh-row .hh-links [data-jump=items]:last-child';
    assert.equal(await node(link).getAttribute('data-tick'),String(point.tick));
    let dest;
    if (embedded) {
      await click(link);
      await node('#frame iframe').waitFor();
      dest=await (await node('iframe').elementHandle()).contentFrame();
    } else [dest]=await Promise.all([ctx.waitForEvent('page'),click(link)]);
    await dest.waitForFunction(t=>document.querySelector('#g-tick')?.textContent==='Tick '+t &&
      document.querySelector('#g-a')?.value==='P1' && document.querySelector('#g-build-title')?.tabIndex===-1,point.tick);
    if (embedded) await click('#viewer .close'); else await dest.close();
    await click('[data-pane=growth]');
    await node('#hh-measure').selectOption('gold_gap');
    await click('.hh-column:first-child');
    assert.equal(await node('.hh-row [data-jump=flow]').count(),6);
    await node('#hh-measure').selectOption('gold_per_minute');
    assert.equal(await node('.hh-row[data-slot=P1] [data-jump=growth]').count(),2);
    await fits();
    await click('#hh-history');
    await node('#query').fill('별빛');
    assert.equal(await node('.result').count(),1);
    await click('.result');
    assert.match(await node('#match-title').textContent(),/M001/);
    await click('.hh-backlink');
    assert.equal(await patch.locator('option:checked').textContent(),'패치 2.9 · 화면 표기');
    assert.deepEqual(faults,[]);
    console.log('heroes OK',width,embedded?'embedded':'linked');
  } finally {await ctx.close();}
}
(async()=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'hero-test-'));
  try {
    execFileSync(process.env.PYTHON||'python3',['-B','-X','utf8','-c',generate,root]);
    const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    try {
      for (const embedded of [true,false]) for(const width of [1440,390,320]) await exercise(browser,root,width,embedded);
    } finally {await browser.close();}
  } finally {fs.rmSync(root,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
