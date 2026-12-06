import unittest

from gamecast.game import SnakeGame
from gamecast.media import HEIGHT, WIDTH
from gamecast.snake_view import snake_rgb


class SnakeManualTests(unittest.TestCase):
    def test_reverse_is_rejected_without_advancing_or_resetting(self):
        game = SnakeGame(1)
        initial = game.body[:]
        self.assertEqual(game.heading, (1, 0))
        self.assertEqual(game.press(-1, 0), "reverse_blocked")
        self.assertEqual(game.restart(), "round_active")
        self.assertEqual(game.body, initial)
        self.assertEqual(game.tick, 0)
        self.assertEqual(game.press(0, -1), "move")
        self.assertEqual(game.heading, (0, -1))
        self.assertEqual(game.press(0, 1), "reverse_blocked")
        self.assertEqual(game.tick, 1)

    def test_wall_ends_and_freezes_round_until_explicit_restart(self):
        game = SnakeGame(1)
        for _ in range(6):
            game.press(0, -1)
        self.assertEqual(game.body[0], (5, 0))
        self.assertEqual(game.press(0, -1), "wall_collision")
        self.assertTrue(game.finished)
        self.assertEqual(game.press(1, 0), "round_over")
        self.assertEqual((game.round, game.tick, game.body[0]), (1, 7, (5, 0)))
        self.assertEqual(game.restart(), "restart")
        self.assertEqual((game.round, game.tick, game.outcome), (2, 8, None))
        self.assertFalse(game.finished)
        self.assertEqual(game.body[0], (5, 6))

    def test_body_collision_is_distinct_and_moving_into_vacating_tail_is_legal(self):
        game = SnakeGame(1)
        game.body = [(2, 2), (1, 2), (1, 1), (2, 1), (3, 1)]
        self.assertEqual(game.press(0, -1), "body_collision")
        self.assertEqual(game.outcome, "body_collision")
        game.restart()
        game.body = [(2, 2), (1, 2), (1, 1), (2, 1)]
        self.assertEqual(game.press(0, -1), "move")
        self.assertEqual(game.body[0], (2, 1))

    def test_render_contains_head_marker_and_terminal_update(self):
        game = SnakeGame(1)
        initial = snake_rgb(game)
        self.assertEqual(len(initial), WIDTH * HEIGHT * 3)
        self.assertIn(bytes((158, 247, 211)), initial)
        for _ in range(6):
            game.press(0, -1)
        before = snake_rgb(game)
        self.assertNotEqual(initial, before)
        game.press(0, -1)
        after = snake_rgb(game)
        self.assertNotEqual(before, after)
        self.assertNotEqual(before[-WIDTH * 3 * 20:], after[-WIDTH * 3 * 20:])
        self.assertEqual(snake_rgb(game), after)
