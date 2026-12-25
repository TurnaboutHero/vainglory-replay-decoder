import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
try:
    from PIL import Image
except ImportError:
    Image = None

from tests.test_native_stats import anchor, packet, snapshot
from vg.tools import screen_ingest as si


@unittest.skipIf(Image is None, "optional Pillow not installed")
class IngestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.replay = self.root / "match.0.vgr"
        self.replay.write_bytes(anchor(0,100)+snapshot(0,(2,4,3,17),entity=7)+packet(10,1))
        self.image = self.root / "source.jpeg"
        Image.new("RGB",(20,10),"red").save(self.image)
        self.png = self.root / "normalized.png"
        self.receipt = self.root / "receipt.json"
        self.out = self.root / "out.json"

    def test_jpeg_receipt_preserves_original(self):
        original=si._sha(self.image)
        r=si.ingest(self.replay,self.image,self.png,self.receipt,"final_screen")
        self.assertEqual(r["capture"]["source_sha256"],original)
        self.assertEqual(si._sha(self.image),original)
        self.assertNotEqual(r["screenshot_sha256"],original)
        self.assertEqual(r["screenshot_sha256"],si._sha(self.png))
        self.assertIsNone(r["captured_at_utc"])
        self.assertFalse(r["accepted_for_index"])
        with self.assertRaises(FileExistsError):
            si.ingest(self.replay,self.image,self.png,self.receipt,"final_screen")

    def test_video_frame_sequential_actual_decode(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("optional OpenCV not installed")
        video=self.root/"sample.avi"
        writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*"MJPG"),5,(32,32))
        if not writer.isOpened():
            self.skipTest("local MJPG encoder unavailable")
        for value in (15,100,225):
            writer.write(np.full((32,32,3),value,dtype=np.uint8))
        writer.release()
        r=si.ingest(self.replay,video,self.png,self.receipt,"mid_scoreboard",frame_index=1,display_time="0:05")
        with Image.open(self.png) as img:
            self.assertAlmostEqual(img.getpixel((12,12))[0],100,delta=10)
        frame=r["capture"]["selected_frame"]
        self.assertEqual(frame["decoded_ordinal"],1)
        self.assertFalse(frame["exact_render_frame_verified"])
        self.assertFalse(frame["server_tick_verified"])
        self.assertEqual(r["capture"]["source_sha256"],si._sha(video))

    def test_frozen_comparison_requires_commitment_and_roster(self):
        r=si.ingest(self.replay,self.image,self.png,self.receipt,"final_screen")
        pred=self.root/"pred.json";obs=self.root/"obs.json"
        p=dict(schema="vgr.local-prediction-freeze.v1",scope=r["replay_scope"],decoder_commit="test",
               players=[dict(native_actor_id=7,key="P1",team=None,team_id=1,kills=2,deaths=4,assists=3,cs=17,
                    fields=dict(kda=dict(status="supported"),minion_kills=dict(status="supported")))])
        o=dict(schema_version="vg.final-screen-observation.v1",capture_stage="final_screen",replay_scope=r["replay_scope"],
               screenshot_sha256=r["screenshot_sha256"],provenance=dict(transcription_method="manual_visual"),
               terminal_screen_confirmed=True,terminal_cue="victory_banner",independently_checked_both_rosters=True,screen_side_to_native_team_id=dict(blue=1,orange=2),
               players=[dict(entity_id_be=7,screen_side="blue",kills=2,deaths=4,assists=8,cs=None)])
        for i in range(1,6):
            side = "left" if i < 3 else "right"
            p["players"].append(dict(native_actor_id=7+i,key=f"P{i+1}",team=None,team_id=1 if side=="left" else 2,kills=0,deaths=0,assists=0,cs=0,
                 fields=dict(kda=dict(status="supported"),minion_kills=dict(status="supported"))))
            o["players"].append(dict(entity_id_be=7+i,screen_side="blue" if side=="left" else "orange",
                 kills=0,deaths=0,assists=0,cs=0))
        pred.write_text(json.dumps(p));obs.write_text(json.dumps(o))
        with self.assertRaisesRegex(ValueError,"digest"):
            si.compare_frozen(self.replay,self.png,self.receipt,pred,obs,self.out,prediction_sha256="bad")
        o["terminal_screen_confirmed"]=False;obs.write_text(json.dumps(o))
        with self.assertRaisesRegex(ValueError,"terminal screen"):
            si.compare_frozen(self.replay,self.png,self.receipt,pred,obs,self.out,prediction_sha256=si._sha(pred))
        o["terminal_screen_confirmed"]=True
        o["independently_checked_both_rosters"]=False;obs.write_text(json.dumps(o))
        with self.assertRaisesRegex(ValueError,"roster"):
            si.compare_frozen(self.replay,self.png,self.receipt,pred,obs,self.out,prediction_sha256=si._sha(pred))
        o["independently_checked_both_rosters"]=True;obs.write_text(json.dumps(o))
        result=si.compare_frozen(self.replay,self.png,self.receipt,pred,obs,self.out,prediction_sha256=si._sha(pred))
        self.assertEqual(result["comparison_counts"],dict(equal=22,unequal=1,withheld=1))
        self.assertFalse(result["accepted_for_index"])

    def test_roster_matching_not_kda_matching(self):
        p=[SimpleNamespace(name="alice",team=None,team_id=1,field_status={key:SimpleNamespace(status="supported") for key in ("team_id","kda","minion_kills")},kills=1,deaths=2,assists=3,minion_kills=4),
           SimpleNamespace(name="bob",team=None,team_id=2,field_status={key:SimpleNamespace(status="supported") for key in ("team_id","kda","minion_kills")},kills=8,deaths=9,assists=10,minion_kills=11)]
        for i in range(4):
            p.append(SimpleNamespace(name=f"other{i}",team=None,team_id=1 if i<2 else 2,field_status={key:SimpleNamespace(status="supported") for key in ("team_id","kda","minion_kills")},kills=0,deaths=0,assists=0,minion_kills=0))
        rows={"left":[dict(name="Bob",kills=1,deaths=2,assists=3,minion_kills=4)],
              "right":[dict(name="Alice",kills=8,deaths=9,assists=10,minion_kills=11)]}
        out=si.candidate_alignment(rows,p)
        self.assertFalse(out["complete_ocr_roster_candidate"])
        self.assertTrue(out["mapping_consistent"])
        self.assertEqual(out["comparison_counts"].get("unequal"),8)
        self.assertFalse(out["independent_player_identity_verified"])
        rows["right"][0]["name"]="unmatched"
        out=si.candidate_alignment(rows,p)
        self.assertEqual(out["comparison_counts"],dict(withheld=24))
        self.assertFalse(out["mapping_consistent"])

    def test_clock_candidate_interval_and_reversal(self):
        si.ingest(self.replay,self.image,self.png,self.receipt,"mid_scoreboard",display_time="0:05")
        data={"clock":{"status":"accepted","projection_reversals":0,
                       "ticks":[[0,4.9,4.9],[0,5.1,5.1],[0,5.9,5.9],[0,6.0,6.0]]}}
        with patch("vg.decoder_v2.match_timeline.decode_timeline",return_value=data):
            result=si.select_clock(self.replay,self.png,self.receipt,self.out)
        self.assertEqual([x["local_tick"] for x in result["ticks"]],[1,2])
        self.assertFalse(result["verified_server_tick"])
        data["clock"]["projection_reversals"]=1
        with patch("vg.decoder_v2.match_timeline.decode_timeline",return_value=data):
            result=si.select_clock(self.replay,self.png,self.receipt,self.root/"withheld.json")
        self.assertEqual(result["status"],"withheld")
        self.assertEqual(result["ticks"],[])

    def test_capture_series_stops_when_foreground_changes(self):
        from PIL import ImageGrab
        with patch.object(si.sys,"platform","win32"), patch.object(si.time,"sleep"), patch.object(si.sv,"_foreground",side_effect=[12,12,13]), patch.object(ImageGrab,"grab",return_value=Image.new("RGB",(10,10),"red")) as grab:
            result=si.capture_series(self.replay,42,self.root/"series",count=3,interval=1)
        self.assertEqual(grab.call_count,1)
        self.assertEqual(result["status"],"stopped_capture_guard")
        self.assertEqual(len(result["samples"]),1)
        self.assertFalse(result["continuous_video_verified"])
        self.assertFalse(result["accepted_for_index"])

    def test_raw_row_name_geometry_is_independent_of_scores(self):
        from vg.ocr.tournament_ocr import Token
        players=[]
        tokens=[]
        for i in range(6):
            left=i<3
            player=SimpleNamespace(name=f"player{i}",team=None,team_id=1 if left else 2,
                 field_status={k:SimpleNamespace(status="supported") for k in ("team_id","kda","minion_kills")},
                 kills=i,deaths=1,assists=2,minion_kills=99)
            players.append(player)
            x=100 if left else 600
            y=100+60*(i%3)
            tokens.extend([Token(player.name,x,y,40,12,1),Token(f"{i}/1/2",x+100,y,30,12,1)])
        r=si.raw_row_alignment(tokens,1000,1000,players)
        self.assertTrue(r["complete_ocr_roster_candidate"])
        self.assertEqual(r["comparison_counts"],dict(withheld=6,equal=18))
        self.assertFalse(r["accepted_for_index"])

    def test_stage_guard_requires_positive_terminal_cue(self):
        from vg.ocr.tournament_ocr import Token
        tokens=[Token("1/2/3",100,200,50,15,1),Token("3/2/1",800,200,50,15,1)]
        parsed={"match_info":{"result_display":None,"duration_seconds":None}}
        stage=si.classify_scoreboard_stage(tokens,parsed,1000,600)
        self.assertEqual(stage["status"],"unclassified")
        self.assertFalse(stage["terminal_eof_permitted"])
        parsed={"match_info":{"result_display":"VICTORY","duration_seconds":123}}
        self.assertTrue(si.classify_scoreboard_stage(tokens,parsed,1000,600)["terminal_eof_permitted"])
        tokens.extend([Token("投降",100,550,40,20,1),Token("关闭",850,550,40,20,1)])
        self.assertFalse(si.classify_scoreboard_stage(tokens,parsed,1000,600)["terminal_eof_permitted"])
        self.assertEqual(si.classify_scoreboard_stage(tokens,parsed,1000,600)["status"],"in_play_candidate")

    def test_ocr_align_withholds_unknown_terminal_stage_even_if_declared_final(self):
        r=si.ingest(self.replay,self.image,self.png,self.receipt,"final_screen")
        reader=SimpleNamespace(readtext=lambda path: [])
        with patch("vg.decoder_v2.player_state.decode_player_state",return_value=SimpleNamespace(players=[object()]*6,support_status="supported")), patch.object(si,"candidate_alignment") as compare:
            result=si.ocr_align(self.replay,self.png,self.receipt,self.out,reader=reader)
        compare.assert_not_called()
        self.assertEqual(result["comparison_status"],"withheld_stage")
        self.assertEqual(result["withheld_fields"],24)
        self.assertIsNone(result["parsed_name_candidate"])
