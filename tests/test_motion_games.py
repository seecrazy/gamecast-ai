import unittest

from gamecast.media import HEIGHT, WIDTH
from gamecast.motion_games import Drift, Lander, MOTION_GAMES


def key(name):
    return {"type": "key", "key": name}


class DriftTests(unittest.TestCase):
    def test_seeded_waves_offer_a_full_route(self):
        for seed in range(24):
            with self.subTest(seed=seed):
                game = Drift(seed)
                routes = {game.lane: ()}
                for wave in game.waves:
                    routes = {
                        lane + offset: route + (name,)
                        for lane, route in routes.items()
                        for name, offset in (("left", -1), ("space", 0), ("right", 1))
                        if 0 <= lane + offset < 4 and lane + offset not in wave
                    }
                self.assertTrue(routes)
                for action in next(iter(routes.values())):
                    result = game.apply(key(action))
                self.assertEqual(game.passed, 8)
                self.assertEqual(result, "corridor cleared; 8/8 waves survived")

    def test_collision_freezes_until_space_restarts(self):
        game = Drift(2)
        before = game.render()
        self.assertIn("collision", game.apply(key("space")))
        crash_frame = game.render()
        self.assertNotEqual(before, crash_frame)
        tick = game.tick
        self.assertIn("flight ended", game.apply(key("left")))
        self.assertEqual(game.tick, tick)
        self.assertEqual(game.render(), crash_frame)
        self.assertEqual(game.apply(key("space")), "new corridor")
        self.assertEqual((game.outcome, game.lane, game.passed), (None, 1, 0))


class LanderTests(unittest.TestCase):
    def test_braking_route_lands_on_last_fuel_unit(self):
        game = Lander(1)
        for action in ("space", "space", "space", "up", "up", "space", "up", "space", "up"):
            result = game.apply(key(action))
        self.assertEqual(result, "landed at speed 1")
        self.assertEqual((game.height, game.fuel), (0, 0))

    def test_coasting_crashes_and_restarts(self):
        game = Lander(1)
        self.assertEqual(game.apply(key("space")), "height 19, speed 3, fuel 4")
        while game.outcome is None:
            result = game.apply(key("space"))
        self.assertIn("crashed at speed", result)
        self.assertEqual(game.apply(key("up")), "descent ended; press space to restart")
        self.assertEqual(game.apply(key("space")), "new descent")
        self.assertEqual((game.outcome, game.velocity, game.fuel), (None, 2, 4))

    def test_frames_are_seeded_and_actions_update_rgb(self):
        for name, game_type in MOTION_GAMES.items():
            with self.subTest(game=name):
                game = game_type(1)
                before = game.render()
                self.assertEqual(len(before), WIDTH * HEIGHT * 3)
                self.assertEqual(before, game_type(1).render())
                game.apply(key("space"))
                self.assertNotEqual(before, game.render())


if __name__ == "__main__":
    unittest.main()
