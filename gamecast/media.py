"""RGB rendering and synchronized PCM narration for FFmpeg on POSIX."""
import os
import selectors
import shutil
import subprocess
import tempfile
import time
import wave
from pathlib import Path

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


class MediaOutput:
    def __init__(self, fps, record=None, targets=(), lang="zh"):
        self.fps = fps
        self.record = record
        self.targets = tuple(targets)
        self.lang = lang
        self.proc = None
        self.pending_audio = b""
        self.frames = 0

    def __enter__(self):
        if not self.record and not self.targets:
            return self
        self.ffmpeg = shutil.which("ffmpeg")
        self.say = shutil.which("say")
        self.espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        if not self.ffmpeg or not (self.say or self.espeak):
            raise RuntimeError("录制和推流需要 FFmpeg 及 say 或 espeak-ng")
        args = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n"]
        read_audio, write_audio = os.pipe()
        input_flags = ["-thread_queue_size", "16", "-probesize", "32", "-analyzeduration", "0"]
        args += [*input_flags, "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size",
                 f"{WIDTH}x{HEIGHT}", "-framerate", str(self.fps), "-i", "pipe:0",
                 *input_flags, "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", f"pipe:{read_audio}"]
        encoding = ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset",
                    "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-r", "30",
                    "-g", "60", "-c:a", "aac", "-ar", "48000", "-b:a", "96k"]
        if self.record:
            args += [*encoding, "-movflags", "+faststart", "-f", "mp4", str(Path(self.record).absolute())]
        for url in self.targets:
            args += [*encoding, "-rw_timeout", "6000000", "-f", "flv", url]
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, pass_fds=(read_audio,), bufsize=0)
        except BaseException:
            os.close(write_audio)
            raise
        finally:
            os.close(read_audio)
        self.audio_fd = write_audio
        os.set_blocking(write_audio, False)
        os.set_blocking(self.proc.stdin.fileno(), False)
        return self

    def _speech(self, line):
        with tempfile.TemporaryDirectory() as directory:
            wav = os.path.join(directory, "speech.wav")
            if self.say:
                args = [self.say, "-v", "Samantha" if self.lang == "en" else "Tingting",
                        "-o", wav, "--file-format=WAVE", "--data-format=LEI16@48000", "-f", "-"]
            else:
                args = [self.espeak, "-v", "en" if self.lang == "en" else "zh", "-w", wav, "--stdin"]
            try:
                subprocess.run(args, input=line[:240].encode(), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=True, timeout=10)
                if self.say:
                    with wave.open(wav, "rb") as stream:
                        return stream.readframes(stream.getnframes())
                return subprocess.run([self.ffmpeg, "-loglevel", "error", "-i", wav, "-f", "s16le",
                                       "-ac", "1", "-ar", str(RATE), "pipe:1"], capture_output=True,
                                      timeout=10, check=True).stdout
            except (subprocess.SubprocessError, OSError, wave.Error) as exc:
                raise RuntimeError("语音合成失败，请检查系统语音及语言包") from exc

    def write(self, game, text=""):
        if self.proc is None:
            return
        if not self.pending_audio and text:
            self.pending_audio = self._speech(text)
        end = (self.frames + 1) * RATE // self.fps
        size = 2 * (end - self.frames * RATE // self.fps)
        audio = self.pending_audio[:size].ljust(size, b"\0")
        self.pending_audio = self.pending_audio[size:]
        self.frames += 1
        # Both inputs must keep moving when the encoder or network applies backpressure.
        deadline = time.monotonic() + 10
        with selectors.DefaultSelector() as selector:
            for fd, data in ((self.audio_fd, audio), (self.proc.stdin.fileno(), render_rgb(game))):
                selector.register(fd, selectors.EVENT_WRITE, memoryview(data))
            while selector.get_map():
                if self.proc.poll() is not None:
                    raise RuntimeError("FFmpeg 已停止，请检查输出路径或直播地址")
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待 FFmpeg 写入超时，请检查推流连接")
                for key, _ in selector.select(.25):
                    try:
                        count = os.write(key.fd, key.data)
                    except BlockingIOError:
                        continue
                    except BrokenPipeError:
                        raise RuntimeError("FFmpeg 管道已关闭，请检查输出设置") from None
                    remaining = key.data[count:]
                    if remaining:
                        selector.modify(key.fd, selectors.EVENT_WRITE, remaining)
                    else:
                        selector.unregister(key.fd)

    def __exit__(self, exc_type, exc, tb):
        if self.proc is None:
            return
        os.close(self.audio_fd)
        self.proc.stdin.close()
        try:
            code = self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            if exc_type is None:
                raise RuntimeError("FFmpeg 收尾超时，输出可能不完整") from None
        else:
            if code and exc_type is None:
                raise RuntimeError("FFmpeg 输出失败，请检查录制路径、编码器或推流连接")
