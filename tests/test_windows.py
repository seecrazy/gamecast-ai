"""Exercise Windows control invariants without taking over the test desktop."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from gamecast.desktop_errors import DesktopFocusLost
from gamecast.windows import WM_KEYDOWN, WM_KEYUP, WINDOWS_KEYS, WindowsGame


class WindowsGameTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        exe = Path(directory.name) / "Game.exe"
        exe.touch()
        self.game = WindowsGame(exe)
        self.game.process = Mock(pid=431)
        self.game.process.poll.return_value = None
        self.game.hwnd = 127
        self.game.initial_geometry = (20, 50, 800, 600, 144)
        self.game.api = Mock()
        self.api = self.game.api
        self.api.owner.return_value = (431, 10)
        self.api.GetForegroundWindow.return_value = 127
        self.api.IsIconic.return_value = False
        self.api.geometry.return_value = self.game.initial_geometry

    def test_key_goes_only_to_focused_game_child_and_is_released(self):
        self.assertIn("up", WINDOWS_KEYS)
        self.api.focused.return_value = 128
        self.api.MapVirtualKeyW.return_value = 0xE048
        self.assertTrue(self.game.act("up", duration_ms=0))
        presses = [entry.args for entry in self.api.post.call_args_list]
        self.assertEqual(presses, [(128, WM_KEYDOWN, 0x26, 0x1480001),
                                   (128, WM_KEYUP, 0x26, 0xC1480001)])

    def test_click_uses_latest_client_bounds_and_upper_endpoint(self):
        self.api.pointer_target.return_value = (128, 30, 22)
        self.game.act("click", x=1, y=1, button="right", duration_ms=0)
        self.api.pointer_target.assert_called_once_with(127, 431, 799, 599)
        self.assertEqual(self.api.post.call_args_list[0].args, (128, 0x0204, 2, 22 << 16 | 30))
        self.assertEqual(self.api.post.call_args_list[1].args, (128, 0x0205, 0, 22 << 16 | 30))

    def test_focus_and_geometry_changes_block_new_inputs(self):
        self.api.GetForegroundWindow.return_value = 999
        with self.assertRaisesRegex(DesktopFocusLost, "焦点"):
            self.game.act("left")
        self.api.GetForegroundWindow.return_value = 127
        self.api.geometry.return_value = (20, 50, 1024, 768, 144)
        with self.assertRaisesRegex(RuntimeError, "尺寸"):
            self.game.act("left")
        self.api.post.assert_not_called()

    def test_replacement_process_is_rejected(self):
        self.api.owner.return_value = (700, 10)
        with self.assertRaisesRegex(RuntimeError, "进程"):
            self.game.capture()

    def test_key_is_released_if_sleep_is_interrupted(self):
        self.api.focused.return_value = 128
        self.api.MapVirtualKeyW.return_value = 0x1E
        with patch("gamecast.windows.time.sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.game.act("a")
        self.assertEqual(self.api.post.call_args.args[1], WM_KEYUP)

    def test_invalid_coordinates_do_not_touch_window(self):
        for x in (-1, 1.1, float("nan"), True):
            with self.subTest(x=x), self.assertRaises(ValueError):
                self.game.act("click", x=x, y=.5)
        self.api.GetForegroundWindow.assert_not_called()

    def test_capture_returns_window_image_and_letterboxed_rgb(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed on this test host")
        from io import BytesIO
        self.game.image = Image
        self.game.grabber = Mock()
        self.game.grabber.grab.return_value = Image.new("RGB", (800, 600), (100, 20, 10))
        image, raw = self.game.capture()
        self.game.grabber.grab.assert_called_once_with(window=127)
        with Image.open(BytesIO(image)) as encoded:
            self.assertEqual(encoded.size, (800, 600))
        self.assertEqual(len(raw), 640 * 360 * 3)
        self.assertEqual(raw[:3], bytes(3))
        middle = (640 * 180 + 320) * 3
        self.assertEqual(raw[middle:middle + 3], bytes((100, 20, 10)))
