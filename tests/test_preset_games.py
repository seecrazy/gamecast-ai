import unittest

from gamecast.media import HEIGHT, WIDTH
from gamecast.preset_games import PRESET_GAMES, Orbit, Relay, Switchboard


def key(name):
    return {"type": "key", "key": name, "duration_ms": 100}


def click(x, y, button="left"):
    return {"type": "click", "x": x / (WIDTH - 1), "y": y / (HEIGHT - 1), "button": button}


class PresetGameTests(unittest.TestCase):
    def test_seed_repeats_observation_and_frames_are_rgb24(self):
        for game in PRESET_GAMES.values():
            with self.subTest(game=game.__name__):
                frame = game(5).render()
                self.assertEqual(len(frame), WIDTH * HEIGHT * 3)
                self.assertEqual(frame, game(5).render())
                self.assertEqual(game(5).tick, 0)

    def test_relay_lights_three_beacons_and_starts_next_board(self):
        relay = Relay(1)
        frame = relay.render()
        self.assertIn("edge", relay.apply(key("left")))
        self.assertEqual(relay.render(), frame)
        self.assertIn("beacon lit", relay.apply(key("right")))
        self.assertEqual(relay.position, (1, 1))
        self.assertNotEqual(relay.render(), frame)
        for arrow in ("right", "right", "up", "right", "down", "down"):
            result = relay.apply(key(arrow))
        self.assertIn("next board", result)
        self.assertEqual(relay.score, 3)
        self.assertEqual(relay.position, (0, 1))
        self.assertEqual(len(relay.beacons), 3)

    def test_orbit_uses_mouse_button_and_coordinates(self):
        orbit = Orbit(1)
        target = orbit.target
        self.assertFalse(orbit.keys)
        self.assertTrue(orbit.mouse)
        self.assertIn("missed", orbit.apply(click(0, 0)))
        self.assertIn("missed", orbit.apply(click(*target, button="right")))
        self.assertEqual(orbit.target, target)
        self.assertEqual(orbit.score, 0)
        before_hit = orbit.render()
        self.assertIn("target hit", orbit.apply(click(*target)))
        self.assertEqual(orbit.score, 1)
        self.assertNotEqual(orbit.target, target)
        self.assertNotEqual(orbit.render(), before_hit)

    def test_switchboard_changes_digit_only_after_a_match(self):
        switchboard = Switchboard(1)
        target = switchboard.target
        miss = next(key_name for key_name in switchboard.keys if key_name != target)
        self.assertIn("wrong digit", switchboard.apply(key(miss)))
        self.assertEqual(switchboard.target, target)
        self.assertEqual(switchboard.score, 0)
        self.assertIn("digit matched", switchboard.apply(key(target)))
        self.assertNotEqual(switchboard.target, target)
        self.assertEqual(switchboard.score, 1)
