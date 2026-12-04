"""Single-room JSON Lines transport for a trusted POSIX platform adapter."""
import json
import os
import select
import signal
import subprocess
from collections import deque

LIMIT = 8192


def bridge(stop, publish, take, status):
    from .chat import Comment, ConfigError, clean

    path = os.environ.get("GAMECAST_CHAT_BRIDGE", "")
    if not os.path.isabs(path) or not os.path.isfile(path) or not os.access(path, os.X_OK):
        raise ConfigError("GAMECAST_CHAT_BRIDGE requires an absolute executable file path")

    proc = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, shell=False, bufsize=0,
                            start_new_session=True)
    try:
        incoming, outgoing = proc.stdout.fileno(), proc.stdin.fileno()
        os.set_blocking(incoming, False)
        os.set_blocking(outgoing, False)
        buffer = bytearray()
        dropping = False
        pending = b""
        status("ready")
        while not stop.is_set():
            if not pending:
                reply = take()
                if reply:
                    comment, answer = reply
                    record = {"id": comment.id, "author": comment.author, "text": answer}
                    pending = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
            readable, writable, _ = select.select([incoming], [outgoing] if pending else [], [], .08)
            if writable:
                pending = pending[os.write(outgoing, pending):]
            if not readable:
                continue
            data = os.read(incoming, LIMIT)
            if not data:
                raise ConnectionError("Bridge disconnected")
            # Discard through the newline after an oversized record, including its suffix.
            chunks = deque(data.split(b"\n"))
            tail = chunks.pop()
            for chunk in chunks:
                if not dropping and len(buffer) + len(chunk) <= LIMIT:
                    try:
                        record = json.loads((buffer + chunk).decode("utf-8"))
                    except (UnicodeError, ValueError, RecursionError):
                        record = None
                    if isinstance(record, dict) and all(
                        isinstance(record.get(k), str) for k in ("id", "author", "text")
                    ):
                        mid = record["id"]
                        author = clean(record["author"], 64)
                        message = clean(record["text"], 500)
                        if mid and len(mid) <= 256 and mid.isprintable() and author and message:
                            publish(Comment("bridge", author, message, mid))
                buffer.clear()
                dropping = False
            if not dropping and len(buffer) + len(tail) <= LIMIT:
                buffer.extend(tail)
            else:
                buffer.clear()
                dropping = True
    finally:
        proc.stdin.close()
        proc.stdout.close()
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=.2)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
