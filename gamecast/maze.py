"""Seeded perfect mazes and a shortest-path autonomous player."""
import random
from collections import deque


class Maze:
    width = 17
    height = 13
    directions = ((1, 0), (0, 1), (-1, 0), (0, -1))

    def __init__(self, seed=0, *, solve=True):
        self.solve = solve
        self.random = random.Random(seed)
        self.tick = 0
        self.round = 0
        self.score = 0
        self._start_round()

    def _start_round(self):
        self.round += 1
        self.position = (1, 1)
        self.exit = (self.width - 2, self.height - 2)
        self.open_cells = {self.position}
        stack = [self.position]
        while stack:
            x, y = stack[-1]
            options = [(dx, dy) for dx, dy in self.directions
                       if 0 < x + 2*dx < self.width - 1 and 0 < y + 2*dy < self.height - 1
                       and (x + 2*dx, y + 2*dy) not in self.open_cells]
            if not options:
                stack.pop()
                continue
            dx, dy = self.random.choice(options)
            cell = (x + 2*dx, y + 2*dy)
            self.open_cells.update(((x + dx, y + dy), cell))
            stack.append(cell)
        self.walls = {(x, y) for x in range(self.width) for y in range(self.height)} - self.open_cells
        self.route = self._find_route() if self.solve else deque()

    def _find_route(self):
        pending = deque([self.position])
        parents = {self.position: None}
        while pending:
            current = pending.popleft()
            if current == self.exit:
                break
            for dx, dy in self.directions:
                neighbor = current[0] + dx, current[1] + dy
                if neighbor in self.open_cells and neighbor not in parents:
                    pending.append(neighbor)
                    parents[neighbor] = current
        route = deque()
        cell = self.exit
        while cell != self.position:
            route.appendleft(cell)
            cell = parents[cell]
        return route

    def advance(self):
        if not self.route:
            self._start_round()
            return f"第 {self.round} 座迷宫已生成，开始寻找出口。"
        self.position = self.route.popleft()
        if not self.route:
            self.score += 1
            return f"抵达出口！已经走通 {self.score} 座迷宫。"
        return ""

    def press(self, dx, dy):
        self.tick += 1
        if self.position == self.exit:
            self._start_round()
            return "restart"
        x, y = self.position
        target = (x + dx, y + dy)
        if target not in self.open_cells:
            return "wall"
        self.position = target
        if self.position == self.exit:
            self.score += 1
            return "win"
        return "move"

    @property
    def body(self):
        return [self.position]

    @property
    def food(self):
        return self.exit

    def step(self):
        self.tick += 1
        return self.advance()
