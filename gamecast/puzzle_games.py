"""Turn-based visual games for planning, recall, and resource allocation."""

import random

from .preset_games import BG, CELL, EDGE, GOLD, GREEN, INK, MINT, PANEL, ROSE, WHITE, Canvas


TERMINAL_COLORS = {"won": GREEN, "lost": ROSE}
BLUE = (89, 182, 238)


class Circuit:
    """Rotate three modules to feed power from a top terminal to a bottom terminal."""

    keys = ("1", "2", "3", "space")
    mouse = False
    # The ports are in clockwise order: north, east, south, west.
    tiles = ((0, 1), (1, 3), (2, 3))

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.tick = 0
        self._reset()

    def _reset(self):
        self.rotations = [self.random.randrange(4), self.random.randrange(2), self.random.randrange(4)]
        if self.rotations == [0, 0, 0]:
            self.rotations[0] = 1
        self.left = 8
        self.phase = "play"

    def _ports(self):
        return [
            {(port + turn) % 4 for port in ports}
            for ports, turn in zip(self.tiles, self.rotations)
        ]

    def _power(self, tiles):
        first, second, third = tiles
        source = 0 in first
        middle = source and 1 in first and 3 in second
        last = middle and 1 in second and 3 in third
        return source, middle, last

    def apply(self, action):
        key = action.get("key") if action.get("type") == "key" else None
        if self.phase != "play":
            if key == "space":
                self.tick += 1
                self._reset()
                return "new circuit"
            return "press space for a new circuit"
        if key not in self.keys[:3]:
            return "press 1, 2 or 3 to rotate a module"
        self.tick += 1
        self.left -= 1
        module = int(key) - 1
        self.rotations[module] = (self.rotations[module] + 1) % 4
        tiles = self._ports()
        powered = self._power(tiles)
        if powered[-1] and 2 in tiles[-1]:
            self.phase = "won"
            return "circuit connected; press space for a new circuit"
        if self.left == 0:
            self.phase = "lost"
            return "out of rotations; press space for a new circuit"
        return f"module {key} rotated; {self.left} rotations left"

    def render(self):
        canvas = Canvas()
        canvas.score(self.left, TERMINAL_COLORS.get(self.phase, GOLD))
        tiles = self._ports()
        powered = self._power(tiles)
        source, sink = 176, 464
        terminal_color = GREEN if self.phase == "won" else BLUE
        canvas.box(source - 7, 70, 14, 52, GREEN)
        canvas.circle(source, 70, 13, MINT)
        canvas.box(sink - 7, 235, 14, 53, terminal_color)
        canvas.circle(sink, 288, 13, terminal_color)

        for index, (ports, connected) in enumerate(zip(tiles, powered)):
            x = 176 + index * 144
            y = 180
            canvas.box(x - 70, y - 60, 140, 120, EDGE)
            canvas.box(x - 66, y - 56, 132, 112, PANEL)
            color = GREEN if connected else BLUE
            strokes = ((x - 7, y - 60, 14, 60), (x, y - 7, 70, 14),
                       (x - 7, y, 14, 60), (x - 70, y - 7, 70, 14))
            for port in ports:
                canvas.box(*strokes[port], color)
            canvas.circle(x, y, 13, color)
            canvas.box(x - 58, y - 49, 26, 32, CELL)
            canvas.number(index + 1, x - 51, y - 43, 4, WHITE)
        for index in (0, 1):
            if 1 in tiles[index] and 3 in tiles[index + 1]:
                x = 246 + index * 144
                canvas.box(x, 173, 4, 14, GREEN if powered[index + 1] else BLUE)
        return canvas.finish()


class Echo:
    """Inspect three numbers, hide them, and play back the sequence from memory."""

    digits = ("1", "2", "3", "4")
    keys = (*digits, "space")
    mouse = False
    length = 3

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.tick = 0
        self._reset()

    def _reset(self):
        self.sequence = tuple(self.random.choice(self.digits) for _ in range(self.length))
        self.progress = 0
        self.phase = "show"

    def apply(self, action):
        key = action.get("key") if action.get("type") == "key" else None
        if self.phase in TERMINAL_COLORS:
            if key == "space":
                self.tick += 1
                self._reset()
                return "new echo sequence"
            return "press space for a new sequence"
        if self.phase == "show":
            if key == "space":
                self.tick += 1
                self.phase = "recall"
                return "sequence hidden; enter digits from left to right"
            return "memorize the sequence, then press space"
        if key not in self.digits:
            return "enter the next digit using keys 1 through 4"
        self.tick += 1
        if key != self.sequence[self.progress]:
            self.phase = "lost"
            return "digit mismatch; press space for a new sequence"
        self.progress += 1
        if self.progress == self.length:
            self.phase = "won"
            return "sequence recalled; press space for a new sequence"
        return f"digit correct; {self.progress} of {self.length} recalled"

    def render(self):
        canvas = Canvas()
        phase_color = GOLD if self.phase == "show" else BLUE
        canvas.score(self.progress, TERMINAL_COLORS.get(self.phase, phase_color))
        for index, digit in enumerate(self.sequence):
            x = 112 + index * 144
            color = GREEN if index < self.progress else phase_color
            if self.phase == "lost" and index == self.progress:
                color = ROSE
            canvas.box(x, 100, 128, 148, color)
            canvas.box(x + 5, 105, 118, 138, PANEL)
            if self.phase == "show" or self.phase in TERMINAL_COLORS:
                canvas.number(digit, x + 31, 119, 22, WHITE)
            elif index < self.progress:
                canvas.circle(x + 64, 174, 21, MINT)
            else:
                canvas.box(x + 40, 169, 48, 10, EDGE)
        for index, digit in enumerate(self.digits):
            x = 179 + 74 * index
            canvas.box(x, 283, 60, 56, CELL)
            canvas.number(digit, x + 18, 291, 8, WHITE)
        return canvas.finish()


class Garden:
    """Allocate six units of water across three zones with visible soil targets."""

    zones = ("1", "2", "3")
    keys = (*zones, "space")
    mouse = False
    budget = 6

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.tick = 0
        self._reset()

    def _reset(self):
        needed = list(self.random.choice(((1, 1, 3), (1, 2, 2), (1, 2, 3), (2, 2, 2))))
        self.random.shuffle(needed)
        self.watered = [self.random.randrange(5 - need) for need in needed]
        self.targets = [current + need for current, need in zip(self.watered, needed)]
        self.left = self.budget
        self.phase = "play"

    def apply(self, action):
        key = action.get("key") if action.get("type") == "key" else None
        if self.phase != "play":
            if key == "space":
                self.tick += 1
                self._reset()
                return "new garden"
            return "press space for a new garden"
        if key not in self.zones:
            return "press 1, 2 or 3 to water a zone"
        zone = int(key) - 1
        self.tick += 1
        self.left -= 1
        filled = self.watered[zone] == self.targets[zone]
        if not filled:
            self.watered[zone] += 1
        if self.watered == self.targets:
            self.phase = "won"
            return "all zones watered; press space for a new garden"
        if self.left == 0:
            self.phase = "lost"
            return "water budget exhausted; press space for a new garden"
        if filled:
            return f"water wasted on zone {key}; {self.left} water left"
        return f"zone {key} watered; {self.left} water left"

    def render(self):
        canvas = Canvas()
        canvas.score(self.left, TERMINAL_COLORS.get(self.phase, BLUE))
        for index, (current, target) in enumerate(zip(self.watered, self.targets), 1):
            x = 85 + (index - 1) * 160
            frame = GREEN if current == target else EDGE
            canvas.box(x, 79, 148, 248, frame)
            canvas.box(x + 4, 83, 140, 240, PANEL)
            canvas.number(index, x + 64, 96, 7, WHITE)
            canvas.box(x + 25, 226, 98, 30, CELL)
            height = 16 + 14 * current
            canvas.box(x + 70, 226 - height, 8, height, GREEN)
            canvas.circle(x + 61, 235 - height, 12, GREEN)
            canvas.circle(x + 86, 230 - height, 12, MINT)
            for level in range(1, 5):
                color = BLUE if level <= current else BG
                y = 226 - level * 17
                canvas.box(x + 29, y, 18, 12, GOLD if level <= target else CELL)
                canvas.box(x + 31, y + 2, 14, 8, color)
            canvas.box(x + 24, 270, 43, 40, BLUE)
            canvas.box(x + 81, 270, 43, 40, GOLD)
            canvas.number(current, x + 36, 275, 6, INK)
            canvas.number(target, x + 93, 275, 6, INK)
        return canvas.finish()


PUZZLE_GAMES = {"circuit": Circuit, "echo": Echo, "garden": Garden}
