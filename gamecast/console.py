"""Loopback-only browser control for one game session."""
import json
import os
import platform
import queue
import secrets
import shutil
import threading
from argparse import Namespace
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import live
from .chat import Comment
from .player import VisionPlayer
from .settings import DESKTOP_GOAL, GAMES, GAME_GROUPS, GOALS, PERSONA, SNAKE_INPUTS, model_url, stream_urls


WEB = Path(__file__).with_name("web")
FIELDS = {
    "backend": 16, "model": 256, "model_url": 2048, "api_key": 2048,
    "game": 16, "snake_input": 8, "app": 4096, "window": 256, "goal": 1200, "persona": 1200,
}
FLAGS = ("record", "speak", "reply")
CHAT = ("local", "twitch", "youtube", "bridge")


class Busy(RuntimeError):
    pass


def validated_patch(patch):
    if not isinstance(patch, dict) or set(patch) - (FIELDS.keys() | set(FLAGS) | {"chat", "stream_env"}):
        raise ValueError("配置包含不支持的字段")
    checked = {}
    for key, value in patch.items():
        if key in FIELDS:
            if not isinstance(value, str) or len(value) > FIELDS[key]:
                raise ValueError(f"字段 {key} 无效")
            if any(ord(c) < 32 and c not in "\n\t" or ord(c) == 127 for c in value):
                raise ValueError(f"字段 {key} 含控制字符")
            if key in ("api_key", "model_url", "model") and any(c.isspace() for c in value.strip()):
                raise ValueError(f"字段 {key} 不能含空白")
            if key == "api_key" and not value.isascii():
                raise ValueError("API Key 需要 ASCII 字符")
            value.encode("utf-8")
            checked[key] = value.strip()
        elif key in FLAGS:
            if type(value) is not bool:
                raise ValueError(f"字段 {key} 需要布尔值")
            checked[key] = value
        else:
            if not isinstance(value, list) or len(value) > 8 or any(
                not isinstance(item, str) or not item or len(item) > 96 for item in value
            ):
                raise ValueError(f"字段 {key} 需要字符串列表")
            checked[key] = list(dict.fromkeys(value))
    if checked.get("backend", "ollama") not in ("ollama", "openai"):
        raise ValueError("请选择 Ollama 或 OpenAI-compatible")
    if checked.get("game", "snake") not in (GAMES.keys() | {"desktop"}):
        raise ValueError("请选择可识别的游戏")
    if checked.get("snake_input", "board") not in SNAKE_INPUTS:
        raise ValueError("贪吃蛇观察方式需为 board 或 pixels")
    if set(checked.get("chat", ())) - set(CHAT):
        raise ValueError("弹幕渠道不受支持")
    return checked


class Console:
    def __init__(self, directory=None):
        self.directory = Path(directory or "recordings").resolve()
        self.system = platform.system()
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        initial_url = os.environ.get("GAMECAST_MODEL_URL", "")
        if initial_url:
            try:
                VisionPlayer("ollama", "validation", initial_url)
            except (ValueError, RuntimeError):
                initial_url = ""
        self.config = dict(backend="ollama", model=os.environ.get("GAMECAST_MODEL", ""),
                           model_url=initial_url,
                           api_key="", game="snake", snake_input="board", app="", window="", goal="", persona=PERSONA,
                           record=False, speak=False, chat=["local"], reply=False, stream_env=[])
        self.status = "idle"
        self.active = None
        self.error = None
        self.logs = deque(maxlen=160)
        self.seq = 0
        self.frame_no = 0
        self.preview = None
        self.recording = None
        self.worker = None
        self.pending = None
        self.cancel = None
        self.inbox = None
        self.closed = False

    def _public(self, configuration):
        if configuration is None:
            return None
        public = {key: value for key, value in configuration.items() if key != "api_key"}
        public["has_api_key"] = bool(configuration.get("api_key") or os.environ.get("GAMECAST_MODEL_API_KEY"))
        return public

    def state(self):
        with self.lock:
            return dict(status=self.status, games=GAMES, game_groups=GAME_GROUPS, game_goals=GOALS,
                        config=self._public(self.config), active=self._public(self.active),
                        logs=list(self.logs), frame=self.frame_no if self.preview else 0, platform=self.system,
                        recording=self.recording.name if self.recording else None,
                        pending_switch=self.pending is not None, error=self.error)

    def _log(self, message):
        with self.lock:
            self.seq += 1
            self.logs.append({"seq": self.seq, "text": message[:900]})

    def _frame(self, frame):
        with self.lock:
            if self.status == "starting":
                self.status = "running"
            if frame != self.preview:
                self.preview = frame
                self.frame_no += 1

    def _prepare(self, config):
        app = None
        game = config["game"]
        if game == "desktop":
            required = {"Darwin": ".app", "Windows": ".exe"}.get(self.system)
            if required is None:
                raise ValueError("桌面游戏当前支持 Windows 和 macOS")
            app = Path(config["app"]).expanduser()
            correct_type = app.is_dir() if self.system == "Darwin" else app.is_file()
            if not app.is_absolute() or app.suffix.lower() != required or not correct_type:
                raise ValueError(f"请选择此电脑上现有游戏的绝对 {required} 路径")
        backend = config["backend"]
        url = config["model_url"] or model_url(backend)
        model = config["model"]
        key = config["api_key"] or os.environ.get("GAMECAST_MODEL_API_KEY")
        if not model:
            raise ValueError("请填写支持图像输入的模型名称")
        VisionPlayer(backend, model, url, api_key=key)
        streams = stream_urls(config["stream_env"])
        filename = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(4) + ".mp4"
        return Namespace(
            game=game, snake_input=config["snake_input"], app=app, window=config["window"] or None,
            title=app.stem if app else GAMES[game], goal=config["goal"] or (DESKTOP_GOAL if app else GOALS[game]),
            persona=config["persona"] or PERSONA, backend=backend, model=model, model_url=url, model_key=key,
            record=self.directory / filename if config["record"] else None, speak=config["speak"],
            chat=config["chat"], reply=config["reply"], seed=1, fps=8, ticks=None, model_timeout=90.0,
            action_ttl=20.0, decision_interval=0.25,
        ), streams

    def configure(self, patch):
        with self.lock:
            updated = {**self.config, **validated_patch(patch)}
            if updated["model_url"]:
                VisionPlayer(updated["backend"], updated["model"] or "validation", updated["model_url"])
            self.config = updated

    def start(self, patch, *, switch=False):
        with self.lock:
            if self.closed:
                raise Busy("控制台正在退出")
            if self.worker is not None and not switch:
                raise Busy("已有游戏会话，停止或换游戏后再开始")
            config = {**self.config, **validated_patch(patch)}
            args, streams = self._prepare(config)
            self.config = config
            if self.worker is None:
                self._launch(config, args, streams)
            else:
                self.pending = (config, args, streams)
                self._stop(clear_pending=False)

    def _launch(self, config, args, streams):
        self.status = "starting"
        self.error = self.preview = None
        self.active = config
        self.cancel = threading.Event()
        self.inbox = queue.Queue(maxsize=32)
        self.worker = threading.Thread(target=self._run, args=(args, streams, self.cancel, self.inbox),
                                       name="console-session", daemon=False)
        self.worker.start()

    def _run(self, args, streams, cancel, inbox):
        def redact(message):
            for secret in [args.model_key, *streams]:
                if secret:
                    message = message.replace(secret, "[已隐藏]")
            return message

        failure = None
        try:
            live.run(args, streams, cancel=cancel, on_log=lambda message: self._log(redact(message)),
                     on_frame=self._frame, browser_chat=inbox)
        except (OSError, RuntimeError, ValueError) as exc:
            failure = redact(str(exc)) or "游戏会话异常结束"
        except Exception:
            failure = "游戏会话异常结束"
        with self.lock:
            self.worker = None
            if args.record and failure is None:
                try:
                    if args.record.stat().st_size > 0:
                        self.recording = args.record
                except OSError:
                    pass
            self.error = failure
            self.status = "failed" if failure else ("idle" if cancel.is_set() else "finished")
            self._log(failure or "会话已停止")
            if self.pending and not self.closed:
                request, self.pending = self.pending, None
                self._launch(*request)

    def _stop(self, clear_pending=True):
        if clear_pending:
            self.pending = None
        if self.cancel is not None and self.worker is not None:
            self.status = "stopping"
            self.cancel.set()

    def stop(self):
        with self.lock:
            self._stop()

    def comment(self, patch):
        text = patch.get("text") if isinstance(patch, dict) else None
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            raise ValueError("评论需要 1 至 500 个字符")
        with self.lock:
            if self.status not in ("starting", "running"):
                raise Busy("请先启动一个游戏会话")
            try:
                text = " ".join(text.split())
                self.inbox.put_nowait(Comment("local", "网页观众", text, secrets.token_hex(8)))
            except queue.Full:
                raise Busy("评论队列已满，稍后再试") from None

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()
            worker = self.worker
        if worker:
            worker.join()


class ControlServer(ThreadingHTTPServer):
    def __init__(self, address, controller):
        self.controller = controller
        super().__init__(address, Handler)
        port = self.server_port
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, format, *args):
        # Browser queries and model configuration are never printed to terminal logs.
        pass

    def _send(self, status, kind, length):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()

    def _bytes(self, status, kind, data):
        self._send(status, kind, len(data))
        self.wfile.write(data)

    def _json(self, status, value):
        self._bytes(status, "application/json; charset=utf-8", json.dumps(value, ensure_ascii=False).encode())

    def _trusted(self):
        if self.headers.get("Host", "") not in self.server.hosts:
            self._json(403, {"error": "控制台只接受本机回环地址"})
            return False
        return True

    def do_GET(self):
        if not self._trusted():
            return
        console = self.server.controller
        route = self.path.partition("?")[0]
        if route == "/api/state":
            self._json(200, console.state())
        elif route == "/api/frame":
            with console.lock:
                frame = console.preview
            if frame:
                self._bytes(200, "image/jpeg" if frame.startswith(b"\xff\xd8") else "image/png", frame)
            else:
                self._json(404, {"error": "暂无游戏画面"})
        elif route == "/api/recording":
            with console.lock:
                path = console.recording
            try:
                file = path.open("rb") if path else None
            except OSError:
                file = None
            if file is None:
                self._json(404, {"error": "暂无录像"})
            else:
                with file:
                    self._send(200, "video/mp4", os.fstat(file.fileno()).st_size)
                    shutil.copyfileobj(file, self.wfile)
        elif route in ("/", "/style.css", "/app.js"):
            name, kind = {
                "/": ("index.html", "text/html"),
                "/style.css": ("style.css", "text/css"),
                "/app.js": ("app.js", "text/javascript"),
            }[route]
            data = (WEB / name).read_bytes()
            if route == "/":
                data = data.replace(b"__GAMECAST_TOKEN__", console.token.encode())
            self._bytes(200, kind + "; charset=utf-8", data)
        else:
            self._json(404, {"error": "未找到页面"})

    def _body(self):
        size = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not size.isascii() or not size.isdecimal() or len(size) > 6:
            raise ValueError("请求长度无效")
        if not 0 < int(size) <= 16_384 or self.headers.get_content_type() != "application/json":
            raise ValueError("需要小于 16 KB 的 JSON 数据")
        try:
            return json.loads(self.rfile.read(int(size)).decode("utf-8"))
        except (ValueError, RecursionError):
            raise ValueError("无效的 JSON 数据") from None

    def do_POST(self):
        if not self._trusted():
            return
        console = self.server.controller
        origin = self.headers.get("Origin")
        token = self.headers.get("X-GameCast-Token", "").encode("utf-8")
        if (origin is not None and origin != "http://" + self.headers["Host"]) or not secrets.compare_digest(token, console.token.encode()):
            self._json(403, {"error": "控制台令牌或请求来源无效，请刷新页面"})
            return
        try:
            body = self._body()
            if self.path == "/api/config":
                console.configure(body)
            elif self.path == "/api/start":
                console.start(body)
            elif self.path == "/api/switch":
                console.start(body, switch=True)
            elif self.path == "/api/stop":
                console.stop()
            elif self.path == "/api/comment":
                console.comment(body)
            else:
                self._json(404, {"error": "未找到操作"})
                return
        except Busy as exc:
            self._json(409, {"error": str(exc)})
        except (ValueError, RuntimeError) as exc:
            self._json(400, {"error": str(exc)})
        else:
            self._json(200, {"state": console.state()})


def serve(port):
    console = Console()
    with ControlServer(("127.0.0.1", port), console) as server:
        print(f"GameCast 控制台 http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            console.close()
    return 0
