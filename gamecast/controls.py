"""A pixel-only test target using the bundled games' manual controls."""
import struct
import zlib

from .game import SnakeGame
from .maze import Maze
from .media import HEIGHT, WIDTH, render_rgb


DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def png(rgb):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    stride = WIDTH * 3
    rows = b"".join(b"\0" + rgb[offset:offset + stride] for offset in range(0, len(rgb), stride))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))


class BuiltinGame:
    keys = tuple(DIRECTIONS)
    mouse = False

    def __init__(self, game, seed):
        self.state = SnakeGame(seed) if game == "snake" else Maze(seed, solve=False)
        self.last_frame = None
        self.last_tick = -1

    def capture(self):
        if self.last_tick != self.state.tick:
            rgb = render_rgb(self.state)
            self.last_frame = png(rgb), rgb
            self.last_tick = self.state.tick
        return self.last_frame

    def apply(self, action):
        return self.state.press(*DIRECTIONS[action["key"]])
