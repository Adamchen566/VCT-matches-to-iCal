import json
import unittest

import coach_brief as brief


def row(number, winner, side, buy1="full", buy2="full"):
    return {"game_id": "g", "round": str(number), "winner": winner, "winner_side": side, "team1_buy": buy1, "team2_buy": buy2}


class CountingTests(unittest.TestCase):
    def setUp(self):
        self.matches = {"m": {"team1_id": "a", "team2_id": "b", "start_utc": "2026-01-01T00:00:00Z"}}
        self.maps = [{"game_id": "g", "match_id": "m", "map": "Split", "winner": "1", "score1": "13", "score2": "7",
                      "team1_atk": "6", "team1_def": "7", "team2_atk": "5", "team2_def": "2"}]
        self.teams = brief.defaultdict(brief.new_team)

    def signals(self, team):
        return {key: value for key, value in self.teams[team]["signals"].items() if value[1]}

    def test_pistols_are_split_by_side_and_followed_by_the_next_round(self):
        rounds = [row(1, "1", "atk", "pistol", "pistol"), row(2, "2", "def", "full", "eco"), row(13, "2", "atk", "pistol", "pistol")]
        brief.count_rounds(self.teams, self.matches, self.maps, rounds)
        self.assertEqual(self.signals("a"), {"atk_pistol": [1, 1], "def_pistol": [0, 1], "after_win": [0, 1]})
        self.assertEqual(self.signals("b"), {"atk_pistol": [1, 1], "def_pistol": [0, 1], "after_loss": [1, 1]})

    def test_buy_rounds_count_for_both_teams(self):
        brief.count_rounds(self.teams, self.matches, self.maps, [row(5, "1", "atk"), row(6, "2", "def", "full", "half")])
        self.assertEqual(self.signals("a"), {"full_full": [1, 1], "full_half": [0, 1]})
        self.assertEqual(self.signals("b"), {"full_full": [0, 1], "half_full": [1, 1]})

    def test_map_sides_are_measured_against_the_other_side(self):
        brief.count_maps(self.teams, self.matches, self.maps)
        split = self.teams["a"]["maps"]["Split"]
        self.assertEqual((split["maps"], split["rounds"], split["atk"], split["def"]), ([1, 1], [13, 20], [6, 8], [7, 12]))
        self.assertEqual(self.teams["b"]["maps"]["Split"]["atk"], [5, 12])

    def test_vetoes_skip_the_decider(self):
        vetoes = [{"match_id": "m", "team": "1", "action": "ban", "map": "Bind"}, {"match_id": "m", "team": "", "action": "remains", "map": "Split"}]
        brief.count_vetoes(self.teams, self.matches, vetoes)
        self.assertEqual(self.teams["a"]["maps"]["Bind"]["ban"], 1)
        self.assertEqual(self.teams["a"]["vetoes"], 1)
        self.assertNotIn("b", self.teams)


class EvidenceTests(unittest.TestCase):
    def test_interval_matches_known_values(self):
        low, high = brief.interval(13, 48)
        self.assertAlmostEqual(low, 0.166, places=3)
        self.assertAlmostEqual(high, 0.410, places=3)

    def test_small_samples_are_never_called_clear(self):
        self.assertEqual(brief.evidence(0, 29, 0.5), "few")
        self.assertEqual(brief.evidence(13, 48, 0.51), "clear")
        self.assertEqual(brief.evidence(22, 48, 0.49), "open")

    def test_map_strength_is_pulled_to_half(self):
        self.assertEqual(brief.map_strength(0, 0), 0.5)
        self.assertLess(brief.map_strength(13, 13), 0.6)


class CommittedFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(brief.OUTPUT.read_text(encoding="utf-8"))

    def test_file_matches_the_csv_files(self):
        self.assertEqual(brief.OUTPUT.read_text(encoding="utf-8"), brief.render(brief.build()))

    def test_every_pistol_round_has_one_winner(self):
        for year, season in self.data["seasons"].items():
            teams = season["teams"].values()
            attack = [sum(team["signals"]["atk_pistol"]["n"][i] for team in teams) for i in (0, 1)]
            defence = [sum(team["signals"]["def_pistol"]["n"][i] for team in teams) for i in (0, 1)]
            self.assertEqual(attack[1], defence[1], year)
            self.assertEqual(attack[0] + defence[0], attack[1], year)
            self.assertEqual(len(season["pool"]), 7, year)

    def test_the_cloud9_finding_used_in_the_write_up(self):
        signal = self.data["seasons"]["2026"]["teams"]["188"]["signals"]["atk_pistol"]
        self.assertEqual((signal["n"], signal["evidence"], signal["rank"]), ([13, 48], "clear", [1, 48]))


if __name__ == "__main__":
    unittest.main()
