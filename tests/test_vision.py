"""Exercise the public CLI, HTTP model adapters, and game loop together."""

import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import zlib

from tests.test_gamecast import HAS_MEDIA, cli


PLAYER_COLOR = bytes((158, 247, 211))


def decision(actions=(), commentary="", replies=(), memory=""):
    return dict(actions=list(actions), commentary=commentary, replies=list(replies), memory=memory)


def key(name):
    return dict(type="key", key=name, duration_ms=40)


@contextmanager
def model_server(respond):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, payload))
            status, turn = respond(payload, len(calls))
            if self.path == "/api/chat":
                response = {"message": {"content": json.dumps(turn)}}
            else:
                response = {"choices": [{"message": {"content": json.dumps(turn)}}]}
            body = json.dumps(response).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        worker = threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}", calls
        finally:
            http.shutdown()
            worker.join()


def observation(payload):
    content = payload["messages"][-1]["content"]
    if isinstance(content, str):
        data = payload["messages"][-1]["images"][0]
        return json.loads(content), base64.b64decode(data, validate=True)
    text, image = content
    uri = image["image_url"]["url"]
    prefix, data = uri.split(",", 1)
    if prefix != "data:image/png;base64":
        raise ValueError(f"unexpected image type {prefix}")
    return json.loads(text["text"]), base64.b64decode(data, validate=True)


def player_pixel(image):
    """Locate the light-green player from pixel data in the transmitted PNG."""
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("missing PNG signature")
    width, height = struct.unpack(">II", image[16:24])
    if (width, height) != (640, 360):
        raise ValueError("unexpected frame dimensions")
    compressed = []
    offset = 8
    while offset < len(image):
        length, kind = struct.unpack(">I4s", image[offset:offset + 8])
        if kind == b"IDAT":
            compressed.append(image[offset + 8:offset + 8 + length])
        offset += 12 + length
    pixels = zlib.decompress(b"".join(compressed))
    stride = 1 + 3 * width
    for y in range(height):
        row = pixels[y * stride + 1:(y + 1) * stride]
        for x in range(width):
            if row[3 * x:3 * x + 3] == PLAYER_COLOR:
                return x, y
    raise ValueError("player color absent from transmitted frame")


class VisionTests(unittest.TestCase):
    def play(self, url, *options, backend="openai", **kwargs):
        return cli("play", "--model", "loopback-vision", "--backend", backend,
                   "--model-url", url, "--decision-interval", "0", "--model-timeout", "2",
                   "--fps", "20", *options, **kwargs)

    def test_presets_apply_model_actions_and_see_new_pixels(self):
        cases = (
            ("relay", key("right"), "beacon lit, 2 remaining; total 1", ("up", "down", "left", "right"), False),
            ("orbit", {"type": "click", "button": "left", "x": 320 / 639, "y": 119 / 359},
             "target hit; total 1", (), True),
            ("switchboard", key("2"), "digit matched; total 1", ("1", "2", "3", "4"), False),
        )
        for game, action, result, keys, mouse in cases:
            with self.subTest(game=game):
                self.check_preset(game, action, result, keys, mouse)

    def test_genre_expansion_applies_controls_and_observes_new_pixels(self):
        cases = (
            ("drift", "space", "wave cleared; 1/8", ("left", "right", "space")),
            ("lander", "space", "height 19, speed 3, fuel 4", ("up", "space")),
            ("circuit", "1", "module 1 rotated; 7 rotations left", ("1", "2", "3", "space")),
            ("echo", "space", "sequence hidden; enter digits from left to right", ("1", "2", "3", "4", "space")),
            ("garden", "1", "zone 1 watered; 5 water left", ("1", "2", "3", "space")),
        )
        for game, control, result, keys in cases:
            with self.subTest(game=game):
                self.check_preset(game, key(control), result, keys)

    def check_preset(self, game, action, action_result, keys, mouse=False):
        def respond(payload, turn):
            return 200, decision([action] if turn == 1 else [])

        with model_server(respond) as (url, calls):
            result = self.play(url, "--game", game, "--seed", "1", "--ticks", "2")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([path for path, _ in calls], ["/v1/chat/completions"] * 2)
        first, before = observation(calls[0][1])
        second, after = observation(calls[1][1])
        self.assertEqual(first["history"], [])
        self.assertEqual(set(first["allowed_keys"]), set(keys))
        self.assertEqual(first["mouse"], mouse)
        self.assertEqual(second["history"], [{"action": action, "result": action_result}])
        for image in (before, after):
            self.assertTrue(image.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", image[16:24]), (640, 360))
        self.assertNotEqual(before, after)
        self.assertEqual(result.stdout.count("[操作]"), 1)

    def test_both_protocols_move_game_using_model_action_and_see_new_pixels(self):
        cases = (("snake", "openai", "/v1/chat/completions", "up"),
                 ("maze", "ollama", "/api/chat", "right"))
        for game, backend, endpoint, direction in cases:
            with self.subTest(game=game, backend=backend):
                def respond(payload, turn):
                    if turn == 1:
                        return 200, decision([key(direction)], "试试这个方向。", memory="走了一步")
                    return 200, decision([key(direction)] if game == "snake" else [])

                with model_server(respond) as (url, calls):
                    result = self.play(url, "--game", game, "--seed", "1", "--ticks", "2",
                                       "--persona", "和气的选手", "--goal", "走到出口", backend=backend)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([path for path, _ in calls], [endpoint, endpoint])
                self.assertEqual(calls[0][1]["model"], "loopback-vision")
                first, before = observation(calls[0][1])
                second, after = observation(calls[1][1])
                self.assertEqual(first["persona"], "和气的选手")
                self.assertEqual(first["goal"], "走到出口")
                self.assertEqual(first["history"], [])
                self.assertEqual(second["memory"], "走了一步")
                self.assertEqual(second["history"], [{"action": key(direction), "result": "move"}])
                x1, y1 = player_pixel(before)
                x2, y2 = player_pixel(after)
                if direction == "up":
                    self.assertEqual(x1, x2)
                    self.assertLess(y2, y1)
                else:
                    self.assertEqual(y1, y2)
                    self.assertGreater(x2, x1)
                self.assertIn("[解说] 试试这个方向。", result.stdout)
                self.assertEqual(result.stdout.count("[操作]"), 2 if game == "snake" else 1)
                self.assertIn("2 轮模型决策", result.stdout)

    def test_snake_board_reports_food_eaten_by_the_models_exact_moves(self):
        controls = ("up", "up", "up", "right", "right", "right", "down")

        def respond(payload, turn):
            return 200, decision([key(controls[turn - 1])])

        with model_server(respond) as (url, calls):
            result = self.play(url, "--game", "snake", "--seed", "1", "--ticks", str(len(controls)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), len(controls))
        first, before = observation(calls[0][1])
        last, after = observation(calls[-1][1])
        self.assertEqual(set(first["allowed_keys"]), {"up", "down", "left", "right", "space"})
        self.assertEqual(first["observation"], {
            "width": 20, "height": 14,
            "head": [5, 6], "body": [[4, 6], [3, 6]], "food": [8, 3],
            "round": 1, "score": 0, "round_over": False,
        })
        self.assertEqual(last["observation"]["head"], first["observation"]["food"])
        self.assertEqual(last["observation"]["score"], 1)
        self.assertNotEqual(last["observation"]["food"], first["observation"]["food"])
        self.assertEqual(last["history"], [
            {"action": key(name), "result": "eat" if index == 5 else "move"}
            for index, name in enumerate(controls[:-1])
        ])
        self.assertNotEqual(before, after)

    def test_snake_reverse_is_blocked_and_wall_collision_requires_space(self):
        controls = ["left"] + ["up"] * 8 + ["space", "right"]

        def respond(payload, turn):
            return 200, decision([key(controls[turn - 1])])

        with model_server(respond) as (url, calls):
            result = self.play(url, "--game", "snake", "--seed", "1", "--ticks", str(len(controls)))
        self.assertEqual(result.returncode, 0, result.stderr)
        frames = [observation(payload) for _, payload in calls]
        self.assertEqual(frames[0][1], frames[1][1])
        self.assertEqual(frames[1][0]["history"][-1]["result"], "reverse_blocked")
        self.assertEqual(frames[8][0]["history"][-1]["result"], "wall_collision")
        self.assertTrue(frames[8][0]["observation"]["round_over"])
        self.assertNotEqual(frames[7][1], frames[8][1])
        self.assertEqual(frames[9][0]["history"][-1]["result"], "round_over")
        self.assertEqual(frames[8][1], frames[9][1])
        self.assertEqual(frames[10][0]["history"][-1]["result"], "restart")
        self.assertFalse(frames[10][0]["observation"]["round_over"])
        self.assertEqual(frames[10][0]["observation"]["round"], 2)
        self.assertEqual(frames[10][0]["observation"]["head"], [5, 6])

    def test_snake_pixels_and_other_games_do_not_send_board_fields(self):
        cases = (("snake", ("--snake-input", "pixels")), ("maze", ("--snake-input", "board")))
        for game, options in cases:
            with self.subTest(game=game):
                with model_server(lambda payload, turn: (200, decision([key("right")]))) as (url, calls):
                    result = self.play(url, "--game", game, "--ticks", "2", *options, backend="ollama")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([path for path, _ in calls], ["/api/chat"] * 2)
                frames = [observation(payload) for _, payload in calls]
                self.assertTrue(all("observation" not in context for context, _ in frames))
                self.assertNotEqual(frames[0][1], frames[1][1])

    def test_snake_rejects_wait_and_empty_turns_without_moving(self):
        def respond(payload, turn):
            return 200, decision([{"type": "wait", "duration_ms": 40}] if turn == 1 else [])

        with model_server(respond) as (url, calls):
            result = self.play(url, "--game", "snake", "--ticks", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(calls), 3)
        self.assertNotIn("[操作]", result.stdout)
        frames = [observation(payload) for _, payload in calls]
        self.assertTrue(all(context["history"] == [] for context, _ in frames))
        self.assertEqual(len({frame for _, frame in frames}), 1)

    def test_provider_error_and_invalid_batch_leave_game_untouched(self):
        def respond(payload, turn):
            if turn == 1:
                return 503, decision()
            return 200, decision([key("right"), key("invalid")], commentary="不应执行")

        with model_server(respond) as (url, calls):
            result = self.play(url, "--game", "snake", "--ticks", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(calls), 3)
        self.assertIn("HTTP 503", result.stdout)
        self.assertIn("连续三轮", result.stderr)
        self.assertNotIn("[操作]", result.stdout)
        self.assertNotIn("[解说]", result.stdout)
        observations = [observation(payload) for _, payload in calls]
        self.assertTrue(all(not context["history"] for context, _ in observations))
        self.assertEqual(len({image for _, image in observations}), 1)

    @unittest.skipIf(os.name == "nt", "该 CLI 用例使用 POSIX shebang 脚本")
    def test_match_reply_to_bridge_message_id(self):
        with tempfile.TemporaryDirectory() as directory:
            bridge = Path(directory, "bridge.py")
            received = Path(directory, "received.json")
            bridge.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "for source, name, text in [('m42', 'Alice', 'A'), ('m73', 'Bob', 'B')]:\n"
                "    print(json.dumps(dict(id=source, author=name, text=text)), flush=True)\n"
                "line = sys.stdin.readline()\n"
                "if line:\n"
                "    Path(os.environ['VISION_TEST_REPLY']).write_text(line)\n"
                "    sys.stdin.read()\n",
                encoding="utf-8",
            )
            bridge.chmod(0o700)
            env = dict(os.environ, GAMECAST_CHAT_BRIDGE=str(bridge), VISION_TEST_REPLY=str(received))

            def respond(payload, turn):
                context, _ = observation(payload)
                replies = [{"id": comment["id"], "text": "回给 Bob"}
                           for comment in context["comments"] if comment["text"] == "B"]
                return 200, decision([dict(type="wait", duration_ms=150)], replies=replies)

            with model_server(respond) as (url, calls):
                result = self.play(url, "--game", "maze", "--chat", "bridge", "--reply", "--ticks", "6", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            comments = [comment for _, payload in calls
                        for comment in observation(payload)[0]["comments"]]
            self.assertEqual({comment["author"] for comment in comments}, {"Alice", "Bob"})
            self.assertEqual(len({comment["id"] for comment in comments}), 2)
            self.assertEqual(json.loads(received.read_text(encoding="utf-8")),
                             {"id": "m73", "author": "Bob", "text": "回给 Bob"})


    @unittest.skipUnless(HAS_MEDIA, "需要 FFmpeg、FFprobe 和语音引擎")
    def test_recording_continues_during_inference_and_finishes_final_speech(self):
        def respond(payload, turn):
            time.sleep(0.8)
            return 200, decision([key("up")], "从这里往上走，继续观察前方。")

        with tempfile.TemporaryDirectory() as directory, model_server(respond) as (url, calls):
            path = Path(directory, "vision.mp4")
            result = self.play(url, "--ticks", "1", "--record", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(calls), 1)
            duration = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "csv=p=0", str(path),
            ], text=True)
            self.assertGreater(float(duration), 0.8)
            pcm = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-f", "s16le", "-",
            ])
            self.assertGreater(max(abs(sample) for sample, in struct.iter_unpack("<h", pcm)), 256)
