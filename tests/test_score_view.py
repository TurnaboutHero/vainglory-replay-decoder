"""New navigation metadata stays separate from both the directory and exports."""
from base64 import b64decode
import gzip
import json
import unittest

from tests import test_score_cli
from vg.decoder_v2.record_inspection import Inspection, SCORE_GROUPS
from vg.decoder_v2.record_view import package, render


class ScoreView(unittest.TestCase):
    setUp = test_score_cli.ScoreCli.setUp

    def test_group_lists_follow_cli_and_do_not_repurpose_a_directory_bit(self):
        before = Inspection(self.path, transitions=True)
        after = Inspection(self.path, scores=True)
        for raw in (False, True):
            old, new = package(before, raw=raw), package(after, raw=raw)
            self.assertNotIn('scores', old)
            self.assertEqual(old['directory'], new['directory'])
            self.assertEqual(old['pages'], new['pages'])
            index = json.loads(gzip.decompress(b64decode(new['scores'])))
            merged = {n: dict(v) for n, v in index['rows']}
            extracted = {n: v.pop('amounts') for n, v in merged.items() if 'amounts' in v}
            self.assertEqual(extracted, after.amounts.rows)
            self.assertEqual(merged, after.scores.rows)
            self.assertEqual({key: list(after.select(group=key)) for key in SCORE_GROUPS}, index['groups'])
            self.assertNotIn('HIDDEN_LABEL', json.dumps(index))
            for n, item in index['rows']:
                self.assertEqual(after.row(n)['score_evidence'], item)
                self.assertNotIn('next', item)

    def test_additional_comparisons_preserve_the_sparse_union_and_order(self):
        self.path.write_bytes(test_score_cli.long_sample())
        x = Inspection(self.path, scores=True)
        index = json.loads(gzip.decompress(b64decode(package(x)['scores'])))
        self.assertEqual([n for n, _ in index['rows']], x.score_indices())
        for n, data in index['rows']:
            self.assertEqual(x.row(n)['score_evidence'], data)
        for name in SCORE_GROUPS:
            self.assertEqual(list(x.select(group=name)), index['groups'][name])

    def test_score_tab_is_fully_opt_in(self):
        before = render(Inspection(self.path, transitions=True))
        page = render(Inspection(self.path, scores=True))
        for needle in ('loadScores(', 'showScores(', 'scorePanel', '점수 대조', 'data-score-filter'):
            self.assertNotIn(needle, before)
            self.assertIn(needle, page)
        self.assertNotIn('HIDDEN_LABEL', page)
