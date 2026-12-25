import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
try:
    from PIL import Image
except ImportError:
    Image = None

from tests.test_native_stats import anchor, packet, snapshot
from vg.tools import screen_validation as sv


@unittest.skipIf(Image is None, "optional Pillow not installed")
class ScreenValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp)
        self.replay = self.root / 'match.0.vgr'
        self.replay.write_bytes(anchor(0, 100) + snapshot(0, (2,4,3,17), entity=7)
            + snapshot(0, (4,2,1,11), entity=8) + packet(10, 1))
        self.img = self.root / 'screen.png'
        Image.new('RGB', (10,10), 'blue').save(self.img)
        self.receipt = self.root / 'receipt.json'
        self.obs = self.root / 'observation.json'
        self.out = self.root / 'comparison.json'

    def make_receipt(self, stage='final_screen'):
        return sv.prepare(self.replay, self.img, stage, self.receipt)

    def observation(self, receipt):
        payload = dict(schema_version='vg.final-screen-observation.v1',
            replay_scope=receipt['replay_scope'], screenshot_sha256=receipt['screenshot_sha256'],
            capture_stage='final_screen', provenance=dict(transcription_method='manual_visual',
            observed_at_utc='2026-12-25T00:00:00Z'), screen_side_to_team={'blue':'left','orange':'right'},
            winner_screen_side=None, duration_display=None,
            players=[dict(entity_id_be=7,screen_side='blue',kills=2,deaths=4,assists=3,cs=17,gold_display=None),
                     dict(entity_id_be=8,screen_side='orange',kills=4,deaths=2,assists=1,cs=11,gold_display=None)])
        self.obs.write_text(json.dumps(payload),encoding='utf-8')
        return payload

    def test_receipt_binds_real_png_and_numbered_recording(self):
        r=self.make_receipt()
        self.assertEqual(r['image_size'],[10,10])
        self.assertEqual(r['screenshot_sha256'],hashlib.sha256(self.img.read_bytes()).hexdigest())
        self.assertIsNone(r['captured_at_utc'])
        self.assertFalse(r['authenticated_replay'])
        self.assertFalse(r['verified_video_frame'])
        self.assertFalse(r['accepted_for_index'])
        self.assertEqual(sv._validate(self.replay,self.img,self.receipt),r)

    def test_replay_or_image_change_detected(self):
        self.make_receipt()
        Image.new('RGB',(10,10),'red').save(self.img)
        with self.assertRaisesRegex(ValueError,'Screenshot differs'):
            sv._validate(self.replay,self.img,self.receipt)

    def test_replay_change_detected(self):
        self.make_receipt()
        self.replay.write_bytes(self.replay.read_bytes()+packet(11,1))
        with self.assertRaisesRegex(ValueError,'Replay differs'):
            sv._validate(self.replay,self.img,self.receipt)

    def test_no_overwrite(self):
        self.make_receipt()
        before=self.receipt.read_bytes()
        with self.assertRaises(FileExistsError):
            self.make_receipt()
        self.assertEqual(before,self.receipt.read_bytes())

    def test_no_midgame_eof_comparison(self):
        r=self.make_receipt('mid_scoreboard')
        self.observation(r)
        with self.assertRaisesRegex(ValueError,'Only final-screen'):
            sv.compare(self.replay,self.img,self.receipt,self.obs,self.out)
        self.assertFalse(self.out.exists())

    def test_actual_comparator_and_ocr_multiset(self):
        r=self.make_receipt()
        manual=self.observation(r)
        retained={'schema_version':'vg.screen-ocr-candidate.v1','capture':r,
                  'parsed':{'left':[{'kills':2,'deaths':4,'assists':3}],
                            'right':[{'kills':9,'deaths':2,'assists':1}]}}
        ocr=self.root/'ocr.json'
        ocr.write_text(json.dumps(retained))
        parsed={'teams':{'left':[{'name':'same','team':'left','entity_id':1792}],
                         'right':[{'name':'same','team':'right','entity_id':2048}]}}
        with patch('vg.analysis.final_screen_comparison.VGRParser') as parser:
            parser.return_value.parse.return_value=parsed
            result=sv.compare(self.replay,self.img,self.receipt,self.obs,self.out,ocr)
        self.assertEqual(result['comparison']['matched_fields'],8)
        self.assertFalse(result['accepted_for_index'])
        self.assertEqual(result['ocr_review']['sides']['blue']['matched_rows'],1)
        self.assertEqual(result['ocr_review']['sides']['orange']['unmatched_candidate_rows'],1)
        self.assertEqual(result['ocr_review']['sides']['orange']['missing_expected_rows'],1)
        self.assertFalse(result['ocr_review']['player_identity_verified'])

    def test_invalid_ocr_receipt_rejected(self):
        r=self.make_receipt()
        manual=self.observation(r)
        with self.assertRaisesRegex(ValueError,'different receipt'):
            sv._audit_ocr({'schema_version':'vg.screen-ocr-candidate.v1','capture':{}},r,manual)

    def test_capture_refuses_changed_replay_before_receipt(self):
        with self.assertRaisesRegex(ValueError,'changed between'):
            sv.prepare(self.replay,self.img,'final_screen',self.receipt,expected_scope='sha256:'+'0'*64)
        self.assertFalse(self.receipt.exists())

    def test_declared_game_clock_is_not_record_timestamp(self):
        r=sv.prepare(self.replay,self.img,"final_screen",self.receipt,display_time="24:47")
        self.assertEqual(r["declared_display_time"],"24:47")
        self.assertFalse(r["verified_server_tick"])
        self.observation(r)
        with self.assertRaisesRegex(ValueError,"clock differs"):
            sv.compare(self.replay,self.img,self.receipt,self.obs,self.out)
    def test_grid_rejects_wrong_resolution_overlap_and_wrong_side(self):
        grid=dict(schema_version='vg.screen-kda-grid.v1',image_size=[10,10],rows=3,
                  left=dict(first_box=[0,0,4,2],row_step=2),
                  right=dict(first_box=[5,0,10,2],row_step=2))
        self.assertEqual(len(sv._grid_cells(grid,[10,10])['left']),3)
        with self.assertRaisesRegex(ValueError,'image size'):
            sv._grid_cells(grid,[20,10])
        grid['left']['row_step']=1
        with self.assertRaisesRegex(ValueError,'overlapping'):
            sv._grid_cells(grid,[10,10])
        grid['left']['row_step']=2
        grid['left']['first_box']=[5,0,10,2]
        with self.assertRaisesRegex(ValueError,'wrong screen side'):
            sv._grid_cells(grid,[10,10])

    def test_grid_withholds_fragments_and_ambiguous_cells(self):
        import importlib.util
        if importlib.util.find_spec('numpy') is None:
            self.skipTest('optional NumPy not installed')
        grid=dict(schema_version='vg.screen-kda-grid.v1',image_size=[10,10],rows=3,
                  left=dict(first_box=[0,0,4,2],row_step=2),
                  right=dict(first_box=[5,0,10,2],row_step=2))
        class Reader:
            def __init__(self):
                self.values=iter([['1/2/3'],['1/2','3'],['2/3/4','1/2/3'],[],['0/0/0'],['9/8/7']])
            def readtext(self, image, **kw):
                return next(self.values)
        result=sv._grid_ocr(self.img,grid,[10,10],Reader())
        self.assertEqual(result['left'][0]['kills'],1)
        self.assertEqual(result['left'][1]['status'],'withheld')
        self.assertEqual(result['left'][2]['status'],'withheld')
        self.assertEqual(result['right'][0]['status'],'withheld')
        self.assertEqual(result['right'][1]['kills'],0)

    def test_non_png_rejected_and_no_receipt_written(self):
        self.img.write_bytes(b'not a real image')
        with self.assertRaises(OSError):
            self.make_receipt()
        self.assertFalse(self.receipt.exists())

    def test_no_capture_when_foreground_guard_fails(self):
        target = self.root / 'new.png'
        with patch.object(sv.sys, 'platform', 'win32'), patch.object(sv, '_foreground',
                side_effect=RuntimeError('Explicit game PID is not the foreground window')):
            with self.assertRaisesRegex(RuntimeError, 'not the foreground'):
                sv.capture_windows(self.replay, 1234, target, self.receipt, 'final_screen', delay=0)
        self.assertFalse(target.exists())
        self.assertFalse(self.receipt.exists())

    def test_capture_rejects_foreground_switch_without_output(self):
        target = self.root / 'new.png'
        with patch.object(sv.sys, 'platform', 'win32'), patch.object(sv, '_foreground',
                side_effect=[10, 11]), patch('PIL.ImageGrab.grab', return_value=Image.new('RGB',(10,10),'blue')):
            with self.assertRaisesRegex(RuntimeError, 'switched during capture'):
                sv.capture_windows(self.replay, 1234, target, self.receipt, 'final_screen', delay=0)
        self.assertFalse(target.exists())
        self.assertFalse(self.receipt.exists())
