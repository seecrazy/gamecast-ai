"""Exercise the web console through its public loopback HTTP endpoints."""

from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from gamecast.console import Console, ControlServer
from gamecast.controls import BuiltinGame
from gamecast.desktop_errors import DesktopFocusLost
from tests.test_gamecast import cli
from tests.test_vision import decision, key, model_server, observation, player_pixel


@contextmanager
def control_server():
    with TemporaryDirectory() as directory:
        console = Console(directory)
        with ControlServer(("127.0.0.1", 0), console) as server:
            worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            worker.start()
            try:
                yield Client(server.server_port, console.token)
            finally:
                server.shutdown()
                worker.join()
                console.close()


class Client:
    def __init__(self, port, token):
        self.port = port
        self.token = token
        self.origin = f"http://127.0.0.1:{port}"

    def request(self, method, path, body=None, overrides=None):
        headers = {}
        data = None
        if method == "POST":
            headers.update({"Content-Type": "application/json", "Origin": self.origin,
                            "X-GameCast-Token": self.token})
            data = json.dumps(body).encode()
        headers.update(overrides or {})
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            return response.status, response.getheader("Content-Type"), response.read()
        finally:
            conn.close()

    def get(self, path="/api/state"):
        status, _, response = self.request("GET", path)
        return status, json.loads(response)

    def post(self, action, data=None, **kwargs):
        status, _, response = self.request("POST", f"/api/{action}", data or {}, **kwargs)
        return status, json.loads(response)


class ConsoleTests(unittest.TestCase):
    def wait_for(self, client, predicate):
        deadline = time.monotonic() + 8
        while True:
            status, state = client.get()
            self.assertEqual(status, 200, state)
            if predicate(state):
                return state
            if time.monotonic() >= deadline:
                self.fail(f"控制台没有达到预期状态：{state}")
            time.sleep(0.04)

    def test_web_catalog_matches_the_cli_and_includes_playing_instructions(self):
        listing = cli("list")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        titles = dict(line.split("\t", 1) for line in listing.stdout.splitlines())
        with control_server() as client:
            status, state = client.get()
        self.assertEqual(status, 200, state)
        self.assertEqual(state["games"], titles)
        self.assertEqual(set(state["game_goals"]), set(titles))
        self.assertTrue(all(goal.strip() for goal in state["game_goals"].values()))
        groups = state["game_groups"]
        self.assertTrue(groups)
        self.assertTrue(all(groups.values()))
        self.assertCountEqual([game for group in groups.values() for game in group], titles.keys())

    def test_console_request_boundaries(self):
        with control_server() as client:
            status, state = client.get()
            self.assertEqual(status, 200)
            self.assertEqual(state["status"], "idle")
            self.assertIsNone(state["active"])
            self.assertEqual(client.get("/api/frame")[0], 404)
            self.assertEqual(client.get("/api/recording")[0], 404)
            self.assertEqual(client.post("comment", {"text": "无人对局"})[0], 409)
            for headers in ({"X-GameCast-Token": ""}, {"X-GameCast-Token": "bad-token"},
                            {"Origin": "https://example.invalid"}, {"Host": f"example.invalid:{client.port}"}):
                with self.subTest(headers=headers):
                    result, body = client.post("config", {"model": "should-not-save"}, overrides=headers)
                    self.assertEqual(result, 403, body)
                    self.assertEqual(client.get()[1]["config"], state["config"])
            status, _, _ = client.request("GET", "/api/state", overrides={"Host": f"example.invalid:{client.port}"})
            self.assertEqual(status, 403)
            self.assertEqual(client.post("config", {"record": 1})[0], 400)
            self.assertEqual(client.post("config", {"unsupported": 1})[0], 400)

    def test_web_start_preview_comment_switch_and_stop(self):
        def respond(payload, _):
            context, _ = observation(payload)
            replies = [dict(id=comment["id"], text="收到网页评论") for comment in context["comments"]]
            if context["game"] == "贪吃蛇":
                actions = [key("space" if context["history"] else "up")]
            else:
                actions = [key("right")] if not context["history"] else []
            return 200, decision(actions, "观察中", replies)

        secret = "unit-test-model-key"
        with model_server(respond) as (url, calls), control_server() as client:
            status, changed = client.post("config", {
                "backend": "openai", "model": "browser-test-model", "model_url": url,
                "api_key": secret, "game": "snake",
            })
            self.assertEqual(status, 200, changed)
            self.assertTrue(changed["state"]["config"]["has_api_key"])
            self.assertNotIn("api_key", changed["state"]["config"])
            self.assertNotIn(secret, json.dumps(changed))

            status, started = client.post("start")
            self.assertEqual(status, 200, started)
            self.assertNotIn(secret, json.dumps(started))
            state = self.wait_for(client, lambda item: item["status"] == "running" and item["frame"] >= 2)
            self.assertEqual(state["active"]["game"], "snake")
            self.assertNotIn("api_key", state["active"])
            status, content_type, frame = client.request("GET", f"/api/frame?version={state['frame']}")
            self.assertEqual((status, content_type), (200, "image/png"))
            self.assertGreater(len(frame), 100)

            duplicate, _ = client.post("start")
            self.assertEqual(duplicate, 409)
            refused, _ = client.post("switch", {"game": "maze", "model_url": "http://example.invalid"})
            self.assertEqual(refused, 400)
            self.assertEqual(client.get()[1]["status"], "running")
            self.assertEqual(client.get()[1]["active"]["game"], "snake")
            self.assertEqual(client.get()[1]["config"]["game"], "snake")

            message = "下一步往哪里走？"
            self.assertEqual(client.post("comment", {"text": message})[0], 200)
            state = self.wait_for(client, lambda item: any("收到网页评论" in row["text"] for row in item["logs"]))
            self.assertTrue(any(message in row["text"] and "网页观众" in row["text"] for row in state["logs"]))
            self.assertTrue(any("[回复/local]" in row["text"] and "收到网页评论" in row["text"]
                                for row in state["logs"]))

            status, switched = client.post("switch", {"game": "maze"})
            self.assertEqual(status, 200, switched)
            maze = self.wait_for(client, lambda item: item["status"] == "running" and
                                 item["active"]["game"] == "maze" and item["frame"] >= state["frame"] + 2)
            self.assertEqual(maze["config"]["game"], "maze")
            self.assertNotIn(secret, json.dumps(maze))
            self.assertEqual(client.post("stop")[0], 200)
            stopped = self.wait_for(client, lambda item: item["status"] == "idle")
            self.assertIsNone(stopped["error"])
            self.assertEqual(client.post("comment", {"text": "已结束"})[0], 409)

        self.assertTrue(all(path == "/v1/chat/completions" for path, _ in calls))
        pictures = [observation(payload) for _, payload in calls]
        snake = [(turn, pic) for turn, pic in pictures if turn["game"] == "贪吃蛇"]
        maze = [(turn, pic) for turn, pic in pictures if turn["game"] == "迷宫寻路"]
        self.assertGreaterEqual(len(snake), 2)
        first, second = player_pixel(snake[0][1]), player_pixel(snake[1][1])
        self.assertEqual(first[0], second[0])
        self.assertLess(second[1], first[1])
        self.assertIn(message, [item["text"] for turn, _ in snake for item in turn["comments"]])
        self.assertTrue(maze, "换游戏后视觉模型应该收到迷宫画面")
        self.assertEqual(maze[0][0]["history"], [])

    def test_web_snake_observation_mode_reaches_the_model(self):
        def respond(payload, _):
            return 200, decision([key("right")])

        with model_server(respond) as (url, calls), control_server() as client:
            self.assertEqual(client.get()[1]["config"]["snake_input"], "board")
            self.assertEqual(client.post("config", {"snake_input": "invalid"})[0], 400)
            status, started = client.post("start", {"game": "snake", "snake_input": "pixels",
                                                    "backend": "ollama", "model_url": url, "model": "stub"})
            self.assertEqual(status, 200, started)
            self.wait_for(client, lambda state: state["frame"] >= 2 and bool(calls))
            self.assertEqual(client.get()[1]["active"]["snake_input"], "pixels")
            self.assertTrue(all("observation" not in observation(payload)[0] for _, payload in calls))
            status, switched = client.post("switch", {"snake_input": "board"})
            self.assertEqual(status, 200, switched)
            self.wait_for(client, lambda state: any("observation" in observation(payload)[0]
                                                    for _, payload in calls))
            self.assertEqual(client.get()[1]["active"]["snake_input"], "board")
            self.assertEqual(client.post("stop")[0], 200)

    def test_last_recording_stays_downloadable_after_switch(self):
        recording = b"completed recording fixture"

        def session(args, streams, *, cancel, on_log, on_frame, browser_chat):
            on_frame(b"frame")
            cancel.wait(5)
            if args.record:
                args.record.parent.mkdir(parents=True, exist_ok=True)
                args.record.write_bytes(recording)

        with patch("gamecast.console.live.run", side_effect=session), control_server() as client:
            self.assertEqual(client.post("start", {"model": "stub", "record": True})[0], 200)
            self.wait_for(client, lambda state: state["status"] == "running")
            self.assertEqual(client.post("switch", {"game": "maze", "record": False})[0], 200)
            state = self.wait_for(client, lambda item: item["status"] == "running"
                                  and item["active"]["game"] == "maze")
            self.assertTrue(state["recording"].endswith(".mp4"))
            self.assertEqual(client.request("GET", "/api/recording"), (200, "video/mp4", recording))

    def test_static_console_injects_page_token_and_serves_assets(self):
        with control_server() as client:
            status, content_type, data = client.request("GET", "/")
            self.assertEqual(status, 200)
            self.assertEqual(content_type, "text/html; charset=utf-8")
            self.assertIn(client.token.encode(), data)
            self.assertNotIn(b"__GAMECAST_TOKEN__", data)
            for path, mime in (("/style.css", "text/css"), ("/app.js", "text/javascript")):
                status, content_type, data = client.request("GET", path)
                self.assertEqual((status, content_type), (200, mime + "; charset=utf-8"))
                self.assertGreater(len(data), 100)

    def test_desktop_focus_resume_uses_new_capture_and_drops_old_decision(self):
        focused = threading.Event()
        focused.set()
        restored = threading.Event()
        first_request = threading.Event()
        release_response = threading.Event()
        actions = []
        snake = BuiltinGame("snake", 1)
        before = snake.capture()
        snake.apply(key("right"))
        after = snake.capture()

        class Game:
            def __init__(self, app_path, window_title=None):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def capture(self):
                if not focused.is_set():
                    raise DesktopFocusLost("游戏窗口失去焦点")
                return after if restored.is_set() else before

            def act(self, name, **kwargs):
                if not focused.is_set():
                    raise DesktopFocusLost("游戏窗口失去焦点")
                actions.append(name)

        def respond(payload, turn):
            if turn == 1:
                first_request.set()
                release_response.wait(5)
                return 200, decision([key("up")], commentary="切走之前的决定")
            if turn == 2:
                return 200, decision([key("right")], commentary="回到新画面")
            return 200, decision()

        with TemporaryDirectory() as directory, model_server(respond) as (url, calls), \
                patch("gamecast.console.platform.system", return_value="Darwin"), \
                patch("gamecast.desktop.desktop_target", return_value=(Game, ("up", "right"))), \
                control_server() as client:
            app = Path(directory, "测试游戏.app")
            app.mkdir()
            try:
                status, body = client.post("start", {"game": "desktop", "app": str(app), "backend": "openai",
                                                      "model": "desktop-test", "model_url": url})
                self.assertEqual(status, 200, body)
                self.assertTrue(first_request.wait(5), "模型没有收到失焦前的截图")
                focused.clear()
                paused = self.wait_for(client, lambda state: any("暂停操作" in row["text"] for row in state["logs"]))
                self.assertEqual(paused["status"], "running")
                release_response.set()
                restored.set()
                focused.set()
                resumed = self.wait_for(client, lambda state: any("input sent" in row["text"] for row in state["logs"]))
                self.assertTrue(any("恢复操作" in row["text"] for row in resumed["logs"]))
                self.assertFalse(any("切走之前的决定" in row["text"] for row in resumed["logs"]))
                self.assertEqual(actions, ["right"])
                self.assertEqual(client.post("stop")[0], 200)
                self.wait_for(client, lambda state: state["status"] == "idle")
            finally:
                release_response.set()
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(observation(calls[0][1])[1], before[0])
        self.assertEqual(observation(calls[1][1])[1], after[0])
