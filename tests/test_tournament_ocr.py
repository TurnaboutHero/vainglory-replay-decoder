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

    def padded_scoreboard(self, result):
        tokens = [self.token(text, x, 210) for text, x in (
            ('8', 170), ('32.5k', 296), ('10', 405), (result, 500),
            ('6', 590), ('27.0k', 700), ('3', 835))]
        tokens.extend([self.token('12:08', 500, 240),
                       self.token('2/1/0', 240, 290), self.token('1/0/3', 775, 290),
                       self.token('평가', 150, 512), self.token('닫기', 870, 512)])
        return tokens

    def test_padded_header_tracks_the_two_player_columns(self):
        for text in ('승리', '패배', 'Victory', '항복'):
            with self.subTest(text=text):
                tokens = self.padded_scoreboard(text)
                info = tournament_ocr._parse_match_info(tokens, 1000, 600)
                self.assertEqual(info['result_display'], text)
                self.assertIsNone(info['winner'])
                self.assertEqual(info['duration_seconds'], 728)
                self.assertEqual((info['score_left'], info['score_right']), (10, 6))
                self.assertEqual((info['gold_display_left'], info['gold_display_right']),
                                 ('32.5k', '27.0k'))

    def test_surrender_prompt_never_identifies_a_final_result_on_its_own(self):
        tokens = self.padded_scoreboard('항복')
        for missing in ('평가', '닫기', '12:08', '1/0/3', '2/1/0'):
            with self.subTest(missing=missing):
                partial = [t for t in tokens if t.text != missing]
                info = tournament_ocr._parse_match_info(partial, 1000, 600)
                self.assertIsNone(info['result_display'])
                self.assertIsNone(info['duration_seconds'])
                self.assertIsNone(info['winner'])
        for extra in (self.token('패배', 500, 180), self.token('1:21', 500, 245),
                      self.token('닫기', 805, 510)):
            info = tournament_ocr._parse_match_info(tokens + [extra], 1000, 600)
            self.assertIsNone(info['result_display'])
        for pos in ((801, 190), (801, 377), (305, 512)):
            misplaced = tokens[:-1] + [self.token('닫기', *pos)]
            self.assertIsNone(tournament_ocr._parse_match_info(misplaced, 1000, 600)['result_display'])

    def test_one_column_or_text_below_the_first_row_cannot_extend_a_header(self):
        tokens = self.padded_scoreboard('Victory')
        for invalid in ([t for t in tokens if t.text != '2/1/0'],
                        tokens + [self.token('1/0/1', 251, 168)],
                        [t for t in tokens if t.text != '32.5k']):
            info = tournament_ocr._parse_match_info(invalid, 1000, 600)
            self.assertIsNone(info['result_display'])
            self.assertIsNone(info['duration_seconds'])

    def test_team_labels_require_unique_same_row_tokens_on_each_side(self):
        tokens = [self.token('Victory', 500), self.token('5', 391), self.token('4', 618),
                  self.token('11.7k', 255), self.token('10.9k', 731), self.token('2.4k', 739, 84)]
        ambiguous = tournament_ocr._parse_match_info(tokens + [self.token('1.1k', 123)], 1000, 600)
        self.assertIsNone(ambiguous['gold_display_left'])
        self.assertIsNone(ambiguous['score_left'])
        self.assertEqual(ambiguous['gold_display_right'], '10.9k')
        self.assertEqual(ambiguous['score_right'], 4)

    def test_korean_mode_uses_only_local_models(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(tournament_ocr, 'easyocr') as engine, \
                patch.object(tournament_ocr, '_read_image_size', return_value=(1000, 600)), \
                patch('sys.stdout'):
            root = Path(tmp)
            (root / 'sample.0.vgr').touch()
            (root / 'result.png').touch()
            engine.Reader.return_value.readtext.return_value = [
                ([(t.x - 40, t.y - 10), (t.x + 40, t.y + 10)], t.text, t.conf)
                for t in self.padded_scoreboard('항복')]
            output, raw = root / 'output.json', root / 'raw.json'
            self.assertEqual(tournament_ocr.main([tmp, '--language', 'ko',
                                                   '--output', str(output), '--raw-output', str(raw)]), 0)
            engine.Reader.assert_called_once_with(['ko', 'en'], gpu=False, verbose=False,
                                                  download_enabled=False)
            info = json.loads(output.read_text(encoding='utf-8'))['matches'][0]['match_info']
            self.assertEqual(info['result_display'], '항복')
            self.assertIsNone(info['winner'])

    def test_unconfirmed_scoreboard_stays_in_raw_review_only(self):
        def box(x, y):
            return [(x - 30, y - 8), (x + 30, y - 8), (x + 30, y + 8), (x - 30, y + 8)]

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(tournament_ocr, 'easyocr') as engine, \
                patch.object(tournament_ocr, '_read_image_size', return_value=(1000, 600)), \
                patch('sys.stdout'):
            root = Path(tmp)
            output, raw = root / 'out.json', root / 'tokens.json'
            for folder in ('confirmed', 'unconfirmed', 'conflicting'):
                game = root / folder
                game.mkdir()
                (game / 'result.jpg').touch()
                (game / 'sample.0.vgr').touch()

            def read(filename):
                tokens = [(box(500, 50), '2:01', 1.0),
                          (box(66, 140), 'Sample', 1.0), (box(166, 140), '2/3/1', 1.0),
                          (box(250, 140), '5.3k', 1.0), (box(354, 140), '420', 1.0)]
                if Path(filename).parent.name != 'unconfirmed':
                    tokens.append((box(500, 25), 'Victory', 1.0))
                if Path(filename).parent.name == 'conflicting':
                    tokens.extend([(box(660, 140), 'Sample', 1.0), (box(750, 140), '3/2/0', 1.0)])
                return tokens

            engine.Reader.return_value.readtext.side_effect = read
            code = tournament_ocr.main([tmp, '--output', str(output), '--raw-output', str(raw)])
            self.assertEqual(code, 0)
            matches = json.loads(output.read_text(encoding='utf-8'))['matches']
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]['match_info']['duration_seconds'], 121)
            self.assertIsNone(matches[0]['match_info']['winner'])
            player = matches[0]['players']['Sample']
            self.assertIsNone(player['minion_kills'])
            self.assertIsNone(player['gold'])
            self.assertEqual(player['gold_display'], '5.3k')
            images = json.loads(raw.read_text(encoding='utf-8'))['images']
            self.assertEqual(len(images), 3)
            self.assertEqual(sum(image.get('review_reason') == 'duplicate_player_name'
                                 for image in images), 1)
            self.assertEqual(sum(image['match_info']['duration_seconds'] is None for image in images), 1)

    def test_trailing_numbers_are_not_self_identifying_cs(self):
        for value in ('0', '123', '450', '1250', 'Bounty 345', 'CS -5'):
            with self.subTest(value=value):
                tokens = [self.token('Sample', 30), self.token('3/1/2', 90),
                          self.token('3.7k', 150), self.token(value, 210)]
                row = tournament_ocr._extract_player_from_row(tokens)
                self.assertIsNone(row['minion_kills'])
                self.assertEqual((row['kills'], row['deaths'], row['assists']), (3, 1, 2))

    def test_explicit_cs_is_never_truncated_or_selected_from_conflicts(self):
        tokens = [self.token('Sample', 30), self.token('3/1/2', 90)]
        for value, expected in [('CS 0', 0), ('CS: 415', 415), ('1005 CS', 1005)]:
            with self.subTest(value=value):
                row = tournament_ocr._extract_player_from_row(
                    tokens + [self.token(value, 150), self.token('29', 210)])
                self.assertEqual(row['minion_kills'], expected)
        row = tournament_ocr._extract_player_from_row(
            tokens + [self.token('CS 15', 150), self.token('CS 12', 205)])
        self.assertIsNone(row['minion_kills'])

    def test_abbreviated_gold_stays_a_label(self):
        tokens = [self.token('Rookie', 30), self.token('0/1/0', 90), self.token('4.0k', 150)]
        row = tournament_ocr._extract_player_from_row(tokens)
        self.assertIsNone(row['gold'])
        self.assertEqual(row['gold_display'], '4.0k')
        self.assertEqual(row['name'], 'Rookie')
        for other in ('4.2k', '5k'):
            duplicate = tournament_ocr._extract_player_from_row(tokens + [self.token(other, 170)])
            self.assertIsNone(duplicate['gold_display'])

    def test_unicode_letters_and_prefixes_survive_ocr_row_extraction(self):
        for alias in ('예시', '100_가나다', '995_Test中', '901_Café', 'Sky_Alpha_Beta'):
            for tokens in ([self.token(alias, 50), self.token('1/0/2', 135)],
                           [self.token(alias + ' 1 / 0 / 2', 90)]):
                with self.subTest(alias=alias):
                    player = tournament_ocr._extract_player_from_row(tokens)
                    self.assertEqual(player['name'], alias)
                    self.assertEqual(player['assists'], 2)

    def test_multiple_replay_roots_cannot_be_resolved_by_sort_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('result.jpg', 'alpha.0.vgr', 'beta.0.vgr'):
                (root / name).touch()
            self.assertEqual(tournament_ocr.build_mapping(root), [])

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
