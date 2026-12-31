"""End-to-end intake with independently specified synthetic labels and sections."""

import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_evidence_events import kill
from tests.test_native_inventory import anchor, packet
from tests.test_native_stats import attribute
from tests.test_player_state_actor_evidence import create_recording
from vg.core.replay_output import ReplayOutputError
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.comparison_inputs import collect
from vg.decoder_v2.screen_evidence import audit_screens


def case(root, size=3, *, name='case', team=2, reason=0, stage='final', tail=None):
    """The expected totals come directly from the scenario, not a decoder."""
    p = root / (name + '.0.vgr')
    screens = root / 'screens'
    screens.mkdir(exist_ok=True)
    image = screens / (name + '.png')
    image.write_bytes(('private screen ' + name).encode())
    frame, ids = create_recording(size)
    for i in range(1, 11):
        frame += packet(i, 0xffff)
        if i == 4:
            frame += attribute(i, entity=ids[0]) + attribute(i, index=42, entity=ids[size])
        if i == 9:
            frame += attribute(i, entity=ids[-1])
    if tail is None:
        tail = packet(10, 0x03f1, struct.pack('>IBB', team, reason, 0)) + packet(10, 0xffff)
    frame += tail
    p.write_bytes(frame)
    final = stage == 'final'
    rows = [dict(player=f'P{i+1}', side='blue' if i < size else 'orange',
                 kills=i + (i == 0) + (final and i == 2 * size - 1), deaths=1 + (i == size), assists=0)
            for i in range(2 * size)]
    review = dict(source='manual_visual', banner='victory' if final else 'in_play',
                  team_kills=[sum(r['kills'] for r in rows if r['side'] == s) for s in ('blue', 'orange')],
                  outer_icons=[2, 4], display_seconds=10 if final else 7, playback='unknown', events=[])
    obs = dict(replay_scope=frame_scope([(0, frame)]), stage=stage,
               screen_sha256=hashlib.sha256(image.read_bytes()).hexdigest(), rows=rows, review=review)
    if not final:
        obs['at_game_time'] = 7
    return p, obs


def manifest(root, *observations):
    f = root / 'observations.json'
    f.write_text(json.dumps(dict(schema_version='vg.comparison-observations.v1',
                                 observations=observations)), encoding='utf-8')
    return f


def add_clip(root, obs):
    e = kill(team_size=len(obs['rows']) // 2, killer_side='blue', victim_side='orange', before=[0, 1], after=[1, 2],
             victim='P' + str(len(obs['rows']) // 2 + 1))
    for i, x in enumerate('123'):
        (root / 'screens' / (x + '.jpg')).write_bytes(('a' + x).encode())
    obs['review']['events'].append(e)
    return e


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.screens = self.root / 'screens'

    def audit(self, *observations, paths=None):
        self.path = manifest(self.root, *observations)
        data, self.guard = audit_screens(paths or [self.root], self.path, self.screens)
        return data

    def test_no_result_from_banner_reason_or_counter_coincidence(self):
        p, obs = case(self.root)
        data = self.audit(obs)
        g, = data['games']
        self.assertEqual((g['screen']['banner'], g['request']['team']), ('victory', 2))
        self.assertEqual(g['request']['following_same_time'], 1)
        self.assertEqual(g['status']['winner_side'], 'ambiguous')
        self.assertEqual(g['status']['end_cue'], 'ambiguous')
        self.assertEqual(g['status']['objective'], 'not_covered')
        self.assertEqual(g['status']['kill'], 'not_covered')
        self.assertIsNone(g['documented_team'])
        self.assertIsNone(g['exact_end_seconds'])
        self.assertIsNone(g['server_result'])
        self.assertEqual((len(g['windows']), g['events']), (2, []))
        self.assertIsNone(data['event_labels']['kill']['precision'])
        self.assertEqual(data['agreement']['queued_team']['compared'], 0)
        self.assertEqual(data['coverage']['winner_side']['eligible'], 1)
        self.assertEqual(data['agreement']['display']['matched'], 1)
        self.assertEqual(data['coverage']['exact_end']['observed'], 0)
        self.assertFalse(data['server_result_certified'])

    def test_mismatches_preserve_observations_and_do_not_become_corrections(self):
        _, obs = case(self.root, reason=2)
        obs.update(winner_side='blue', winner_basis='documented_screen_side')
        obs['review'].update(banner='surrender', display_seconds=8, assumed_speed=0.8)
        data = self.audit(obs)
        g, = data['games']
        self.assertEqual(g['request']['reason_code'], 2)
        self.assertEqual(g['documented_team'], 1)
        self.assertEqual(g['status']['end_cue'], 'observed')
        self.assertEqual(g['display']['delta'], -2)
        self.assertEqual(g['display']['seconds'], 10)
        self.assertEqual(g['conditional']['status'], 'matched')
        self.assertEqual(data['agreement']['queued_team']['mismatch'], 1)
        self.assertEqual(data['agreement']['queued_team']['agreement'], 0)
        self.assertEqual(data['agreement']['display']['matched'], 0)
        self.assertEqual(data['agreement']['scenario']['compared'], 1)
        self.assertIsNone(g['exact_end_seconds'])
        obs['review'].update(banner='defeat')
        self.assertEqual(self.audit(obs)['games'][0]['status']['end_cue'], 'ambiguous')

    def test_seek_is_never_pooled_with_normal_clock_checks(self):
        _, obs = case(self.root)
        obs['review']['playback'] = 'seek'
        data = self.audit(obs)
        self.assertEqual(data['agreement']['display']['compared'], 0)
        self.assertEqual(data['games'][0]['display']['status'], 'seek_excluded')
        self.assertEqual(data['games'][0]['screen']['display_seconds'], 10)
        self.assertIsNone(data['games'][0]['exact_end_seconds'])

    def test_unknown_request_team_and_reversed_screen_order(self):
        _, obs = case(self.root, team=0)
        obs.update(winner_side='blue', winner_basis='documented_screen_side')
        for row in obs['rows']:
            row['side'] = 'orange' if row['side'] == 'blue' else 'blue'
        obs['review']['team_kills'].reverse()
        g, = self.audit(obs)['games']
        self.assertIsNone(g['request']['team'])
        self.assertEqual(g['documented_team'], 2)
        self.assertEqual(g['side_check'], 'unavailable')

    def test_new_fields_never_change_an_existing_export(self):
        _, obs = case(self.root)
        with_review, _, _ = collect([self.root], manifest(self.root, obs), self.screens)
        obs.pop('review')
        plain, _, _ = collect([self.root], manifest(self.root, obs), self.screens)
        self.assertEqual(with_review, plain)
        data = self.audit(obs)
        self.assertEqual(data['coverage']['banner']['not_covered'], 1)
        self.assertIsNone(data['agreement']['display']['agreement'])

    def test_mid_screen_never_counts_an_end_or_includes_later_changes(self):
        _, obs = case(self.root, size=5, stage='mid')
        add_clip(self.root, obs)
        data = self.audit(obs)
        g, = data['games']
        self.assertEqual((g['at']['tick'], len(g['windows'])), (7, 1))
        self.assertIsNone(g['request'])
        self.assertIsNone(g['display'])
        self.assertEqual(g['status']['kill'], 'observed')
        self.assertEqual(g['events'][0]['counter_check'], 'matched')
        self.assertEqual(data['coverage']['winner_side']['eligible'], 0)
        self.assertEqual(data['coverage']['kill']['observed'], 1)
        self.assertEqual(data['event_labels']['kill']['predictions'], 0)
        self.assertEqual(data['agreement']['counter_bracket']['matched'], 1)
        obs['review']['display_seconds'] = 8
        self.assertEqual(self.audit(obs)['inputs'][0]['reason'], 'invalid_review')

    def test_unsupported_or_missing_end_records_have_no_results(self):
        for tail in (b'', packet(10, 0x03f1), packet(10, 0x03f1, bytes(6)) + packet(10, 0x03f1)):
            _, obs = case(self.root, tail=tail)
            data = self.audit(obs)
            self.assertEqual(data['games'], [])
            self.assertEqual(data['counts']['excluded'], 1)

    def test_duplicate_recordings_do_not_multiply_the_denominator(self):
        p, obs = case(self.root)
        add_clip(self.root, obs)
        alt = self.root / 'alternate.0.vgr'
        alt.write_bytes(p.read_bytes())
        data = self.audit(obs, paths=[p, alt, p])
        self.assertEqual(data['counts']['duplicate'], 2)
        self.assertEqual(data['coverage']['kill']['eligible'], 1)
        self.assertEqual(data['event_labels']['kill']['observed'], 1)
        self.assertNotIn(obs['screen_sha256'], json.dumps(data))
        self.assertNotIn(obs['replay_scope'], json.dumps(data))

    def test_foreign_clip_shared_by_distinct_games_and_changed_sources(self):
        _, a = case(self.root, name='first')
        _, b = case(self.root, 5, name='second')
        add_clip(self.root, a)
        add_clip(self.root, b)
        data = self.audit(a, b)
        self.assertEqual(data['event_labels']['kill']['ambiguous'], 2)
        self.assertEqual(data['coverage']['kill']['observed'], 0)
        (self.screens / '2.jpg').write_bytes(b'other')
        with self.assertRaises(ReplayOutputError):
            self.guard.recheck()
        data = self.audit(a)
        self.assertEqual(data['games'][0]['events'][0]['reason'], 'missing_frames')

    def test_invalid_annotations_and_score_contradictions_are_quarantined(self):
        for bad in (dict(source='decoder'), dict(banner='in_play'), dict(playback='unknown_speed'),
                    dict(assumed_speed=False), dict(display_seconds=True), dict(outer_icons=[False, 3]),
                    dict(team_kills=[2, 9]), dict(events=None), dict(winner_side='blue')):
            _, obs = case(self.root)
            obs['review'].update(bad)
            data = self.audit(obs)
            self.assertEqual(data['counts']['excluded'], 1, bad)
            self.assertEqual(data['inputs'][0]['reason'], 'invalid_review')
        _, obs = case(self.root)
        obs['rows'][0]['side'] = 'orange'
        self.assertEqual(self.audit(obs)['inputs'][0]['reason'], 'screen_mismatch')

    def test_wrong_screen_missing_manifest_or_duplicate_keys(self):
        p, obs = case(self.root)
        obs['screen_sha256'] = '0' * 64
        self.assertEqual(self.audit(obs)['inputs'][0]['reason'], 'screen_missing')
        with self.assertRaises(ValueError):
            audit_screens([p], None, None)
        self.path.write_text('{"observations": [], "observations": []}')
        with self.assertRaises(ValueError):
            audit_screens([p], self.path, self.screens)

    def test_clock_offset_is_a_mismatch_not_a_missing_prediction(self):
        _, obs = case(self.root)
        e = add_clip(self.root, obs)
        e['seconds'] = [2, 5, 7]
        data = self.audit(obs)
        check = data['agreement']['counter_bracket']
        self.assertEqual((check['eligible'], check['compared'], check['mismatch']), (1, 1, 1))
        self.assertEqual(check['timing_mismatch'], 1)
        self.assertIsNone(data['event_labels']['kill']['precision'])

    def test_shared_picture_cannot_support_two_different_clocks(self):
        _, a = case(self.root, name='first')
        _, b = case(self.root, 5, name='second')
        b['screen_sha256'] = a['screen_sha256']
        b['review']['display_seconds'] = 11
        data = self.audit(a, b)
        self.assertEqual([r['reason'] for r in data['inputs']], ['screen_conflict'] * 2)

    def test_shared_final_screen_cannot_select_a_terminal_check_by_input_order(self):
        first, a = case(self.root, name='first', team=1)
        a.update(winner_side='blue', winner_basis='documented_screen_side')
        a['review']['playback'] = 'full'
        fields = ('team', 'unknown_team', 'reason', 'eof', 'seek', 'speed', 'speed_missing', 'label_missing')
        for field in fields:
            # Vary the opaque byte so even the playback-only cases have two scopes.
            team = {'team': 2, 'unknown_team': 0x101}.get(field, 1)
            request = struct.pack('>IBB', team, 2 if field == 'reason' else 0, 1)
            tail = packet(10, 0x03f1, request) + packet(11 if field == 'eof' else 10, 0xffff)
            other, b = case(self.root, name='other', tail=tail)
            b.update(screen_sha256=a['screen_sha256'], winner_side='blue',
                     winner_basis='documented_screen_side')
            b['review']['playback'] = 'seek' if field == 'seek' else 'full'
            a['review']['assumed_speed'] = 1 if field in ('speed', 'speed_missing') else None
            if field == 'speed':
                b['review']['assumed_speed'] = 5
            if field == 'label_missing':
                b['review'].pop('display_seconds')
            for paths in ([first, other], [other, first]):
                with self.subTest(field=field, reversed=paths[0] == other):
                    data = self.audit(a, b, paths=paths)
                    self.assertEqual([r['reason'] for r in data['inputs']], ['conflicting_observations'] * 2)
                    self.assertEqual(data['games'], [])
                    for key in ('display', 'queued_team', 'scenario', 'supplied_speed_only'):
                        self.assertEqual(data['agreement'][key]['compared'], 0)
                        self.assertIsNone(data['agreement'][key]['agreement'])

    def test_equivalent_endpoints_still_count_once(self):
        _, a = case(self.root, name='first', team=2)
        tail = packet(10, 0x03f1, struct.pack('>IBB', 2, 0, 1)) + packet(10.75, 0xffff)
        _, b = case(self.root, name='other', tail=tail)
        b['screen_sha256'] = a['screen_sha256']
        a['review']['assumed_speed'], b['review']['assumed_speed'] = 1, 1.0
        data = self.audit(a, b)
        self.assertEqual(data['counts']['duplicate'], 1)
        self.assertEqual(data['agreement']['display']['matched'], 1)
        self.assertEqual(data['agreement']['queued_team']['compared'], 0)
        self.assertEqual(data['agreement']['supplied_speed_only']['matched'], 1)
        self.assertIsNone(data['games'][0]['exact_end_seconds'])
        self.assertIsNone(data['games'][0]['server_result'])

    def test_same_projected_second_can_have_different_speed_estimates(self):
        first, a = case(self.root, name='first')
        other, b = case(self.root, name='other')
        section = anchor(10, 10, b'*GameMode_HF_Ranked*')
        other.with_name('other.1.vgr').write_bytes(section)
        b['replay_scope'] = frame_scope([(0, other.read_bytes()), (1, section)])
        b['screen_sha256'] = a['screen_sha256']
        a['review']['assumed_speed'] = b['review']['assumed_speed'] = 5
        for p, obs, expected in ((first, a, 50), (other, b, 10)):
            g, = self.audit(obs, paths=[p])['games']
            self.assertEqual(g['display']['seconds'], 10)
            self.assertEqual(g['conditional']['seconds'], expected)
        self.assertEqual(self.audit(a, b)['counts']['excluded'], 2)

    def test_only_a_disputed_final_image_excludes_its_linked_group(self):
        first, a = case(self.root, name='first')
        second, b = case(self.root, name='second', team=1)
        # Equal player writes on distinct screens keep the existing deduplication.
        self.assertEqual(self.audit(a, b)['counts']['duplicate'], 1)
        third, c = case(self.root, name='third', reason=2)
        c['screen_sha256'] = b['screen_sha256']
        spare, d = case(self.root, size=5, name='spare')
        paths = [first, second, third, spare]
        data = self.audit(a, b, c, d, paths=paths)
        self.assertEqual([r['reason'] for r in data['inputs']], ['conflicting_observations'] * 3 + [None])
        self.assertEqual([g['id'] for g in data['games']], ['M004'])
        comparison, _, _ = collect(paths, self.path, self.screens)
        self.assertEqual(comparison['counts']['included'], 2)
        self.assertEqual(comparison['counts']['duplicate'], 2)

    def test_no_raw_high_team_or_conflicting_cross_stage_annotation(self):
        _, obs = case(self.root, team=0x102)
        obs.update(winner_side='orange', winner_basis='documented_screen_side')
        g, = self.audit(obs)['games']
        self.assertEqual(g['side_check'], 'unavailable')
        _, obs = case(self.root, stage='mid')
        obs['winner_side'] = 'orange'
        self.assertFalse(self.audit(obs)['games'])

    def test_no_window_precision_or_inferred_relationships(self):
        _, obs = case(self.root)
        data = self.audit(obs)
        self.assertEqual(data['window_counts'], {'same_tick': 1, 'single': 1, 'complex': 0})
        self.assertEqual(data['games'][0]['windows'][0]['pattern'], 'same_tick')
        self.assertIsNone(data['event_labels']['kill']['total_events'])
