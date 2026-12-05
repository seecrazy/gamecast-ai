import unittest

from gamecast.media import HEIGHT, WIDTH
from gamecast.puzzle_games import PUZZLE_GAMES, Circuit, Echo, Garden


def press(game, key):
    return game.apply({"type": "key", "key": key, "duration_ms": 50})


class PuzzleGameTests(unittest.TestCase):
    def test_seeded_frames_are_reproducible_rgb24(self):
        for factory in PUZZLE_GAMES.values():
            with self.subTest(game=factory.__name__):
                game = factory(3)
                frame = game.render()
                self.assertEqual(len(frame), WIDTH * HEIGHT * 3)
                self.assertEqual(frame, factory(3).render())
                self.assertEqual(game.tick, 0)

    def test_circuit_can_be_connected_within_rotation_budget(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                game = Circuit(seed)
                initial_frame = game.render()
                first, middle, last = game.rotations
                solution = "1" * (-first % 4) + "2" * (middle % 2) + "3" * (-last % 4)
                self.assertTrue(solution)
                for key in solution:
                    result = press(game, key)
                self.assertIn("circuit connected", result)
                self.assertNotEqual(initial_frame, game.render())
                self.assertEqual(game.tick, len(solution))
                self.assertIn("new circuit", press(game, "space"))
                self.assertEqual(game.left, 8)

    def test_circuit_expires_if_the_route_is_not_completed(self):
        game = Circuit(1)
        for _ in range(8):
            result = press(game, "1")
        self.assertIn("out of rotations", result)
        self.assertEqual(game.phase, "lost")
        self.assertEqual(game.left, 0)
        self.assertIn("press space", press(game, "2"))
        self.assertEqual(game.tick, 8)

    def test_echo_hides_sequence_and_scores_correct_recall(self):
        game, other = Echo(1), Echo(3)
        self.assertNotEqual(game.sequence, other.sequence)
        self.assertNotEqual(game.render(), other.render())
        self.assertIn("sequence hidden", press(game, "space"))
        press(other, "space")
        self.assertEqual(game.render(), other.render())
        for digit in game.sequence:
            result = press(game, digit)
        self.assertIn("sequence recalled", result)
        self.assertEqual(game.progress, 3)
        self.assertEqual(game.phase, "won")
        self.assertIn("new echo sequence", press(game, "space"))

    def test_echo_wrong_digit_ends_round(self):
        game = Echo(1)
        wrong = next(digit for digit in game.digits if digit != game.sequence[0])
        press(game, "space")
        self.assertIn("digit mismatch", press(game, wrong))
        self.assertEqual(game.phase, "lost")
        self.assertEqual(game.progress, 0)

    def test_garden_budget_is_enough_for_each_generated_board(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                game = Garden(seed)
                initial_frame = game.render()
                for index, (watered, target) in enumerate(zip(game.watered, game.targets), 1):
                    for _ in range(target - watered):
                        result = press(game, str(index))
                self.assertIn("all zones watered", result)
                self.assertEqual(game.watered, game.targets)
                self.assertNotEqual(initial_frame, game.render())
                self.assertIn("new garden", press(game, "space"))
                self.assertEqual(game.left, 6)

    def test_garden_excess_watering_spends_water_without_progress(self):
        game = Garden(1)
        for _ in range(game.targets[0] - game.watered[0]):
            press(game, "1")
        filled = game.watered[:]
        left = game.left
        self.assertIn("water wasted", press(game, "1"))
        self.assertEqual(game.watered, filled)
        self.assertEqual(game.left, left - 1)
        while game.left:
            result = press(game, "1")
        self.assertIn("water budget exhausted", result)
        self.assertEqual(game.phase, "lost")


if __name__ == "__main__":
    unittest.main()
