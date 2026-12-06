"""A seeded Snake game with a food-seeking, space-aware player."""
import random
from collections import deque


class SnakeGame:
    width = 20
    height = 14
    walls = frozenset()
    directions = ((1, 0), (0, 1), (-1, 0), (0, -1))

    def __init__(self, seed=None):
        self.random = random.Random(seed)
        self.round = self.tick = 0
        self._reset()

    def _reset(self):
        self.round += 1
        self.body = [(5, 6), (4, 6), (3, 6)]
        self.score = 0
        self.finished = False
        self.outcome = None
        self.food = self._food()

    @property
    def heading(self):
        head, neck = self.body[:2]
        return head[0] - neck[0], head[1] - neck[1]

    def _food(self):
        occupied = set(self.body)
        free = [(x, y) for y in range(self.height) for x in range(self.width)
                if (x, y) not in occupied]
        return self.random.choice(free) if free else None

    def _neighbors(self, cell, blocked):
        x, y = cell
        for dx, dy in self.directions:
            point = (x + dx, y + dy)
            if (0 <= point[0] < self.width and 0 <= point[1] < self.height
                    and point not in blocked):
                yield point

    def _rank(self, cell):
        # The tail vacates its cell on moves without food.
        blocked = set(self.body if cell == self.food else self.body[:-1])
        distances = {cell: 0}
        queue = deque([cell])
        while queue:
            current = queue.popleft()
            for nxt in self._neighbors(current, blocked):
                if nxt not in distances:
                    distances[nxt] = distances[current] + 1
                    queue.append(nxt)
        area = len(distances)
        return area >= len(self.body), -distances.get(self.food, 10**6), area

    def step(self):
        self.tick += 1
        if self.finished:
            self._reset()
            return "restart"
        moves = list(self._neighbors(self.body[0], set(self.body[:-1])))
        if not moves:
            return self._finish("loss")
        return self._move(max(moves, key=self._rank))

    def press(self, dx, dy):
        if self.finished:
            return "round_over"
        x, y = self.body[0]
        nxt = (x + dx, y + dy)
        if nxt == self.body[1]:
            return "reverse_blocked"
        self.tick += 1
        if not (0 <= nxt[0] < self.width and 0 <= nxt[1] < self.height):
            return self._finish("wall_collision")
        blocked = self.body if nxt == self.food else self.body[:-1]
        if nxt in blocked:
            return self._finish("body_collision")
        return self._move(nxt)

    def restart(self):
        if not self.finished:
            return "round_active"
        self.tick += 1
        self._reset()
        return "restart"

    def _finish(self, outcome):
        self.finished = True
        self.outcome = outcome
        return outcome

    def _move(self, nxt):
        if nxt != self.food:
            self.body.pop()
            self.body.insert(0, nxt)
            return "move"
        self.body.insert(0, nxt)
        self.score += 1
        self.food = self._food()
        if self.food is None:
            return self._finish("win")
        return "eat"


def commentary(game, event, lang="zh"):
    en = lang == "en"
    if event in ("start", "restart"):
        return f"Round {game.round}. Let's find some food." if en else f"第{game.round}局开始，出发寻找食物。"
    if event == "eat":
        return f"Another bite! Score {game.score}." if en else f"吃到了！这一局已经拿到{game.score}分。"
    if event == "win":
        return "The board is full. We won!" if en else "蛇身填满了棋盘，通关！"
    if event == "loss":
        return "No way out. Round over." if en else "前方没有安全落点，本局结束。"
    if game.tick % 40 == 0:
        return "Looking for a clear path to the food." if en else "正在寻找能安全靠近食物的路线。"
    return ""
