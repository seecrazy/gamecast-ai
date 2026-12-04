import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from gamecast import chat
from gamecast.game import SnakeGame
from gamecast.maze import Maze


ROOT = Path(__file__).resolve().parents[1]


def cli(*args, stdin="", env=None):
    return subprocess.run([sys.executable, "-m", "gamecast", *args], cwd=ROOT,
                          input=stdin, text=True, capture_output=True,
                          timeout=30, env=env)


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
        self.assertEqual({s.split()[0] for s in result.stdout.splitlines()}, {"snake", "maze"})

    def test_both_games_reply_to_local_viewer(self):
        for game in ("snake", "maze"):
            result = cli("play", "--game", game, "--ticks", "5", "--fps", "20", stdin="当前多少分？\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("当前多少分", result.stdout)
            self.assertIn("[回复/local]", result.stdout)
            self.assertIn("[解说]", result.stdout)
            self.assertIn("5 步", result.stdout)

    def test_stream_configuration_redaction(self):
        env = dict(os.environ, GAMECAST_BAD_URL="https://example.invalid/secret-marker")
        result = cli("play", "--ticks", "1", "--stream-env", "GAMECAST_BAD_URL", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("secret-marker", result.stdout + result.stderr)

    def test_existing_recording_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "saved.mp4")
            path.write_bytes(b"keep")
            result = cli("play", "--record", str(path), "--ticks", "1")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), b"keep")


class ChatTests(unittest.TestCase):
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


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe") and
                     any(shutil.which(p) for p in ("say", "espeak-ng", "espeak")), "需要 FFmpeg、FFprobe 和语音引擎")
class MediaTests(unittest.TestCase):
    def test_real_mp4_has_moving_video_and_audible_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "live.mp4")
            result = cli("play", "--game", "maze", "--record", str(path), "--ticks", "16", "--fps", "8")
            self.assertEqual(result.returncode, 0, result.stderr)
            info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                       "-show_format", "-of", "json", str(path)]))
            self.assertEqual({s["codec_name"] for s in info["streams"]}, {"aac", "h264"})
            self.assertAlmostEqual(float(info["format"]["duration"]), 2.0, delta=0.35)
            pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a",
                                           "-f", "s16le", "-"])
            self.assertGreater(len(set(pcm)), 8)
            checksums = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                    "-map", "0:v", "-f", "framemd5", "-"], text=True)
            frames = {line.split(",")[-1].strip() for line in checksums.splitlines() if not line.startswith("#")}
            self.assertGreater(len(frames), 1)


if __name__ == "__main__":
    unittest.main()
