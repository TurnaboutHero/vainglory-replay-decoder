import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vg.ocr import tournament_ocr


class TestTournamentOCR(unittest.TestCase):
    @staticmethod
    def token(text, x, y=25):
        return tournament_ocr.Token(text, x, y, 80, 20, 1.0)

    def test_result_text_does_not_identify_a_winning_side(self):
        for x in (491, 500, 509):
            for word in ('Victory', 'DEFEAT', '勝利'):
                with self.subTest(x=x, word=word):
                    tokens = [self.token(word, x), self.token('7:04', 500, 53)]
                    info = tournament_ocr._parse_match_info(tokens, 1000, 600)
                    self.assertIsNone(info['winner'])
                    self.assertEqual(info['result_display'], word)
                    self.assertEqual(info['duration_display'], '7:04')
                    self.assertEqual(info['duration_seconds'], 424)

    def test_open_scoreboard_clock_cannot_become_a_final_duration(self):
        tokens = [self.token('4', 421), self.token('7', 583), self.token('8:32', 500, 52)]
        info = tournament_ocr._parse_match_info(tokens, 1000, 600)
        self.assertIsNone(info['duration_seconds'])
        self.assertEqual(info['duration_display'], '8:32')
        self.assertIsNone(info['result_display'])
        self.assertIsNone(info['winner'])

    def test_only_one_valid_clock_below_the_result_can_supply_duration(self):
        for clocks in (['3:65'], ['25.15k'], ['3:22', '4:03'], ['id12:01'], []):
            tokens = [self.token('Victory', 500)] + [self.token(t, 500, 50) for t in clocks]
            with self.subTest(clocks=clocks):
                info = tournament_ocr._parse_match_info(tokens, 1000, 600)
                self.assertIsNone(info['duration_seconds'])
                self.assertIsNone(info['duration_display'])
        for marker in (self.token('Victory', 100), self.token('Victory', 500, 90)):
            tokens = [marker, self.token('8:32', 500, 52)]
            self.assertIsNone(tournament_ocr._parse_match_info(tokens, 1000, 600)['duration_seconds'])

    def test_scores_exclude_objective_totals_and_player_rows(self):
        tokens = [self.token(x, pos) for x, pos in (
            ('6', 180), ('23.5k', 307), ('0', 408), ('Victory', 500),
            ('4', 590), ('29.0k', 710), ('9', 818))]
        tokens.extend([self.token('8:27', 500, 54), self.token('0/3/1', 170, 80),
                       self.token('19', 927, 80)])
        info = tournament_ocr._parse_match_info(tokens, 1000, 600)
        self.assertEqual((info['score_left'], info['score_right']), (0, 4))
        tokens.append(self.token('3', 419))
        ambiguous = tournament_ocr._parse_match_info(tokens, 1000, 600)
        self.assertIsNone(ambiguous['score_left'])
        self.assertEqual(ambiguous['score_right'], 4)

    def test_unconfirmed_scoreboard_stays_in_raw_review_only(self):
        def box(x, y):
            return [(x - 30, y - 8), (x + 30, y - 8), (x + 30, y + 8), (x - 30, y + 8)]

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(tournament_ocr, 'easyocr') as engine, \
                patch.object(tournament_ocr, '_read_image_size', return_value=(1000, 600)), \
                patch('sys.stdout'):
            root = Path(tmp)
            output, raw = root / 'out.json', root / 'tokens.json'
            for folder in ('confirmed', 'unconfirmed'):
                game = root / folder
                game.mkdir()
                (game / 'result.jpg').touch()
                (game / 'sample.0.vgr').touch()

            def read(filename):
                tokens = [(box(500, 50), '2:01', 1.0)]
                if Path(filename).parent.name == 'confirmed':
                    tokens.append((box(500, 25), 'Victory', 1.0))
                return tokens

            engine.Reader.return_value.readtext.side_effect = read
            code = tournament_ocr.main([tmp, '--output', str(output), '--raw-output', str(raw)])
            self.assertEqual(code, 0)
            matches = json.loads(output.read_text(encoding='utf-8'))['matches']
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]['match_info']['duration_seconds'], 121)
            self.assertIsNone(matches[0]['match_info']['winner'])
            images = json.loads(raw.read_text(encoding='utf-8'))['images']
            self.assertEqual(len(images), 2)
            self.assertEqual(sum(image['match_info']['duration_seconds'] is None for image in images), 1)

    def test_build_mapping_includes_png_pairs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            match_dir = Path(temp_dir) / "match1"
            match_dir.mkdir()
            (match_dir / "result.png").touch()
            replay = match_dir / "sample.0.vgr"
            replay.touch()

            pairs = tournament_ocr.build_mapping(Path(temp_dir))

        self.assertEqual(pairs, [(match_dir / "result.png", replay)])

    def test_main_returns_error_when_no_pairs_found(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            result = tournament_ocr.main([temp_dir])

        self.assertEqual(result, 1)


if __name__ == "__main__":
    unittest.main()
