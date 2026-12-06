"""Render bundled games and forward the model's manual controls."""
import struct
import zlib

from .game import SnakeGame
from .maze import Maze
from .media import HEIGHT, WIDTH, render_rgb
from .motion_games import MOTION_GAMES
from .preset_games import PRESET_GAMES
from .puzzle_games import PUZZLE_GAMES
from .snake_view import snake_rgb


BUILTIN_PRESETS = {**PRESET_GAMES, **MOTION_GAMES, **PUZZLE_GAMES}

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
        self.snake = game == "snake"
        self.preset = game in BUILTIN_PRESETS
        if self.preset:
            self.state = BUILTIN_PRESETS[game](seed)
            self.keys, self.mouse = self.state.keys, self.state.mouse
        elif self.snake:
            self.state = SnakeGame(seed)
            self.keys = (*DIRECTIONS, "space")
        elif game == "maze":
            self.state = Maze(seed, solve=False)
        else:
            raise ValueError("未知的内置游戏")
        self.last_frame = None
        self.last_tick = -1

    def capture(self):
        if self.last_tick != self.state.tick:
            if self.snake:
                rgb = snake_rgb(self.state)
            elif self.preset:
                rgb = self.state.render()
            else:
                rgb = render_rgb(self.state)
            self.last_frame = png(rgb), rgb
            self.last_tick = self.state.tick
        return self.last_frame

    def observation(self):
        state = self.state
        return {
            "width": state.width, "height": state.height,
            "head": state.body[0], "body": state.body[1:], "food": state.food,
            "round": state.round, "score": state.score, "round_over": state.finished,
        }

    def apply(self, action):
        if self.preset:
            return self.state.apply(action)
        if self.snake and action["key"] == "space":
            return self.state.restart()
        return self.state.press(*DIRECTIONS[action["key"]])
