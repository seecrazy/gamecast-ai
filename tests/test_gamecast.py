import io
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from gamecast import chat
from gamecast.bridge import _Records, _windows_bridge
from gamecast.game import SnakeGame
from gamecast.maze import Maze
from gamecast.host import LocalHost


ROOT = Path(__file__).resolve().parents[1]
VOICE_PROGRAMS = ("powershell.exe",) if os.name == "nt" else ("say", "espeak-ng", "espeak")
HAS_MEDIA = (shutil.which("ffmpeg") and shutil.which("ffprobe")
             and any(shutil.which(program) for program in VOICE_PROGRAMS))


def cli(*args, stdin="", env=None):
    return subprocess.run([sys.executable, "-m", "gamecast", *args], cwd=ROOT,
                          input=stdin, encoding="utf-8", capture_output=True,
                          timeout=30, env=dict(os.environ if env is None else env,
                                               PYTHONIOENCODING="utf-8"))


class GameTests(unittest.TestCase):
    def test_snake_seeks_food_without_overlapping(self):
        for seed in range(4):
            game = SnakeGame(seed)
            start = tuple(game.body)
            for _ in range(80):
                game.step()
                self.assertEqual(len(set(game.body)), len(game.body))
                self.assertNotIn(game.food, game.body)
                for x, y in game.body:
                    self.assertTrue(0 <= x < game.width and 0 <= y < game.height)
            self.assertNotEqual(tuple(game.body), start)
            self.assertGreater(game.score, 0)

    def test_maze_reaches_exit_then_regenerates(self):
        for seed in range(8):
            game = Maze(seed)
            previous = game.position
            for _ in range(game.width * game.height):
                game.step()
                x, y = game.position
                self.assertNotIn((x, y), game.walls)
                self.assertEqual(abs(x - previous[0]) + abs(y - previous[1]), 1)
                previous = (x, y)
                if game.score:
                    break
            self.assertEqual(game.score, 1)
            self.assertEqual(game.position, game.exit)
            game.step()
            self.assertEqual(game.round, 2)
            self.assertEqual(game.position, (1, 1))


class CliTests(unittest.TestCase):
    def test_catalog(self):
        result = cli("list")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = result.stdout.splitlines()
        self.assertEqual(len(rows), 10)
        self.assertEqual({row.split()[0] for row in rows},
                         {"snake", "maze", "relay", "orbit", "switchboard",
                          "drift", "lander", "circuit", "echo", "garden"})

    def test_new_presets_require_vision_instead_of_legacy_rules(self):
        for game in ("relay", "orbit", "switchboard", "drift", "lander", "circuit", "echo", "garden"):
            with self.subTest(game=game):
                result = cli("play", "--demo-rules", "--game", game, "--ticks", "1")
                self.assertEqual(result.returncode, 2)
                self.assertIn("--demo-rules", result.stderr)
                self.assertNotIn("[操作]", result.stdout)

    def test_both_games_reply_to_local_viewer(self):
        for game in ("snake", "maze"):
            result = cli("play", "--demo-rules", "--game", game, "--ticks", "5", "--fps", "20", stdin="当前多少分？\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("当前多少分", result.stdout)
            self.assertIn("[回复/local]", result.stdout)
            self.assertIn("[解说]", result.stdout)
            self.assertIn("5 步", result.stdout)

    @unittest.skipIf(os.name == "nt", "该 CLI 用例使用 POSIX shebang 脚本")
    def test_bridge_routes_comment_and_reply_through_child_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "room bridge.py")
            reply_file = Path(tmp, "reply.json")
            script.write_text(f"#!{sys.executable}\n"
                "import json, os, sys\n"
                "print(json.dumps(dict(id='m42', author='Alice', text='score?')), flush=True)\n"
                "reply = sys.stdin.readline()\n"
                "with open(os.environ['REPLY_FILE'], 'w') as f: f.write(reply)\n"
                "sys.stdin.read()\n")
            script.chmod(0o700)
            env = dict(os.environ, GAMECAST_CHAT_BRIDGE=str(script), REPLY_FILE=str(reply_file))
            result = cli("play", "--demo-rules", "--game", "maze", "--chat", "bridge", "--reply",
                         "--ticks", "16", "--fps", "10", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("score?", result.stdout)
            reply = json.loads(reply_file.read_text())
            self.assertEqual((reply["author"], reply["id"]), ("Alice", "m42"))
            self.assertIn("得分", reply["text"])

    def test_stream_configuration_redaction(self):
        env = dict(os.environ, GAMECAST_BAD_URL="https://example.invalid/secret-marker")
        result = cli("play", "--demo-rules", "--ticks", "1", "--stream-env", "GAMECAST_BAD_URL", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("secret-marker", result.stdout + result.stderr)

    def test_existing_recording_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "saved.mp4")
            path.write_bytes(b"keep")
            result = cli("play", "--demo-rules", "--record", str(path), "--ticks", "1")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), b"keep")


class HostTests(unittest.TestCase):
    def generate(self, host, fallback):
        host.submit(fallback, question="score?")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            lines = list(host.drain())
            if lines:
                return lines[0].text
            time.sleep(0.01)
        self.fail("主播未返回解说")

    def test_ollama_request_and_generated_commentary(self):
        response = io.BytesIO(b'{"message":{"content":"Well played!"}}')
        with patch("gamecast.host.urllib.request.urlopen", return_value=response) as send:
            host = LocalHost("test-model")
            self.addCleanup(host.close)
            self.assertEqual(self.generate(host, "score 3"), "Well played!")
            request = send.call_args.args[0]
            payload = json.loads(request.data)
            self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
            self.assertEqual(payload["model"], "test-model")
            self.assertIn("score 3", payload["messages"][1]["content"])

    def test_ollama_unavailable_uses_fallback_and_continues(self):
        with patch("gamecast.host.urllib.request.urlopen", side_effect=ConnectionRefusedError) as send:
            host = LocalHost("offline")
            self.addCleanup(host.close)
            self.assertEqual(self.generate(host, "开局"), "开局")
            self.assertTrue(host.error.is_set())
            self.assertEqual(self.generate(host, "得分"), "得分")
            send.assert_called_once()


class ChatTests(unittest.TestCase):
    def test_blocking_pipe_bridge_roundtrip_and_shutdown(self):
        script = """
import json, sys
print(json.dumps(dict(id="m42", author="Alice", text="你好")), flush=True)
reply = json.loads(sys.stdin.buffer.readline())
print(json.dumps(dict(id="m43", author="Bridge", text=reply["text"])), flush=True)
sys.stdin.buffer.read()
"""
        stop = threading.Event()
        incoming, outgoing = queue.Queue(), queue.Queue()
        with subprocess.Popen([sys.executable, "-u", "-c", script],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
            def take():
                try:
                    return outgoing.get_nowait()
                except queue.Empty:
                    return None

            worker = threading.Thread(target=_windows_bridge,
                                      args=(proc, stop, take, _Records(incoming.put)), daemon=True)
            worker.start()
            try:
                comment = incoming.get(timeout=3)
                self.assertEqual(comment, chat.Comment("bridge", "Alice", "你好", "m42"))
                outgoing.put((comment, "马上开播"))
                self.assertEqual(incoming.get(timeout=3),
                                 chat.Comment("bridge", "Bridge", "马上开播", "m43"))
            finally:
                stop.set()
                worker.join(timeout=3)
                if proc.poll() is None:
                    proc.kill()
            self.assertFalse(worker.is_alive())
            self.assertIsNotNone(proc.poll())

    def test_irc_own_messages_and_other_channels_ignored(self):
        line = "@id=m1 :viewer!v@h PRIVMSG #room :hello"
        self.assertEqual(chat.parse_twitch(line, "room", "bot"),
                         chat.Comment("twitch", "viewer", "hello", "m1"))
        self.assertIsNone(chat.parse_twitch(line, "room", "viewer"))
        self.assertIsNone(chat.parse_twitch(line, "other", "bot"))

    def test_youtube_joins_at_live_edge_and_routes_reply(self):
        stop = threading.Event()
        published = []
        replies = []
        pagination = []
        pages = iter([["old"], ["old", "new"], ["sent"]])
        def request(token, params, body=None):
            self.assertEqual(token, "test")
            if body:
                replies.append(body["snippet"])
                return {"id": "sent"}
            pagination.append(params.get("pageToken"))
            ids = next(pages)
            if ids == ["sent"]:
                stop.set()
            return {"items": [{"id": key, "snippet": {"type": "textMessageEvent",
                    "textMessageDetails": {"messageText": key}},
                    "authorDetails": {"displayName": "viewer"}} for key in ids],
                    "nextPageToken": ids[-1], "pollingIntervalMillis": 1000}
        def take():
            if published and not replies:
                return published[-1], "answer"
        with patch.dict(os.environ, YOUTUBE_ACCESS_TOKEN="test", YOUTUBE_LIVE_CHAT_ID="room"), \
             patch.object(chat, "youtube_request", side_effect=request):
            chat.youtube(stop, published.append, take, lambda state: None)
        self.assertEqual([m.id for m in published], ["new"])
        self.assertEqual(pagination, [None, "old", "new"])
        self.assertEqual(replies[0]["liveChatId"], "room")
        self.assertIn("answer", replies[0]["textMessageDetails"]["messageText"])

    def test_replies_require_opt_in_and_are_throttled_per_platform(self):
        for enabled in (False, True):
            ready = threading.Event()
            sent = []

            def adapter(stop, publish, take, status):
                status("ready")
                ready.set()
                while not stop.wait(0.01):
                    reply = take()
                    if reply:
                        sent.append(reply)

            message = chat.Comment("twitch", "alice", "score?", "42")
            hub = chat.ChatHub(["twitch"], auto_reply=enabled)
            with patch.dict(chat.ADAPTERS, twitch=adapter):
                hub.start()
                try:
                    self.assertTrue(ready.wait(2))
                    self.assertEqual(hub.reply(message, "3"), enabled)
                    self.assertFalse(hub.reply(message, "4"))
                    if enabled:
                        deadline = time.monotonic() + 2
                        while not sent and time.monotonic() < deadline:
                            time.sleep(0.01)
                    self.assertEqual(sent, [(message, "3")] if enabled else [])
                finally:
                    hub.close()

    def test_missing_chat_auth_is_reported_in_isolation(self):
        hub = chat.ChatHub(["youtube"])
        with patch.dict(os.environ, {}, clear=True):
            hub.start()
            try:
                deadline = time.monotonic() + 2
                while not hub.statuses()["youtube"].startswith("error") and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertIn("YOUTUBE_ACCESS_TOKEN", hub.statuses()["youtube"])
            finally:
                hub.close()


@unittest.skipUnless(HAS_MEDIA, "需要 FFmpeg、FFprobe 和语音引擎")
class MediaTests(unittest.TestCase):
    def test_failed_stream_leaves_recording_running(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as unavailable:
            unavailable.bind(("127.0.0.1", 0))
            port = unavailable.getsockname()[1]
            env = dict(os.environ, UNAVAILABLE=f"rtmp://127.0.0.1:{port}/live/dummy-key")
            path = Path(tmp, "healthy.mp4")
            result = cli("play", "--demo-rules", "--stream-env", "UNAVAILABLE", "--record", str(path),
                         "--ticks", "20", "--fps", "10", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("20 步", result.stdout)
            self.assertIn("失败", result.stderr)
            self.assertNotIn("dummy-key", result.stderr + result.stdout)
            duration = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                "format=duration", "-of", "csv=p=0", str(path)], text=True)
            self.assertAlmostEqual(float(duration), 2.0, delta=0.35)

    def test_all_streams_unavailable_returns_failure(self):
        with socket.socket() as unavailable:
            unavailable.bind(("127.0.0.1", 0))
            port = unavailable.getsockname()[1]
            env = dict(os.environ, UNAVAILABLE=f"rtmp://127.0.0.1:{port}/live/dummy-key")
            result = cli("play", "--demo-rules", "--stream-env", "UNAVAILABLE", "--ticks", "10", "--fps", "8", env=env)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("失败", result.stderr)
            self.assertNotIn("dummy-key", result.stderr + result.stdout)

    def test_real_mp4_has_moving_video_and_audible_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "live.mp4")
            result = cli("play", "--demo-rules", "--game", "maze", "--record", str(path), "--ticks", "32", "--fps", "8")
            self.assertEqual(result.returncode, 0, result.stderr)
            info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                       "-show_format", "-of", "json", str(path)]))
            self.assertEqual({s["codec_name"] for s in info["streams"]}, {"aac", "h264"})
            self.assertAlmostEqual(float(info["format"]["duration"]), 4.0, delta=0.35)
            pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a",
                                           "-f", "s16le", "-"])
            self.assertGreater(len(set(pcm)), 8)
            checksums = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                    "-map", "0:v", "-f", "framemd5", "-"], text=True)
            frames = {line.split(",")[-1].strip() for line in checksums.splitlines() if not line.startswith("#")}
            self.assertGreater(len(frames), 1)


if __name__ == "__main__":
    unittest.main()
