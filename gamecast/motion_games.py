"""Turn-based obstacle flight and gravity simulation for the vision player."""
import random

from .preset_games import BG, CELL, EDGE, GOLD, GREEN, INK, MINT, PANEL, ROSE, WHITE, Canvas


LANES = (140, 260, 380, 500)
STEERING = {"left": -1, "right": 1, "space": 0}
TELEMETRY = {
    "H": ("101", "101", "111", "101", "101"),
    "V": ("101", "101", "101", "101", "010"),
    "F": ("111", "100", "110", "100", "100"),
}


class Drift:
    """Steer between visible meteor waves and survive eight steps."""

    keys = tuple(STEERING)
    mouse = False
    wave_count = 8
    initial_lane = 1

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.tick = 0
        self._reset()

    def _reset(self):
        self.lane = self.initial_lane
        self.passed = 0
        self.outcome = None
        self.waves = []
        clear_lane = self.lane
        for wave in range(self.wave_count):
            # Reserve a route with at most one lane change between successive waves.
            clear_lane = self.random.choice([lane for lane in range(len(LANES)) if abs(lane - clear_lane) <= 1])
            other_lanes = [lane for lane in range(len(LANES)) if lane != clear_lane]
            self.waves.append(frozenset(self.random.sample(other_lanes, 1 if wave == 0 else 2)))

    def apply(self, action):
        steering = STEERING.get(action.get("key")) if action["type"] == "key" else None
        if steering is None:
            return "no flight control selected"
        if self.outcome:
            if action["key"] != "space":
                return "flight ended; press space to restart"
            self._reset()
            self.tick += 1
            return "new corridor"

        self.tick += 1
        self.lane = min(len(LANES) - 1, max(0, self.lane + steering))
        if self.lane in self.waves[self.passed]:
            self.outcome = "collision"
            return f"meteor collision; {self.passed}/{self.wave_count} waves cleared"
        self.passed += 1
        if self.passed == self.wave_count:
            self.outcome = "clear"
            return "corridor cleared; 8/8 waves survived"
        return f"wave cleared; {self.passed}/{self.wave_count}"

    def render(self):
        canvas = Canvas()
        accent = ROSE if self.outcome == "collision" else GREEN if self.outcome else GOLD
        canvas.score(self.passed, accent)
        for lane, x in enumerate(LANES):
            canvas.box(x - 52, 60, 104, 283, PANEL)
            canvas.box(x - 52, 60, 104, 2, EDGE)
            canvas.number(lane + 1, x - 8, 71, 5, WHITE)
        for index, wave in enumerate(self.waves[self.passed:self.passed + 4]):
            y = 244 - 44 * index
            for x in LANES:
                canvas.box(x - 41, y - 1, 82, 2, CELL)
            for lane in wave:
                x = LANES[lane]
                canvas.circle(x, y, 19, ROSE)
                canvas.circle(x - 5, y - 4, 6, INK)
                canvas.circle(x + 7, y + 6, 3, INK)

        x = LANES[self.lane]
        ship = ROSE if self.outcome == "collision" else MINT
        canvas.box(x - 5, 282, 10, 29, ship)
        canvas.box(x - 11, 290, 22, 22, ship)
        canvas.box(x - 22, 300, 44, 18, ship)
        canvas.box(x - 4, 292, 8, 10, INK)
        canvas.box(x - 8, 319, 16, 6, accent)
        return canvas.finish()


def _meter(canvas, label, value, x, accent):
    canvas.box(x, 16, 176, 55, PANEL)
    canvas.box(x, 16, 4, 55, accent)
    for row, dots in enumerate(TELEMETRY[label]):
        for column, dot in enumerate(dots):
            if dot == "1":
                canvas.box(x + 16 + column * 4, 34 + row * 4, 4, 4, accent)
    canvas.number(value, x + 49, 27, 7, WHITE)


class Lander:
    """Spend limited thrust to touch down at a safe downward speed."""

    keys = ("up", "space")
    mouse = False
    safe_speed = 2

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.tick = 0
        self._reset()

    def _reset(self):
        self.height = self.random.randrange(22, 25)
        self.velocity = 2
        self.fuel = 4
        self.outcome = None
        self.thrust = False

    def apply(self, action):
        key = action.get("key") if action["type"] == "key" else None
        if key not in self.keys:
            return "no descent control selected"
        if self.outcome:
            if key != "space":
                return "descent ended; press space to restart"
            self._reset()
            self.tick += 1
            return "new descent"

        self.tick += 1
        self.thrust = key == "up" and self.fuel > 0
        if self.thrust:
            self.fuel -= 1
            self.velocity = max(1, self.velocity - 2)
        else:
            self.velocity += 1
        self.height = max(0, self.height - self.velocity)
        if self.height == 0:
            self.outcome = "landed" if self.velocity <= self.safe_speed else "crashed"
            return f"{self.outcome} at speed {self.velocity}"
        return f"height {self.height}, speed {self.velocity}, fuel {self.fuel}"

    def render(self):
        canvas = Canvas()
        accent = ROSE if self.outcome == "crashed" else GREEN if self.outcome else MINT
        _meter(canvas, "H", self.height, 27, MINT)
        _meter(canvas, "V", self.velocity, 232, GREEN if self.velocity <= self.safe_speed else ROSE)
        _meter(canvas, "F", self.fuel, 437, GOLD)
        for x, y in ((50, 128), (83, 184), (151, 97), (181, 244), (469, 120), (530, 215), (583, 166)):
            canvas.circle(x, y, 2, EDGE)
        canvas.box(405, 97, 4, 217, EDGE)
        for level in range(0, 25, 4):
            canvas.box(400, 312 - level * 8, 14, 2, EDGE)
        canvas.box(397, 310 - self.height * 8, 20, 6, MINT)
        canvas.box(0, 327, 640, 33, CELL)
        canvas.box(252, 321, 136, 6, accent)
        canvas.box(277, 327, 86, 7, EDGE)
        y = 303 - self.height * 8
        canvas.box(310, y - 14, 20, 29, accent)
        canvas.box(301, y - 6, 38, 17, accent)
        canvas.circle(320, y - 4, 5, BG)
        canvas.box(305, y + 11, 5, 7, accent)
        canvas.box(330, y + 11, 5, 7, accent)
        if self.thrust and self.outcome is None:
            canvas.box(316, y + 13, 8, 9, GOLD)
        return canvas.finish()


MOTION_GAMES = {"drift": Drift, "lander": Lander}
