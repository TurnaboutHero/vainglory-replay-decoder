"""Only synthetic recordings. Exercise the real comparison gates and name policy."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_flow_export import sample
from tests.test_growth_export import recording
from tests.test_match_timeline import end
from tests.test_native_stats import packet, resource
from vg.core.replay_output import ReplayOutputError
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.comparison_inputs import collect
from vg.decoder_v2.history_data import collect_history


def fixture(root, name='local', size=3, *, label='별', extra=b'', middle=False, token=None):
    frame = recording(size)[0]
    def padded(value):
        return value.ljust(64, b'\0')

    frame = frame.replace(padded(b'Same'), padded(label.encode()), 2) + extra
    p = root / (name + '.0.vgr')
    p.write_bytes(frame)
    images = root / 'screens'
    images.mkdir(exist_ok=True)
    screen = token or ('test ' + name).encode()
    (images / (name + '.png')).write_bytes(screen)
    # The 30s write adds 32 kills and the 95s write adds four at the other end.
    rows = [dict(player=f'P{i + 1}', side='blue' if i < size else 'orange',
                 kills=i + 32 * (i == 0) + 4 * (not middle and i == size * 2 - 1), deaths=1, assists=0)
            for i in range(size * 2)]
    obs = dict(replay_scope=frame_scope([(0, frame)]), screen_sha256=hashlib.sha256(screen).hexdigest(),
               rows=rows, stage='mid' if middle else 'final')
    if middle:
        obs['at_game_time'] = 73
    return p, obs


def labels(root, *rows):
    p = root / 'observations.json'
    p.write_text(json.dumps(dict(schema_version='vg.comparison-observations.v1', observations=rows)))
    return p


class HistoryDataTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_same_name_is_not_an_account_or_a_duplicate_key(self):
        a, first = fixture(self.root)
        copy = self.root / 'copy.0.vgr'
        copy.write_bytes(a.read_bytes())
        b, second = fixture(self.root, 'another', 5)
        first.update(winner_side='orange', winner_basis='documented_screen_side')
        args = [a, copy, a, b], labels(self.root, first, second), self.root / 'screens'
        original = collect(*args)[0]
        report, _ = collect_history(*args, private_names=True)
        self.assertEqual(report['counts'], original['counts'])
        self.assertEqual(report['counts']['duplicate'], 2)
        self.assertEqual([g['id'] for g in report['games']], ['M001', 'M004'])
        self.assertEqual([g['screen_winner_team'] for g in report['games']], [2, None])
        for g, ref in zip(report['games'], original['games'], strict=True):
            for k in ('winner', 'match_date', 'patch', 'server_result', 'duration_seconds'):
                self.assertIsNone(g[k])
            self.assertEqual([p['key'] for p in g['players'] if p['display_name'] == '별'], ['P1', 'P2'])
            for p, old in zip(g['players'], ref['players'], strict=True):
                self.assertEqual(p['items'], old['items'])
                self.assertEqual(p['metrics'], {k: old['metrics'][k] for k in p['metrics']})
                self.assertEqual(p['moments'][0]['tick'], g['at']['tick'])
        self.assertEqual(report['games'][0]['players'][0]['items'][0]['quantities'], [1])

    def test_default_hides_names_files_and_ids_and_never_promotes_a_request(self):
        p, _ = fixture(self.root, 'owner-probe', label='unique-probe')
        result, _ = collect_history([p])
        doc = json.dumps(result)
        for value in ('unique-probe', 'Same', 'owner-probe', str(self.root), 'native_actor_id',
                      'replay_scope', 'sha256:', 'screen_sha256', 'parsed_at', 'instance_id'):
            self.assertNotIn(value, doc)
        g, = result['games']
        self.assertEqual(g['stage'], 'recorded')
        self.assertIsNone(g['screen_winner_team'])
        self.assertTrue(all(p['display_name'] is None for p in g['players']))

    def test_mid_view_has_no_future_ticks_end_or_inventory(self):
        p, o = fixture(self.root, middle=True)
        docs = {}
        report, _ = collect_history([p], labels(self.root, o), self.root / 'screens', on_match=docs.__setitem__)
        g, = report['games']
        self.assertEqual(g['requested_game_time'], 73)
        self.assertEqual(g['at']['record_time'], 70)
        d = docs[g['id']]
        self.assertEqual(len(d['clock']['ticks']), g['at']['tick'] + 1)
        self.assertEqual(d['coverage']['last_game_time'], 70)
        self.assertEqual(d['end_request']['status'], 'unavailable')
        self.assertTrue(all(r['tick'] <= g['at']['tick'] and r.get('kind') != 'end_request'
                            for r in d['changes'] + d['team_series']))
        self.assertEqual(g['players'][0]['items'], [])
        self.assertTrue(all(m['record_time'] <= 70 for p in g['players'] for m in p['moments']))

    def test_missing_is_not_zero_and_control_characters_do_not_enter_name_index(self):
        p, _ = fixture(self.root, label='a\u202eb')
        data, actors = sample()
        q = self.root / 'partial.0.vgr'
        q.write_bytes(data + resource(181, float('nan'), 7, entity=actors[0]) + end(182))
        result, _ = collect_history([p, q], private_names=True)
        a, b = result['games']
        self.assertIsNone(a['players'][0]['display_name'])
        self.assertEqual(b['players'][0]['metrics']['assists'], 0)
        self.assertIsNone(b['players'][0]['metrics']['net_worth'])
        self.assertIsNone(b['teams'][0]['metrics']['net_worth'])

    def test_contradiction_and_gap_never_reach_link_builder(self):
        a, x = fixture(self.root, token=b'one')
        b, y = fixture(self.root, 'copy', extra=packet(189, 0xffff), token=b'one')
        x.update(winner_side='blue', winner_basis='documented_screen_side')
        y.update(winner_side='orange', winner_basis='documented_screen_side')
        for row in y['rows']:
            row['side'] = 'blue' if row['side'] == 'orange' else 'orange'
        c, z = fixture(self.root, 'gap', 5, extra=packet(230, 0xffff))
        z.update(stage='mid', at_game_time=210)
        pages = {}
        result, _ = collect_history([a, b, c], labels(self.root, x, y, z), self.root / 'screens',
                                    private_names=True, on_match=pages.__setitem__)
        self.assertEqual([r['reason'] for r in result['inputs']],
                         ['conflicting_observations'] * 2 + ['ambiguous_time'])
        self.assertFalse(pages or result['games'])

    def test_recheck_after_link_generation(self):
        a, _ = fixture(self.root)
        with self.assertRaises(ReplayOutputError):
            collect_history([a], on_match=lambda key, doc: a.write_bytes(b'changed'))
