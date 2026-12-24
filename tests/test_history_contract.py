"""A future local data provider can replace the JSON without supplying markup or links."""

import copy
from pathlib import Path
import tempfile
import unittest

from tests.test_history_data import fixture, labels
from vg.decoder_v2.history_contract import validate_index
from vg.decoder_v2.history_data import collect_history


class HistoryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, first = fixture(root)
            b, second = fixture(root, 'middle', 5, middle=True)
            first.update(winner_side='orange', winner_basis='documented_screen_side')
            cls.sample, _ = collect_history([a, a, b], labels(root, first, second), root / 'screens')

    def invalid(self, select, **fields):
        data = copy.deepcopy(self.sample)
        select(data).update(fields)
        with self.assertRaises(ValueError):
            validate_index(data)

    def test_local_game_keys_and_input_audit_must_agree(self):
        self.assertEqual(validate_index(self.sample), {'M001', 'M003'})
        for value in (None, [], {}, {'schema_version': 'v0'}):
            with self.assertRaises(ValueError):
                validate_index(value)
        self.invalid(lambda d: d, schema_version='unknown')
        self.invalid(lambda d: d, name_mode='public')
        self.invalid(lambda d: d['inputs'][0], path='not part of the transport')
        self.invalid(lambda d: d['counts'], included=3)
        self.invalid(lambda d: d['games'][1], id='M001')
        self.invalid(lambda d: d['games'][1], id='../foreign')

    def test_names_and_identity_are_scoped(self):
        def player(d):
            return d['games'][0]['players'][0]

        self.invalid(player, display_name='not allowed in alias mode')
        self.invalid(player, account_id=5)
        self.invalid(player, key='P2')
        self.invalid(player, team=2)
        self.invalid(player, items=[])
        self.invalid(player, screen_fields=['net_worth'])
        self.invalid(lambda d: player(d)['metrics'], assists=None)
        self.invalid(lambda d: d['games'][0]['teams'][0]['metrics'], kills=0)
        self.invalid(lambda d: d['games'][0]['teams'][1]['metrics'], net_worth=float('nan'))

    def test_screen_does_not_imply_a_server_result_or_a_new_clock(self):
        for field in ('winner', 'match_date', 'duration_seconds', 'patch', 'server_result'):
            self.invalid(lambda d: d['games'][0], **{field: 1})
        self.invalid(lambda d: d['games'][0], screen_winner_basis=None)
        self.invalid(lambda d: d['games'][0], screen_winner_team=True)
        self.invalid(lambda d: d['games'][1], screen_winner_team=1, screen_winner_basis='documented_screen_side')
        self.invalid(lambda d: d['games'][1], requested_game_time=1)
        self.invalid(lambda d: d['games'][1], clock='record_order_only')
        self.invalid(lambda d: d['games'][0]['players'][0]['moments'][0], tick=0)
        self.invalid(lambda d: d['games'][0]['players'][0]['moments'][-1], tick=10**7)
        self.invalid(lambda d: d['games'][0]['players'][0], moments=[])
