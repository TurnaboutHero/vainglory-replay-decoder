"""Offline browser acceptance. Optional Playwright, no server or downloads.

Run python -B -m tests.viewer_browser. The same exercise() can drive a local
offscreen WebEngine test adapter. All HTML, mutations and input files are
created in a temporary directory. Never use these controls on real captures.
"""

import base64
import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_native_stats import attribute, resource
from tests.test_player_state_service import recording, state_snapshot
from tests.test_player_state_actor_evidence import create_recording
from tests.test_replay_viewer import MODULE, unpack
from tests.viewer_example import example
from vg.core import native_stats
from vg.decoder_v2.record_playback import viewer


def equal(got, expected, note):
    if got != expected:
        raise AssertionError(f'{note}: expected {expected!r}, got {got!r}')


def manual(n):
    """Independent transcription of the fixture design, no product functions."""
    a = b = ['—'] * 7
    if n >= 3:
        a = ['3' if n < 5 else '4' if n == 5 else '5', '1', '7', '42' if n < 9 else '43',
             '350' if n < 8 else '425.25', '1150' if n < 8 else '1225.25',
             'Weapon Blade ×1 · Weapon Blade ×1']
    if n >= 4:
        b = ['0', '2', '5', '0' if n < 14 else '보류', '0', '700',
             {10:'Weapon Blade ×1', 11:'Weapon Blade ×0'}.get(n, '없음')]
    return a + b


@dataclass(frozen=True)
class Note:
    source: str
    address: tuple
    status: str
    value: str | None


def grade(decoder, visible, expected, note, review):
    """Synthetic controls only. Never turn agreement into screen verification."""
    if not note or not review:
        decision = 'withheld_missing'
    elif len({expected.source, note.source, review.source}) < 3:
        decision = 'withheld_duplicate'
    elif not note.address == review.address == expected.address:
        decision = 'withheld_context'
    elif not (note.status == review.status == expected.status and note.value == review.value == expected.value):
        decision = 'withheld_conflict'
    else:
        decision = 'synthetic_only'
    return dict(ui_vs_decoder='match' if visible == str(decoder) else 'mismatch',
                decoder_vs_fixture='match' if str(decoder) == expected.value else 'mismatch',
                external_note=decision, original_screen='unverified')


def prepare(root):
    def export(name, data, index=0, tail=None):
        recording_path = root / (name + '.0.vgr')
        recording_path.write_bytes(data)
        if tail is not None:
            (root / (name + '.1.vgr')).write_bytes(tail)
        dest = root / (name + '.html')
        subprocess.run([sys.executable, '-B', '-m', MODULE, recording_path, '--synthetic',
                        '--verify', '--record', str(index), '-o', dest], timeout=60, check=True)
        equal(recording_path.read_bytes(), data, 'read-only input')
        return dest

    healthy = export('normal', example(), 4)
    source = root / 'normal.0.vgr'
    text = healthy.read_text(encoding='utf-8')
    original = re.search(r'<script>(.*?)</script>', text, re.S)[1]
    insertion = 'el.textContent = format(c);'
    equal(original.count(insertion), 1, 'unique renderer injection')
    wrong = original.replace(insertion, "el.textContent = el.dataset.field === 'kills' && c.value === 4 ? '9' : format(c);")
    def digest(script):
        return base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    changed = text.replace(original, wrong).replace(digest(original), digest(wrong))
    equal(unpack(changed), unpack(text), 'UI mutation must leave all data unchanged')
    (root / 'ui.html').write_text(changed, encoding='utf-8')

    # Inject only into the existing reader in this test process. Both #33 and
    # #69 consume it. Their agreement alone cannot detect the wrong number.
    old_integer = native_stats._integer
    def bad_integer(number, *, signed=False):
        actual = old_integer(number, signed=signed)
        return 9 if signed and actual == 4 else actual
    with patch.object(native_stats, '_integer', side_effect=bad_integer):
        equal(viewer.main([str(source), '--record', '4', '--verify', '--synthetic',
                           '-o', str(root / 'reader.html')]), 0, 'mutant viewer export')
        bad = viewer.Playback(viewer.Inspection(source, evidence=True)).frame(5)
        equal(bad['after']['players']['P1']['kills']['value'], 9, 'bad #69')
        equal(viewer.decode_timeline(source)['changes'][2]['values']['kills'], 9, 'bad #33')
    equal(source.read_bytes(), example(), 'mutations leave input unchanged')
    export('unmapped', recording(), 3, anchor(1, 120) + packet(2, 0xffff))
    export('gap', recording() + attribute(8) + attribute(9, 4, mode=1), 3)
    export('reversal', anchor(0, 0) + packet(2, 0xffff), 1, anchor(2, 1.5) + packet(4, 0xffff))
    export('truncated', recording() + b'bad')
    export('singleton', anchor())
    export('linked', anchor(0, 0) + state_snapshot() + attribute(1) + roster(7, time=2), 3)
    export('unsupported', recording() + resource(1, float('nan'), index=6), 2)
    data, ids = create_recording(5)
    export('long', data + packet(1, 0xffff) * 1100 + attribute(2, 8, entity=ids[0]), 1121)


def exercise(browser, root):
    """Test the actual rendered text, independently of hidden data attributes."""
    def query(selector, prop='innerText'):
        return browser.eval('document.querySelector(' + json.dumps(selector) + ').' + prop)

    def choose(selector, value, event='change'):
        browser.eval('(()=>{const el=document.querySelector(' + json.dumps(selector) +
                     '); el.value=' + json.dumps(str(value)) +
                     '; el.dispatchEvent(new Event("' + event + '",{bubbles:true}));return true})()')

    click = browser.click
    def seek(n):
        choose('#slider', n, 'input')
    def pos(n):
        equal(query('#slider', 'value'), str(n), 'record selection')
    def at(key, field):
        return query(f'[data-player="{key}"] [data-field="{field}"]')
    def load(name):
        browser.open(root / (name + '.html'))
        equal(query('#app', 'hidden'), False, name + ' startup')

    load('normal')
    pos(4)
    equal(query('#pace', 'value'), 'row', 'synthetic demo preserves equal-stamp writes on play')
    equal(query('#recordClock'), '02:00.500', 'record clock')
    equal(query('#gameClock'), '00:35.500', 'projected clock')
    equal(query('#map', 'dataset.status'), 'withheld', 'no location evidence')
    equal(query('#map', "querySelectorAll('circle, [data-position], canvas, img').length"), 0, 'markers')
    for width in (320, 390, 810, 1280):
        browser.resize(width, 960)
        equal(browser.eval('window.innerWidth'), width, 'actual browser viewport')
        equal(browser.eval('document.documentElement.scrollWidth <= document.documentElement.clientWidth'),
              True, f'no page overflow at {width}')
        equal(browser.eval("document.querySelector('#recordClock').getBoundingClientRect().right + 4 < "
                           "document.querySelector('#gameClock').getBoundingClientRect().left"),
              True, f'clock separation at {width}')
    click('#nextRow')
    pos(5)
    equal(at('P1', 'kills'), '4', 'first assignment')
    click('#nextRow')
    pos(6)
    equal(at('P1', 'kills'), '5', 'second assignment')
    equal(query('#tie'), '1 · 총 3행', 'tie coordinate')
    equal(query('#selection','value'), 'P1', 'auto-follow changed player')
    equal(query('#evidence [data-field=kills] [data-phase=before]'), '4', 'comparison left')
    equal(query('#evidence [data-field=kills] [data-phase=after]'), '5', 'comparison right')
    click('#before')
    equal(at('P1', 'kills'), '4', 'precise pre-state')
    click('#after')
    click('#nextGroup')
    pos(8)
    click('#prevGroup')
    pos(5)
    browser.key('ArrowRight')
    pos(6)
    browser.key('Shift+ArrowRight')
    pos(8)
    click('#prevChange')
    pos(6)
    click('#nextChange')
    pos(8)
    choose('#unit', 'tick')
    choose('#address', '3:2')
    click('#jump button')
    pos(7)
    equal(at('P2', 'kills'), '0', 'explicit zero')
    equal(query('#evidence [data-field=kills] .source'), '출처 #7', 'explicit zero provenance')
    equal('재관측' in query('#evidence [data-field=kills]'), True, 'same-value assignment')
    choose('#address', '3:3')
    click('#jump button')
    pos(7)
    equal(query('#feedback', 'hidden'), False, 'invalid tie is rejected')
    click('[data-player=P1] button')
    equal(query('#follow','checked'), False, 'manual player selection pins detail')
    equal(query('#evidence [data-field=kills] .source'), '출처 #6', 'carried provenance')
    click('#evidence [data-field=kills] .source')
    pos(6)
    for n in range(16):
        seek(n)
        for side in ['before', 'after']:
            choose_side = query('#' + side, "getAttribute('aria-pressed')") != 'true'
            if choose_side:
                click('#' + side)
            shown = browser.eval("Array.from(document.querySelectorAll('#players [data-field]'),e=>e.innerText)")
            equal(shown, manual(n - int(side == 'before')), f'hand record {n} {side}')
    click('#home')
    pos(0)
    equal(query('#prevRow', 'disabled'), True, 'first boundary')
    click('#end')
    pos(15)
    equal(query('#nextGroup', 'disabled'), True, 'last boundary')

    # A slow clock should not reach the next group. A fast clock resolves all
    # ties. Record mode must still stop within the same group when paused.
    seek(4)
    choose('#pace', 'clock')
    choose('#speed', '0.25')
    click('#play')
    browser.wait(1200)
    click('#play')
    pos(4)
    equal(query('#playLabel'), '재생', 'pause')
    choose('#speed', '4')
    seek(4)
    click('#play')
    browser.wait_for("document.querySelector('#slider').value === '7'")
    browser.key('Escape')
    pos(7)
    browser.wait(320)
    pos(7)
    choose('#pace', 'row')
    choose('#speed', '1')
    seek(4)
    click('#play')
    browser.wait_for("document.querySelector('#slider').value === '5'")
    click('#play')
    browser.wait(550)
    pos(5)
    click('#play')
    seek(10)
    equal(query('#playLabel'), '재생', 'seek pauses')
    choose('#speed', '4')
    seek(14)
    click('#play')
    browser.wait_for("document.querySelector('#slider').value === '15'")
    equal(query('#playLabel'), '재생', 'automatic end')

    results = {}
    pixels = {}
    # Three explicitly simulated sources. This fixture is independent of the
    # reader and UI, not a claim of independent humans or an original capture.
    point = ('example', 5, 'after', 3, 0, 'P1', 'kills', 121.5, 36.5)
    design = Note('fixture', point, 'known', '4')
    note = Note('note', point, 'known', '4')
    review = Note('review', point, 'known', '4')
    for name in ('normal', 'ui', 'reader'):
        load(name)
        seek(5)
        decoder = unpack((root / (name + '.html')).read_text(encoding='utf-8'))['rows']['5']['P1.kills'][1]
        visible = at('P1', 'kills')
        equal([decoder, visible], {'normal':[4,'4'], 'ui':[4,'9'], 'reader':[9,'9']}[name], name)
        pixels[name] = hashlib.sha256(browser.crop('[data-player=P1] td:nth-child(2)')).hexdigest()
        results[name] = dict(decoder=decoder, displayed=visible, **grade(decoder, visible, design, note, review))
    typo = replace(note, value='9')
    for name, first, second, decision in [
        ('typo', typo, review, 'withheld_conflict'),
        ('agree_wrong', typo, replace(review, value='9'), 'withheld_conflict'),
        ('wrong_phase', replace(note, address=(*point[:2], 'before', *point[3:])), review, 'withheld_context'),
        ('wrong_tie', replace(note, address=('example', 6, 'after', 3, 1, *point[5:]), value='5'), review, 'withheld_context'),
        ('wrong_player', replace(note, address=(*point[:5], 'P2', *point[6:]), value='0'), review, 'withheld_context'),
        ('swapped_clocks', replace(note, address=(*point[:7], 36.5, 121.5)), review, 'withheld_context'),
        ('wrong_status', replace(note, status='unknown', value=None), review, 'withheld_conflict'),
        ('duplicate_note', note, note, 'withheld_duplicate'),
        ('missing_review', note, None, 'withheld_missing')]:
        control = results['normal']
        results[name] = grade(control['decoder'], control['displayed'], design, first, second)
        equal(results[name]['external_note'], decision, name)
    equal(pixels['normal'] != pixels['ui'], True, 'rendered KDA pixel change')
    equal(pixels['ui'], pixels['reader'], 'same visible wrong value in the different mutants')
    equal(results['ui']['ui_vs_decoder'], 'mismatch', 'render error detected')
    equal(results['reader']['ui_vs_decoder'], 'match', 'faithful rendering')
    equal(results['reader']['decoder_vs_fixture'], 'mismatch', 'shared decoder error detected')

    load('unmapped')
    equal(query('#gameClock'), '—', 'no game clock fallback')
    load('gap')
    equal(at('P1', 'kills'), '—', 'no gap carry')
    click('#nextRow')
    equal(at('P1', 'kills'), '4', 'new baseline')
    seek(2)
    choose('#pace', 'clock')
    click('#play')
    browser.wait_for("document.querySelector('#slider').value === '3'")
    equal(query('#playLabel'), '재생', 'clock stops after gap')
    equal(at('P1', 'kills'), '—', 'gap source is still unknown')
    load('linked')
    equal(query('#evidence [data-field=kills] .source'), '출처 #2', 'late source')
    equal('반영 #3' in query('#evidence [data-field=kills]'), True, 'late visibility')
    click('#evidence [data-field=kills] .source')
    pos(2)
    equal(at('P1', 'kills'), '—', 'no backdating')
    load('unsupported')
    equal(at('P1', 'gold_balance'), '보류', 'late failure holds affected category')
    equal(at('P1', 'kills'), '1', 'unrelated field remains visible')
    load('reversal')
    equal(query('#gameClock'), '00:02.000', 'before reversal')
    click('#nextGroup')
    pos(2)
    equal(query('#recordClock'), '00:02.000', 'equal stamps across two sections')
    equal(query('#gameClock'), '00:01.500', 'reversed projection, no sorting')
    load('truncated')
    equal(query('#pace', 'disabled'), True, 'structure-only playback')
    load('singleton')
    equal(query('#play', 'disabled'), True, 'no advance for one row')
    load('long')
    equal(query('#players', 'children.length'), 10, '5v5 layout')
    equal(at('P1', 'kills'), '8', 'long seek after checkpoint 1024')
    click('#prevRow')
    equal(at('P1', 'kills'), '0', 'long seek before write')
    return dict(manual_cells=448, kda_pixel_hashes=pixels, viewports=[320,390,810,1280], outcomes=results)


def main():
    from playwright.sync_api import sync_playwright
    with TemporaryDirectory() as tmp, sync_playwright() as api:
        root = Path(tmp)
        prepare(root)
        engine = api.chromium.launch(headless=True, executable_path=os.getenv('CHROMIUM_PATH'))
        context = engine.new_context(offline=True, reduced_motion='reduce', locale='ko-KR')
        page = context.new_page()
        issues = []
        page.on('pageerror', lambda e: issues.append(str(e)))
        page.on('request', lambda r: issues.append(r.url) if not r.url.startswith('file:') else None)
        class Browser:
            def open(self, path):
                page.goto(path.as_uri())
            def crop(self, selector):
                return page.locator(selector).screenshot()
            def resize(self, w, h):
                page.set_viewport_size({'width':w, 'height':h})
            def wait_for(self, expression):
                page.wait_for_function(expression, timeout=3000)
            eval = staticmethod(page.evaluate)
            click = staticmethod(page.click)
            key = staticmethod(page.keyboard.press)
            wait = staticmethod(page.wait_for_timeout)
        report = exercise(Browser(), root)
        equal(issues, [], 'page errors or network requests')
        print(json.dumps(dict(report, chromium=engine.version), ensure_ascii=False, indent=2))
        engine.close()


if __name__ == '__main__':
    main()
