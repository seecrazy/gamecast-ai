"""RGB rendering and synchronized PCM narration for FFmpeg."""
import os
import queue
import selectors
import shutil
import socket
import subprocess
import sys
import threading
import tempfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .voice import windows_speech

WIDTH, HEIGHT, RATE = 640, 360, 48000
DIGITS = ("111101101101111", "010110010010111", "111001111100111",
          "111001111001111", "101101111001001", "111100111001111",
          "111100111101111", "111001010010010", "111101111101111",
          "111101111001111")


def render_rgb(game):
    frame = bytearray(bytes((17, 26, 39)) * (WIDTH * HEIGHT))

    def rect(x, y, w, h, color):
        row = bytes(color) * w
        for yy in range(y, y + h):
            start = (yy * WIDTH + x) * 3
            frame[start:start + len(row)] = row

    cell = min((WIDTH - 64) // game.width, (HEIGHT - 40) // game.height)
    left = (WIDTH - cell * game.width) // 2
    top = (HEIGHT - cell * game.height) // 2

    def tile(pos, color):
        x, y = pos
        rect(left + x * cell + 1, top + y * cell + 1, cell - 2, cell - 2, color)

    rect(left - 2, top - 2, game.width * cell + 4, game.height * cell + 4, (51, 67, 82))
    rect(left, top, game.width * cell, game.height * cell, (24, 37, 52))
    for pos in game.walls:
        tile(pos, (70, 91, 113))
    for pos in game.body[1:]:
        tile(pos, (53, 181, 152))
    tile(game.body[0], (158, 247, 211))
    if game.food is not None:
        tile(game.food, (255, 153, 87))
    for i, digit in enumerate(str(game.score)):
        for k, bit in enumerate(DIGITS[int(digit)]):
            if bit == "1":
                rect(8 + i * 12 + k % 3 * 3, 10 + k // 3 * 3, 3, 3, (255, 194, 138))
    return bytes(frame)


class _Destination:
    """Own the encoder and both loopback inputs on one background thread."""

    def __init__(self, label, ffmpeg, fps, output, warning):
        self.label = label
        self.warning = warning
        self.frames = queue.Queue(maxsize=32)
        self.closing = threading.Event()
        self.aborted = threading.Event()
        self.failed = threading.Event()
        self.proc = None
        self.thread = threading.Thread(target=self.run, args=(ffmpeg, fps, output),
                                       name=label, daemon=True)
        self.thread.start()

    def submit(self, packet):
        if self.failed.is_set() or self.aborted.is_set():
            return
        try:
            self.frames.put_nowait(packet)
        except queue.Full:
            self.aborted.set()

    def run(self, ffmpeg, fps, output):
        try:
            self.open(ffmpeg, fps, output)
            try:
                while not self.aborted.is_set():
                    try:
                        video, audio = self.frames.get(timeout=.05)
                    except queue.Empty:
                        if self.closing.is_set():
                            break
                        continue
                    self.write(video, audio)
                if self.aborted.is_set():
                    raise RuntimeError("destination stalled")
            finally:
                self.close_encoder()
        except (OSError, RuntimeError):
            self.failed.set()
            message = f"{self.label} 输出失败，请检查连接、编码器和输出路径。"
            if self.warning:
                self.warning(message)
            else:
                print(message, file=sys.stderr, flush=True)
        finally:
            while not self.frames.empty():
                self.frames.get_nowait()

    def open(self, ffmpeg, fps, output):
        self.inputs = []
        args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n"]
        input_flags = ["-thread_queue_size", "16", "-probesize", "32", "-analyzeduration", "0"]
        encoding = ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset",
                    "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-r", "30",
                    "-g", "60", "-c:a", "aac", "-ar", str(RATE), "-b:a", "96k"]
        try:
            for fmt in (["-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{WIDTH}x{HEIGHT}",
                         "-framerate", str(fps)], ["-f", "s16le", "-ar", str(RATE), "-ac", "1"]):
                listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.inputs.append((listener, False))
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                listener.setblocking(False)
                args += input_flags + fmt + ["-i", f"tcp://127.0.0.1:{listener.getsockname()[1]}"]
            self.proc = subprocess.Popen(args + encoding + output, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except BaseException:
            self.close_inputs()
            raise

    def write(self, video, audio):
        # FFmpeg opens video first. Feed each input as its connection arrives.
        deadline = time.monotonic() + 10
        with selectors.DefaultSelector() as selector:
            for index, ((channel, connected), frame) in enumerate(zip(self.inputs, (video, audio))):
                event = selectors.EVENT_WRITE if connected else selectors.EVENT_READ
                selector.register(channel, event, (index, memoryview(frame), connected))
            while selector.get_map():
                if self.aborted.is_set() or self.proc.poll() is not None:
                    raise RuntimeError("FFmpeg 已停止，请检查输出路径或直播地址")
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待 FFmpeg 写入超时，请检查推流连接")
                for key, _ in selector.select(.25):
                    index, data, connected = key.data
                    channel = key.fileobj
                    if not connected:
                        try:
                            stream, _ = channel.accept()
                        except BlockingIOError:
                            continue
                        self.inputs[index] = (stream, True)
                        selector.unregister(channel)
                        channel.close()
                        stream.setblocking(False)
                        selector.register(stream, selectors.EVENT_WRITE, (index, data, True))
                        continue
                    try:
                        count = channel.send(data)
                    except BlockingIOError:
                        continue
                    if count == 0:
                        raise RuntimeError("FFmpeg 输入已关闭")
                    remaining = data[count:]
                    if remaining:
                        selector.modify(channel, selectors.EVENT_WRITE, (index, remaining, True))
                    else:
                        selector.unregister(channel)

    def close_inputs(self):
        for channel, connected in self.inputs:
            if connected:
                try:
                    channel.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
            channel.close()

    def close_encoder(self):
        self.close_inputs()
        try:
            code = self.proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            raise RuntimeError("FFmpeg shutdown timed out") from None
        if code:
            raise RuntimeError("FFmpeg output failed")


class MediaOutput:
    def __init__(self, fps, record=None, targets=(), lang="zh", *, warning=None):
        self.fps = fps
        self.record = record
        self.targets = tuple(targets)
        self.lang = lang
        self.warning = warning
        self.sinks = []
        self.voice = None
        self.utterance = None
        self.next_line = ""
        self.voice_stop = threading.Event()
        self.pending_audio = b""
        self.frames = 0

    def __enter__(self):
        if not self.record and not self.targets:
            return self
        self.ffmpeg = shutil.which("ffmpeg")
        self.say = shutil.which("say")
        self.espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        self.powershell = shutil.which("powershell.exe") if os.name == "nt" else None
        if not self.ffmpeg or not (self.say or self.espeak or self.powershell):
            raise RuntimeError("录制和推流需要 FFmpeg 及系统语音（say、espeak-ng 或 Windows PowerShell）")
        outputs = []
        if self.record:
            outputs.append(("录制", ["-movflags", "+faststart", "-f", "mp4",
                                      str(Path(self.record).absolute())]))
        for i, target in enumerate(self.targets, 1):
            outputs.append((f"直播 {i}", ["-rw_timeout", "6000000", "-f", "flv", target]))
        self.voice = ThreadPoolExecutor(max_workers=1, thread_name_prefix="narration")
        try:
            for label, output in outputs:
                self.sinks.append(_Destination(label, self.ffmpeg, self.fps, output, self.warning))
        except BaseException:
            self._close()
            raise
        return self

    def _voice_command(self, args, input_bytes=None, *, env=None):
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env) as child:
            deadline = time.monotonic() + 10
            while not self.voice_stop.is_set() and time.monotonic() < deadline:
                try:
                    output, _ = child.communicate(input_bytes, timeout=.2)
                except subprocess.TimeoutExpired:
                    input_bytes = None
                    continue
                if child.returncode:
                    raise RuntimeError("语音合成失败，请检查系统语音及语言包")
                return output
            child.kill()
            child.communicate()
            raise RuntimeError("语音合成已停止或超时")

    def _speech(self, line):
        with tempfile.TemporaryDirectory() as directory:
            wav = os.path.join(directory, "speech.wav")
            env = None
            if self.powershell:
                args, env = windows_speech(self.powershell, self.lang, wav)
            elif self.say:
                args = [self.say, "-v", "Samantha" if self.lang == "en" else "Tingting",
                        "-o", wav, "--file-format=WAVE", "--data-format=LEI16@48000", "-f", "-"]
            else:
                args = [self.espeak, "-v", "en" if self.lang == "en" else "zh", "-w", wav, "--stdin"]
            try:
                self._voice_command(args, line[:240].encode(), env=env)
                if self.say:
                    with wave.open(wav, "rb") as stream:
                        return stream.readframes(stream.getnframes())
                return self._voice_command([self.ffmpeg, "-loglevel", "error", "-i", wav,
                                            "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1"])
            except (subprocess.SubprocessError, OSError, wave.Error) as exc:
                raise RuntimeError("语音合成失败，请检查系统语音及语言包") from exc

    def write(self, game, text=""):
        if self.sinks:
            self.write_rgb(render_rgb(game), text)

    def write_rgb(self, rgb, text=""):
        if not self.sinks:
            return
        if len(rgb) != WIDTH * HEIGHT * 3:
            raise ValueError("视频帧需要 640 × 360 的 RGB24 数据。")
        if self.utterance is not None and self.utterance.done():
            self.pending_audio = self.utterance.result()
            self.utterance = None
        if text:
            self.next_line = text
        if not self.pending_audio and self.utterance is None and self.next_line:
            self.utterance = self.voice.submit(self._speech, self.next_line)
            self.next_line = ""
        end = (self.frames + 1) * RATE // self.fps
        size = 2 * (end - self.frames * RATE // self.fps)
        audio = self.pending_audio[:size].ljust(size, b"\0")
        self.pending_audio = self.pending_audio[size:]
        self.frames += 1
        packet = rgb, audio
        for sink in self.sinks:
            sink.submit(packet)
        self._check()

    @property
    def speaking(self):
        return bool(self.pending_audio or self.utterance or self.next_line)

    def _check(self):
        if self.sinks and all(sink.failed.is_set() or sink.aborted.is_set() for sink in self.sinks):
            raise RuntimeError("所有音视频输出均已停止")

    def _close(self):
        self.voice_stop.set()
        if self.voice is not None:
            self.voice.shutdown(wait=True, cancel_futures=True)
        for sink in self.sinks:
            sink.closing.set()
        deadline = time.monotonic() + 12
        for sink in self.sinks:
            sink.thread.join(max(0, deadline - time.monotonic()))
        for sink in self.sinks:
            if sink.thread.is_alive():
                sink.aborted.set()
        for sink in self.sinks:
            sink.thread.join()

    def __exit__(self, exc_type, exc, tb):
        self._close()
        if exc_type is None:
            self._check()
