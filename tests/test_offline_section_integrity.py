"""Regression tests using generated numbered sections. No external recordings."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet
from tests.test_native_stats import attribute, resource
from tests.test_player_state_service import recording
from vg.core.native_query import GameTime, RecordTime, select_native_query
from vg.core.replay_input import ReplayInputError, discover_replay_files, replay_sections, select_replay
from vg.core.replay_output import ReplayOutputError, ReportInputs, validate_report_outputs
from vg.decoder_v2 import batch_decode, decode_match, index_export
from vg.decoder_v2.player_state import decode_player_state


class SectionIntegrityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / 'inputs'
        self.source.mkdir()
        self.start = self.source / 'sample.0.vgr'
        self.data = recording()
        self.start.write_bytes(self.data)
        self.out = self.root / 'report.json'
        self.event = anchor(1, 101) + attribute(1) + resource(1, 50, 6)

    def cli(self, module, *argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = module.main([str(arg) for arg in argv])
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def hashes(self):
        return {p: sha256(p.read_bytes()).hexdigest() for p in self.source.rglob('*.vgr')}

    def test_oversize_suffix_is_a_per_input_error_not_a_struct_crash(self):
        (self.source / f'sample.{2**64}.vgr').write_bytes(self.event)
        (self.source / 'ok.0.vgr').write_bytes(self.data)
        self.out.write_text('prior')
        with self.assertRaises(ReplayInputError) as caught:
            replay_sections(self.start)
        self.assertEqual(caught.exception.code, 'replay_malformed')
        code, _, error = self.cli(decode_match, self.start, '-o', self.out)
        self.assertEqual(code, 2)
        self.assertIn('replay_malformed', error)
        self.assertEqual(self.out.read_text(), 'prior')
        for fmt in ('safe-json', 'state-json'):
            code, text, _ = self.cli(batch_decode, self.source, '--format', fmt)
            self.assertEqual(code, 1)
            result = json.loads(text)
            self.assertEqual((result['succeeded'], result['failed']), (1, 1))
            self.assertEqual(result['results'][1]['error_code'], 'replay_malformed')

    def test_sparse_indices_do_not_expand_to_an_array_of_missing_files(self):
        last = 2**64 - 1
        for n in (2, 3, last):
            (self.source / f'sample.{n}.vgr').write_bytes(anchor(1, 101))
        result = decode_player_state(self.start)
        self.assertEqual(result.support_status, 'mixed_segments')
        self.assertFalse(result.players)
        coverage = result.query_timing['coverage']
        self.assertEqual(coverage['missing_section_ranges'], [[1, 1], [4, last - 1]])
        self.assertEqual(coverage['duplicate_section_groups'], [[2, 3, last]])

    def test_conflicting_mode_anchors_prevent_cross_section_stat_updates(self):
        tail = self.source / 'sample.1.vgr'
        tail.write_bytes(self.event)
        self.assertEqual(decode_player_state(self.start).players[0].kills, 2)
        tail.write_bytes(anchor(1, 101, b'*GameMode_HF_Ranked*') + attribute(1) + resource(1, 50, 6))
        for opts in ((), ('--at-game-time', 100), ('--at-record-time', 0)):
            with self.subTest(opts=opts):
                code, text, _ = self.cli(decode_match, self.start, *opts)
                self.assertEqual(code, 0)
                state = json.loads(text)
                self.assertEqual(state['support_status'], 'mixed_segments')
                self.assertEqual(state['players'], [])
                self.assertFalse(state['definitive_analysis']['eligible'])
        capture = decode_match.decode_match(str(self.start), at_game_time=101).to_dict()
        self.assertFalse(capture['evidence']['native_clock']['valid'])
        self.assertNotIn('kills', capture['accepted_fields'])

    def test_missing_mode_cannot_hide_a_conflict_or_invent_one(self):
        frames = [(0, self.data), (1, anchor(1, 101, b''))]
        self.assertTrue(select_native_query(frames).valid)
        frames.append((2, anchor(2, 102, b'*GameMode_HF_Ranked*')))
        self.assertEqual(select_native_query(frames).status, 'mixed_segments')

    def test_empty_tail_cannot_borrow_a_same_named_sibling_from_another_directory(self):
        other = self.source / 'other'
        other.mkdir()
        (other / 'sample.0.vgr').write_bytes(recording(counters=(7, 0, 0, 0)))
        (other / 'sample.1.vgr').write_bytes(self.event)
        (self.source / 'sample.1.vgr').write_bytes(b'')
        before = self.hashes()
        code, text, error = self.cli(decode_match, self.start)
        self.assertEqual((code, text), (2, ''))
        self.assertIn('replay_empty', error)
        for module, opts in ((batch_decode, ()), (batch_decode, ('--format', 'state-json')),
                             (index_export, ())):
            with self.subTest(module=module.__name__, opts=opts):
                code, text, _ = self.cli(module, self.source, *opts)
                self.assertEqual(code, 1)
                report = json.loads(text)
                self.assertEqual((report['succeeded'], report['failed']), (1, 1))
                self.assertEqual([(row['input_id'], row['error_code']) for row in report['results']],
                                 [('other/sample.0.vgr', None), ('sample.0.vgr', 'replay_empty')])
                self.assertEqual(report['duplicate_recording_groups'], [])
                if opts:
                    self.assertEqual(report['states'][0]['players'][0]['kills'], 8)
        self.assertEqual(before, self.hashes())

    def test_duplicate_action_section_never_replays_gold_or_counters_twice(self):
        (self.source / 'sample.1.vgr').write_bytes(self.event)
        once = decode_player_state(self.start)
        self.assertEqual((once.players[0].kills, once.players[0].gold_balance), (2, 75.5))
        (self.source / 'sample.2.vgr').write_bytes(self.event)
        before = self.hashes()
        for kwargs in ({}, {'at_game_time': 100}, {'at_record_time': 1}):
            result = decode_player_state(self.start, **kwargs)
            self.assertEqual(result.support_status, 'mixed_segments')
            self.assertIn('byte-identical', result.support_reason)
            self.assertEqual(result.players, ())
            self.assertFalse(result.definitive_analysis['eligible'])
            self.assertEqual(result.query_timing['coverage']['duplicate_section_groups'], [[1, 2]])
        capture = decode_match.decode_match(str(self.start), at_game_time=101).to_dict()
        self.assertFalse(capture['evidence']['native_clock']['valid'])
        self.assertNotIn('kills', capture['accepted_fields'])
        self.assertEqual(before, self.hashes())

    def test_matching_timestamp_or_repeated_anchor_alone_is_not_a_duplicate_action(self):
        first = anchor(1, 101)
        frames = [(0, self.data), (1, first), (2, first),
                  (3, first + attribute(1)), (4, first + resource(1, 2, 6))]
        query = select_native_query(frames)
        self.assertTrue(query.valid, query.reason)
        for cutoff in (None, GameTime(101), RecordTime(1)):
            duplicate = select_native_query([*frames, (5, frames[3][1])], cutoff)
            self.assertEqual(duplicate.status, 'mixed_segments')
            self.assertEqual(list(duplicate.records()), [])

    def test_numeric_aliases_are_errors_and_separate_families_survive(self):
        (self.source / 'sample.01.vgr').write_bytes(self.event)
        (self.source / 'sample.1.vgr').write_bytes(self.event)
        (self.source / 'other.0.vgr').write_bytes(self.data)
        report = batch_decode.decode_state_batch(str(self.source))
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['results'][-1]['error_code'], 'replay_ambiguous')
        self.assertEqual([s['input_id'] for s in report['states']], ['other.0.vgr'])

    def test_missing_start_is_accounted_once_without_inventing_or_reading_a_start(self):
        for suffix in ('10', '2', '4'):
            (self.source / f'part.one.{suffix}.vgr').write_bytes(self.event)
        (self.source / 'padded.00.vgr').write_bytes(self.data)
        (self.source / '._ignore.1.vgr').write_bytes(b'ignored')
        (self.source / '__MACOSX').mkdir()
        (self.source / '__MACOSX' / 'meta.4.vgr').write_bytes(b'ignored')
        (self.source / 'other.text.vgr').write_bytes(b'ignored')
        self.assertEqual(discover_replay_files(self.source), (self.start,))
        self.assertEqual(select_replay(self.source), self.start)
        before = self.hashes()
        for module, opts in ((batch_decode, ()), (batch_decode, ('--format', 'state-json')),
                             (index_export, ())):
            code, text, _ = self.cli(module, self.source, *opts)
            self.assertEqual(code, 1)
            report = json.loads(text)
            self.assertEqual([report[k] for k in ('status', 'discovered', 'succeeded', 'failed')],
                             ['partial', 3, 1, 2])
            self.assertEqual([(r['input_id'], r['error_code']) for r in report['results']],
                [('padded.00.vgr', 'replay_missing_start'), ('part.one.2.vgr', 'replay_missing_start'),
                 ('sample.0.vgr', None)])
            for name in ('part.one.2.vgr', 'part.one.10.vgr', 'part.one.0.vgr'):
                code, _, _ = self.cli(module, self.source, *opts, '-o', self.source / name)
                self.assertEqual(code, 2)
            self.assertEqual(before, self.hashes())

    def test_orphan_only_is_failed_not_empty(self):
        self.start.rename(self.source / 'sample.1.vgr')
        report = batch_decode.decode_state_batch(str(self.source))
        self.assertEqual((report['status'], report['failed'], report['states']), ('failed', 1, []))

    def test_exact_copy_groups_do_not_collapse_inputs_or_distinct_recordings(self):
        for folder, data in (('a', self.data), ('b', self.data + packet(1, 1))):
            (self.source / folder).mkdir()
            (self.source / folder / 'sample.0.vgr').write_bytes(data)
        for build in (batch_decode.decode_state_batch, batch_decode.decode_replay_batch,
                      index_export.build_index_ready_export):
            report = build(str(self.source))
            self.assertEqual(report['succeeded'], 3)
            self.assertEqual(report['duplicate_recording_groups'], [['a/sample.0.vgr', 'sample.0.vgr']])

    def test_literal_brackets_protect_current_future_and_hardlinked_siblings(self):
        frame0 = self.start.rename(self.source / '[3v3].0.vgr')
        sibling = self.source / '[3v3].1.vgr'
        sibling.write_bytes(self.event)
        hard = self.root / 'hard.json'
        os.link(sibling, hard)
        inputs = ReportInputs(replays=(frame0,))
        self.assertIn(sibling, inputs.sources())
        self.assertNotIn(self.source / '3.1.vgr', inputs.sources())
        for output in (sibling, self.source / '[3v3].2.vgr', hard):
            with self.subTest(output=output), self.assertRaises(ReplayOutputError):
                validate_report_outputs(inputs, (output,))
        validate_report_outputs(inputs, (self.source / '3.1.vgr',))
        sibling.write_bytes(self.event + packet(2, 1))
        with self.assertRaises(ReplayOutputError):
            inputs.recheck()
