"""Bounded, nonblocking chat facade. Each remote transport owns its network I/O."""
import json
import os
import queue
import re
import select
import socket
import ssl
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .bridge import bridge


@dataclass(frozen=True)
class Comment:
    platform: str
    author: str
    text: str
    id: str


def clean(value, limit):
    return "".join(c if c.isprintable() else " " for c in value[:limit]).strip()


class ConfigError(ValueError):
    """An error whose message contains only static configuration names."""


def setting(key):
    value = os.environ.get(key, "").strip()
    if not value or any(c.isspace() for c in value):
        raise ConfigError(f"Missing or invalid environment variable {key}")
    return value


def _local_windows(stop, publish):
    number = 0
    truncated = False
    # This CLI reader is a daemon. The Web console provides its own input queue.
    while not stop.is_set():
        line = sys.stdin.readline(4096)
        if not line or stop.is_set():
            return
        complete = line.endswith("\n") or len(line) < 4096
        if not truncated:
            text = clean(line, 500)
            if text:
                number += 1
                publish(Comment("local", "viewer", text, str(number)))
        truncated = not complete


def local(stop, publish, take, status):
    status("ready")
    if os.name == "nt":
        _local_windows(stop, publish)
        return
    fd = sys.stdin.fileno()
    pending = b""
    number = 0
    while not stop.is_set():
        if not select.select([fd], [], [], 0.2)[0]:
            continue
        chunk = os.read(fd, 8192)
        lines = (pending + chunk).split(b"\n")
        pending = lines.pop()[:4096]
        if not chunk:
            lines.append(pending)
        for line in lines:
            text = clean(line[:4096].decode("utf-8", "replace"), 500)
            if text:
                number += 1
                publish(Comment("local", "viewer", text, str(number)))
        if not chunk:
            return


def parse_twitch(line, channel, nick):
    match = re.fullmatch(r"(?:@(\S+) )?:([\w]+)![^ ]+ PRIVMSG #([\w]+) :(.*)", line)
    if not match:
        return None
    tags, login, room, text = match.groups()
    if room.lower() != channel or login.lower() == nick:
        return None
    message_id = dict(tag.split("=", 1) for tag in (tags or "").split(";") if "=" in tag).get("id", "")
    return Comment("twitch", login, clean(text, 500), message_id)


def twitch(stop, publish, take, status):
    nick = setting("TWITCH_NICK").lower()
    channel = setting("TWITCH_CHANNEL").lstrip("#").lower()
    token = setting("TWITCH_TOKEN").removeprefix("oauth:")
    if not all(re.fullmatch(r"[a-z0-9_]+", s) for s in (nick, channel)):
        raise ConfigError("Invalid TWITCH_CHANNEL or TWITCH_NICK")
    host = "irc.chat.twitch.tv"
    with socket.create_connection((host, 6697), timeout=5) as raw:
        with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as conn:
            def send(line):
                conn.sendall((line + "\r\n").encode())
            send("PASS oauth:" + token)
            send("NICK " + nick)
            send("CAP REQ :twitch.tv/tags twitch.tv/commands")
            send("JOIN #" + channel)
            pending = b""
            conn.settimeout(0.3)
            while not stop.is_set():
                reply = take()
                if reply:
                    comment, answer = reply
                    tag = ""
                    if re.fullmatch(r"[a-zA-Z0-9-]{1,64}", comment.id):
                        tag = "@reply-parent-msg-id=" + comment.id + " "
                    prefix = tag + "PRIVMSG #" + channel + " :"
                    content = ("@" + comment.author + " " + answer).encode()
                    send(prefix + content[:510-len(prefix)].decode("utf-8", "ignore"))
                try:
                    data = conn.recv(8192)
                except socket.timeout:
                    continue
                if not data:
                    raise ConnectionError("IRC disconnected")
                lines = (pending + data).split(b"\r\n")
                pending = lines.pop()
                if len(pending) > 16384:
                    raise ConnectionError("IRC framing error")
                for data_line in lines:
                    line = data_line.decode("utf-8", "replace")
                    if line.startswith("PING "):
                        send("PONG " + line[5:])
                    elif line.startswith(":tmi.twitch.tv NOTICE * :"):
                        raise PermissionError("IRC login failed")
                    elif re.fullmatch(r"(?:@\S+ )?:tmi\.twitch\.tv ROOMSTATE #" + channel, line):
                        status("ready")
                    elif line == ":tmi.twitch.tv RECONNECT":
                        raise ConnectionError("IRC reconnect requested")
                    else:
                        comment = parse_twitch(line, channel, nick)
                        if comment and comment.text:
                            publish(comment)


def youtube_request(token, params, body=None):
    url = "https://youtube.googleapis.com/youtube/v3/liveChat/messages?" + urlencode(params)
    data = json.dumps(body).encode() if body else None
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    with urlopen(Request(url, data=data, headers=headers), timeout=5) as response:
        return json.load(response)


def youtube(stop, publish, take, status):
    token = setting("YOUTUBE_ACCESS_TOKEN")
    chat_id = setting("YOUTUBE_LIVE_CHAT_ID")
    params = {"liveChatId": chat_id, "part": "id,snippet,authorDetails", "maxResults": 200}
    recent = deque(maxlen=2048)
    next_poll = 0.0
    while not stop.is_set():
        if time.monotonic() >= next_poll:
            page = youtube_request(token, params)
            if page.get("offlineAt"):
                status("broadcast ended")
                return
            for item in page.get("items", []):
                key = item["id"]
                snippet = item["snippet"]
                if "pageToken" in params and key not in recent and snippet["type"] == "textMessageEvent":
                    text = clean(snippet["textMessageDetails"]["messageText"], 500)
                    author = clean(item["authorDetails"]["displayName"], 64)
                    publish(Comment("youtube", author, text, key))
                recent.append(key)
            params["pageToken"] = page["nextPageToken"]
            next_poll = time.monotonic() + max(1, page["pollingIntervalMillis"] / 1000)
            status("ready")
        reply = take()
        if reply and not stop.is_set():
            comment, answer = reply
            text = ("@" + comment.author + " " + answer)[:200]
            snippet = {"liveChatId": chat_id, "type": "textMessageEvent",
                       "textMessageDetails": {"messageText": text}}
            result = youtube_request(token, {"part": "snippet"}, {"snippet": snippet})
            recent.append(result["id"])
        stop.wait(0.15)


ADAPTERS = {"local": local, "twitch": twitch, "youtube": youtube, "bridge": bridge}


class ChatHub:
    def __init__(self, platforms=("local",), auto_reply=False):
        self.platforms = tuple(dict.fromkeys(platforms))
        if any(p not in ADAPTERS for p in self.platforms):
            raise ValueError("Unknown chat platform")
        self.auto_reply = auto_reply
        self.inbox = queue.Queue(256)
        self.outbox = {p: queue.Queue(1) for p in self.platforms}
        self.next_reply = dict.fromkeys(self.platforms, 0.0)
        self._status = dict.fromkeys(self.platforms, "idle")
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.threads = []

    def _run(self, platform):
        def status(value):
            with self.lock:
                self._status[platform] = value

        recent_ids = deque(maxlen=2048)

        def publish(comment):
            if comment.id:
                if comment.id in recent_ids:
                    return
                recent_ids.append(comment.id)
            try:
                self.inbox.put_nowait(comment)
            except queue.Full:
                pass

        def take():
            try:
                return self.outbox[platform].get_nowait()
            except queue.Empty:
                return None

        try:
            for attempt in range(5):
                status("connecting")
                try:
                    ADAPTERS[platform](self.stop, publish, take, status)
                    return
                except (PermissionError, ssl.SSLCertVerificationError):
                    raise
                except OSError:
                    if platform != "twitch" or attempt == 4:
                        raise
                    status(f"disconnected; reconnect in {2 ** attempt}s")
                    if self.stop.wait(2 ** attempt):
                        return
        except ConfigError as error:
            status("error: " + str(error))
        except HTTPError as error:
            status(f"error: HTTP {error.code}")
        except Exception as error:
            # Transport exception text can include headers, tokens or request URLs.
            status("error: " + type(error).__name__)

    def start(self):
        if self.threads or self.stop.is_set():
            raise RuntimeError("ChatHub already started or closed")
        for platform in self.platforms:
            worker = threading.Thread(target=self._run, args=(platform,), daemon=True)
            self.threads.append(worker)
            worker.start()

    def statuses(self):
        with self.lock:
            return dict(self._status)

    def poll(self):
        comments = []
        for _ in range(self.inbox.maxsize):
            try:
                comments.append(self.inbox.get_nowait())
            except queue.Empty:
                break
        return comments

    def reply(self, comment, text):
        platform = comment.platform
        text = clean(text, 300)
        if not text or self.stop.is_set() or platform not in self.platforms:
            return False
        if platform == "local":
            return True  # CLI renders the accepted reply to the viewer.
        if not self.auto_reply or self.statuses()[platform] != "ready":
            return False
        now = time.monotonic()
        if now < self.next_reply[platform]:
            return False
        try:
            self.outbox[platform].put_nowait((comment, text))
        except queue.Full:
            return False
        self.next_reply[platform] = now + 3
        return True

    def close(self):
        self.stop.set()
        for worker in self.threads:
            worker.join(timeout=0.5)
