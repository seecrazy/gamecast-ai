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
}
RULE_DEMOS = ("snake", "maze")
GOALS = {
    "snake": "用方向键让浅绿色的蛇头吃橙色食物，避开边界和绿色蛇身。",
    "maze": "用方向键移动浅绿色方块，通过深色通道走到橙色出口，避开灰色墙。",
    "relay": "用方向键在方格上移动浅绿色机器人，踩亮三个金色信标。",
    "orbit": ("辨认绿色圆所在的行列，左键点击其中心。两排圆心的归一化 y 约为 0.33、0.73，"
              "三列圆心的归一化 x 约为 0.20、0.50、0.80。每次命中后重新观察画面。"),
    "switchboard": "观察画面中的大号数字，按下对应的数字键（1 至 4）。每次答对后重新观察。",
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
