"""Configuration shared by the CLI and local control console."""
import os
import re
from urllib.parse import urlsplit

GAMES = {
    "snake": "贪吃蛇",
    "maze": "迷宫寻路",
    "relay": "信标接力",
    "orbit": "星标点击",
    "switchboard": "数字中继",
    "drift": "陨石走廊",
    "lander": "月面缓降",
    "circuit": "线路拼图",
    "echo": "回声序列",
    "garden": "节水花园",
}
GAME_GROUPS = {
    "街机与操作": ("snake", "relay", "orbit", "drift"),
    "解谜与记忆": ("maze", "switchboard", "circuit", "echo"),
    "模拟与策略": ("lander", "garden"),
}
RULE_DEMOS = ("snake", "maze")
SNAKE_INPUTS = ("board", "pixels")
GOALS = {
    "snake": ("浅绿色方块是蛇头，绿色是蛇身，橙色圆点是食物。方向键一轮移动一格，"
              "避开边界和蛇身，不要朝第二节掉头。结束后用空格重开。"),
    "maze": "用方向键移动浅绿色方块，通过深色通道走到橙色出口，避开灰色墙。",
    "relay": "用方向键在方格上移动浅绿色机器人，踩亮三个金色信标。",
    "orbit": ("辨认绿色圆所在的行列，左键点击其中心。两排圆心的归一化 y 约为 0.33、0.73，"
              "三列圆心的归一化 x 约为 0.20、0.50、0.80。每次命中后重新观察画面。"),
    "switchboard": "观察画面中的大号数字，按下对应的数字键（1 至 4）。每次答对后重新观察。",
    "drift": "底部浅绿飞船有四条轨道。每次左右键换一轨并推进，空格原轨推进。最下方的红色陨石排会到达飞船，避开八排。",
    "lander": "仪表 H/V/F 是高度、下降速度、燃料。空格使速度加 1，上方向键耗 1 燃料使速度减 2（最低 1）。每步高度按新速度减少，接地时速度不超过 2 即软着陆。",
    "circuit": "按 1、2、3 顺时针旋转从左到右的线路块。在左上角显示的 8 次旋转内，把第一块上方的绿色电源接到第三块下方的端口。",
    "echo": "把画面从左到右的三位数字记在本场记忆里，再按空格隐藏。用 1 至 4 按顺序复述；结束后按空格开新一局。",
    "garden": "蓝底数字是地块当前水量，金底数字是目标，左上角是剩余水量。按 1、2、3 为对应地块浇 1 单位，使三块都达标。浇已达标的地块会浪费水。",
}
DESKTOP_GOAL = "观察窗口，识别游戏和控制方式，完成当前关卡。"
PERSONA = "一个自称小游的中文主播，表达自然简短，愿意承认操作失误。"


def model_url(backend):
    return "http://127.0.0.1:11434" if backend == "ollama" else "http://127.0.0.1:8080/v1"


def stream_urls(names):
    streams = []
    for name in names:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("推流目标须填写环境变量名")
        url = os.environ.get(name, "")
        try:
            parts = urlsplit(url)
            valid = parts.scheme in {"rtmp", "rtmps"} and bool(parts.hostname)
        except ValueError:
            valid = False
        if not valid or any(c.isspace() for c in url):
            raise ValueError(f"{name} 需要包含完整 RTMP(S) 推流地址")
        if url not in streams:
            streams.append(url)
    return streams
