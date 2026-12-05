"""Single-room JSON Lines transport for a trusted local platform adapter."""
import json
import os
import select
import signal
import subprocess
import threading
from collections import deque
from pathlib import Path

LIMIT = 8192


class _Records:
    def __init__(self, publish):
        self.publish = publish
        self.buffer = bytearray()
        self.dropping = False

    def feed(self, data):
        # Discard through the newline after an oversized record, including its suffix.
        chunks = deque(data.split(b"\n"))
        tail = chunks.pop()
        for chunk in chunks:
            if not self.dropping and len(self.buffer) + len(chunk) <= LIMIT:
                self.parse(self.buffer + chunk)
            self.buffer.clear()
            self.dropping = False
        if not self.dropping and len(self.buffer) + len(tail) <= LIMIT:
            self.buffer.extend(tail)
        else:
            self.buffer.clear()
            self.dropping = True

    def parse(self, data):
        from .chat import Comment, clean

        try:
            record = json.loads(data.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            return
        if isinstance(record, dict) and all(isinstance(record.get(k), str) for k in ("id", "author", "text")):
            mid = record["id"]
            author = clean(record["author"], 64)
            message = clean(record["text"], 500)
            if mid and len(mid) <= 256 and mid.isprintable() and author and message:
                self.publish(Comment("bridge", author, message, mid))


def _reply(take):
    reply = take()
    if not reply:
        return b""
    comment, answer = reply
    record = {"id": comment.id, "author": comment.author, "text": answer}
    return (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")


def _windows_bridge(proc, stop, take, records):
    disconnected = threading.Event()

    def receive():
        try:
            while not stop.is_set() and not disconnected.is_set():
                data = proc.stdout.read(LIMIT)
                if not data:
                    return
                records.feed(data)
        except (OSError, ValueError):
            pass
        finally:
            disconnected.set()

    def send():
        try:
            while not stop.is_set() and not disconnected.is_set():
                pending = memoryview(_reply(take))
                if not pending:
                    stop.wait(.08)
                while pending:
                    count = proc.stdin.write(pending)
                    if not count:
                        return
                    pending = pending[count:]
        except (OSError, ValueError):
            pass
        finally:
            disconnected.set()

    reader = threading.Thread(target=receive, name="bridge-input", daemon=True)
    writer = threading.Thread(target=send, name="bridge-output", daemon=True)
    reader.start()
    writer.start()
    try:
        while not stop.wait(.08):
            if disconnected.is_set() or proc.poll() is not None:
                raise ConnectionError("Bridge disconnected")
    finally:
        # Terminating the child closes its end of both blocking pipes.
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=2)
        reader.join(.2)
        writer.join(.2)


def _posix_bridge(proc, stop, take, records):
    incoming, outgoing = proc.stdout.fileno(), proc.stdin.fileno()
    os.set_blocking(incoming, False)
    os.set_blocking(outgoing, False)
    pending = b""
    try:
        while not stop.is_set():
            if not pending:
                pending = _reply(take)
            readable, writable, _ = select.select([incoming], [outgoing] if pending else [], [], .08)
            if writable:
                pending = pending[os.write(outgoing, pending):]
            if readable:
                data = os.read(incoming, LIMIT)
                if not data:
                    raise ConnectionError("Bridge disconnected")
                records.feed(data)
    finally:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=.2)
            except subprocess.TimeoutExpired:
                continue


def bridge(stop, publish, take, status):
    from .chat import ConfigError

    path = os.environ.get("GAMECAST_CHAT_BRIDGE", "")
    if not os.path.isabs(path) or not os.path.isfile(path) or not os.access(path, os.X_OK):
        raise ConfigError("GAMECAST_CHAT_BRIDGE requires an absolute executable file path")
    windows = os.name == "nt"
    if windows and Path(path).suffix.lower() != ".exe":
        raise ConfigError("GAMECAST_CHAT_BRIDGE on Windows requires an executable .exe")

    proc = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, shell=False, bufsize=0,
                            start_new_session=not windows)
    try:
        status("ready")
        run = _windows_bridge if windows else _posix_bridge
        run(proc, stop, take, _Records(publish))
    finally:
        proc.stdin.close()
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
