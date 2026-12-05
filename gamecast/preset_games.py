"""Bundled games whose state advances only when a player supplies an input."""
import math
import random

from .media import DIGITS, HEIGHT, WIDTH


BG = (17, 25, 39)
PANEL = (29, 44, 63)
EDGE = (54, 75, 95)
CELL = (40, 57, 75)
MINT = (144, 250, 207)
GREEN = (40, 211, 130)
GOLD = (255, 197, 84)
ROSE = (242, 107, 116)
INK = (13, 28, 40)
WHITE = (234, 243, 248)

ARROWS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


class Canvas:
    def __init__(self):
        self.pixels = bytearray(bytes(BG) * (WIDTH * HEIGHT))

    def box(self, x, y, width, height, color):
        left, right = max(x, 0), min(x + width, WIDTH)
        if right <= left:
            return
        row = bytes(color) * (right - left)
        for py in range(max(y, 0), min(y + height, HEIGHT)):
            offset = (py * WIDTH + left) * 3
            self.pixels[offset:offset + len(row)] = row

    def circle(self, x, y, radius, color):
        for dy in range(-radius, radius + 1):
            dx = math.isqrt(radius * radius - dy * dy)
            self.box(x - dx, y + dy, 2 * dx + 1, 1, color)

    def number(self, value, x, y, size, color):
        for index, digit in enumerate(str(value)):
            for pixel, enabled in enumerate(DIGITS[int(digit)]):
                if enabled == "1":
                    self.box(x + (index * 4 + pixel % 3) * size,
                             y + (pixel // 3) * size, size, size, color)

    def score(self, value, color):
        self.box(16, 16, 136, 43, PANEL)
        self.box(16, 16, 4, 43, color)
        self.number(value, 30, 24, 5, WHITE)

    def finish(self):
        return bytes(self.pixels)


class Relay:
    """Step on each beacon while staying inside the training grid."""

    keys = tuple(ARROWS)
    mouse = False
    columns, rows = 5, 4

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.tick = self.score = 0
        self._reset()

    def _reset(self):
        self.position = (0, 1)
        # One nearby beacon makes the relationship between movement and scoring visible.
        self.beacons = {(1, 1), (3, self.random.choice((0, 1))), (4, self.random.choice((2, 3)))}

    def apply(self, action):
        arrow = ARROWS.get(action.get("key")) if action["type"] == "key" else None
        if arrow is None:
            return "no direction selected"
        self.tick += 1
        x, y = self.position
        dest = (x + arrow[0], y + arrow[1])
        if not (0 <= dest[0] < self.columns and 0 <= dest[1] < self.rows):
            return "edge: robot stayed in place"
        self.position = dest
        if dest not in self.beacons:
            return "robot moved one cell"
        self.beacons.remove(dest)
        self.score += 1
        if not self.beacons:
            self._reset()
            return f"all three beacons lit, next board; total {self.score}"
        return f"beacon lit, {len(self.beacons)} remaining; total {self.score}"

    def render(self):
        canvas = Canvas()
        canvas.score(self.score, GOLD)
        canvas.box(165, 71, 310, 248, EDGE)
        for y in range(self.rows):
            for x in range(self.columns):
                px, py = 167 + x * 62, 73 + y * 62
                canvas.box(px, py, 58, 58, CELL)
                if (x, y) in self.beacons:
                    canvas.circle(px + 29, py + 29, 19, GOLD)
                    canvas.circle(px + 29, py + 29, 9, (255, 232, 161))
                if (x, y) == self.position:
                    canvas.box(px + 10, py + 10, 38, 38, MINT)
                    canvas.box(px + 18, py + 22, 7, 7, INK)
                    canvas.box(px + 33, py + 22, 7, 7, INK)
        return canvas.finish()


class Orbit:
    """Select the green star by clicking its screen position."""

    keys = ()
    mouse = True
    points = ((128, 119), (320, 119), (512, 119), (128, 261), (320, 261), (512, 261))
    radius = 45

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.target = self.random.choice(self.points)
        self.cursor = None
        self.tick = self.score = 0
        self.accent = GREEN

    def apply(self, action):
        if action["type"] not in ("click", "move"):
            return "no pointer action"
        self.tick += 1
        self.cursor = (round(action["x"] * (WIDTH - 1)), round(action["y"] * (HEIGHT - 1)))
        if action["type"] == "move":
            return "pointer moved"
        if action["button"] != "left" or math.dist(self.cursor, self.target) > self.radius:
            self.accent = ROSE
            return "missed the green circle"
        self.score += 1
        self.accent = GREEN
        self.target = self.random.choice(tuple(point for point in self.points if point != self.target))
        return f"target hit; total {self.score}"

    def render(self):
        canvas = Canvas()
        canvas.score(self.score, self.accent)
        for x, y in self.points:
            active = (x, y) == self.target
            canvas.circle(x, y, self.radius + 5, GREEN if active else EDGE)
            canvas.circle(x, y, self.radius, MINT if active else PANEL)
            if active:
                canvas.box(x - 3, y - 17, 6, 34, INK)
                canvas.box(x - 17, y - 3, 34, 6, INK)
            else:
                canvas.circle(x, y, 5, EDGE)
        if self.cursor:
            x, y = self.cursor
            canvas.circle(x, y, 8, WHITE)
            canvas.circle(x, y, 4, INK)
        return canvas.finish()


class Switchboard:
    """Match the displayed digit to the corresponding number key."""

    keys = ("1", "2", "3", "4")
    mouse = False

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.target = self.random.choice(self.keys)
        self.tick = self.score = 0
        self.accent = GOLD

    def apply(self, action):
        key = action.get("key")
        if action["type"] != "key" or key not in self.keys:
            return "no digit selected"
        self.tick += 1
        if key != self.target:
            self.accent = ROSE
            return "wrong digit, try again"
        self.score += 1
        self.accent = GREEN
        self.target = self.random.choice(tuple(key for key in self.keys if key != self.target))
        return f"digit matched; total {self.score}"

    def render(self):
        canvas = Canvas()
        canvas.score(self.score, self.accent)
        canvas.box(217, 61, 206, 200, self.accent)
        canvas.box(223, 67, 194, 188, WHITE)
        canvas.number(self.target, 272, 81, 32, INK)
        for index, key in enumerate(self.keys):
            x = 178 + 74 * index
            canvas.box(x, 280, 62, 58, PANEL)
            canvas.box(x + 2, 282, 58, 54, CELL)
            canvas.number(key, x + 19, 289, 8, WHITE)
        return canvas.finish()


PRESET_GAMES = {"relay": Relay, "orbit": Orbit, "switchboard": Switchboard}
