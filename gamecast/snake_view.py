"""Render the manual Snake board with visible grid, direction and round state."""

from .media import HEIGHT, WIDTH, render_rgb
from .preset_games import Canvas

GRID = (44, 62, 81)
LABEL = (140, 167, 184)
GLYPHS = {
    "A": ("010", "101", "111", "101", "101"),
    "C": ("111", "100", "100", "100", "111"),
    "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"),
    "I": ("111", "010", "010", "010", "111"),
    "N": ("1001", "1101", "1011", "1001", "1001"),
    "P": ("110", "101", "110", "100", "100"),
    "S": ("111", "100", "111", "001", "111"),
    "W": ("10001", "10001", "10101", "10101", "01010"),
}


def _label(canvas, value, x, y, color):
    for letter in value:
        glyph = GLYPHS[letter]
        for row, bits in enumerate(glyph):
            for col, enabled in enumerate(bits):
                if enabled == "1":
                    canvas.box(x + 2 * col, y + 2 * row, 2, 2, color)
        x += 2 * (len(glyph[0]) + 1)


def snake_rgb(game):
    canvas = Canvas()
    canvas.pixels = bytearray(render_rgb(game))
    cell = min((WIDTH - 64) // game.width, (HEIGHT - 40) // game.height)
    left = (WIDTH - cell * game.width) // 2
    top = (HEIGHT - cell * game.height) // 2

    for x in range(game.width):
        canvas.box(left + x * cell, top, 1, cell * game.height, GRID)
        if x % 5 == 0 or x == game.width - 1:
            canvas.number(x, left + x * cell + 3, 10, 2, LABEL)
    for y in range(game.height):
        canvas.box(left, top + y * cell, cell * game.width, 1, GRID)
        if y % 4 == 0 or y == game.height - 1:
            canvas.number(y, left - 21, top + y * cell + 6, 2, LABEL)

    if game.food is not None:
        x, y = game.food
        fx = left + x * cell
        fy = top + y * cell
        canvas.box(fx + 1, fy + 1, cell - 2, cell - 2, (24, 37, 52))
        canvas.circle(fx + cell // 2, fy + cell // 2, 9, (255, 194, 112))
        canvas.circle(fx + cell // 2, fy + cell // 2, 7, (255, 153, 87))
        canvas.circle(fx + cell // 2 - 3, fy + cell // 2 - 3, 2, (255, 232, 161))

    hx, hy = game.body[0]
    cx = left + hx * cell + cell // 2
    cy = top + hy * cell + cell // 2
    dx, dy = game.heading
    for side in (-1, 1):
        ex = cx + 5 * dx + side * 4 * dy
        ey = cy + 5 * dy - side * 4 * dx
        canvas.box(ex - 1, ey - 1, 3, 3, (13, 28, 40))

    if game.finished:
        color = (135, 232, 178) if game.outcome == "win" else (255, 140, 144)
        canvas.box(left - 2, top - 2, 2, game.height * cell + 4, color)
        canvas.box(left + game.width * cell, top - 2, 2, game.height * cell + 4, color)
        _label(canvas, "WIN" if game.outcome == "win" else "END", 281, 343, color)
        _label(canvas, "SPACE", 321, 343, LABEL)
    return canvas.finish()
