"""Command-line interface for the autonomous game broadcaster."""
import argparse
import os
import re
import signal
import sys
from pathlib import Path
from urllib.parse import urlsplit


GAMES = {"snake": "贪吃蛇", "maze": "迷宫寻路"}


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("需要正整数")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m gamecast", description="自主游戏主播")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="列出游戏")
    play = commands.add_parser("play", help="启动游戏与解说")
    play.add_argument("--game", choices=GAMES, default="snake")
    play.add_argument("--seed", type=int, default=1, help="游戏随机种子")
    play.add_argument("--ticks", type=positive, help="运行指定步数后结束")
    play.add_argument("--fps", type=int, choices=range(1, 31), metavar="1..30", default=8)
    play.add_argument("--record", type=Path, metavar="FILE.mp4", help="写入新的视频文件")
    play.add_argument("--stream-env", action="append", default=[], metavar="ENV", help="推流地址环境变量，可重复")
    play.add_argument("--chat", choices=("local", "twitch", "youtube", "bridge"), action="append",
                      help="评论来源，可重复；默认 local")
    play.add_argument("--reply", action="store_true", help="允许主播向已配置的平台发送回复")
    play.add_argument("--speak", action="store_true", help="在本机扬声器播放解说")
    play.add_argument("--model", metavar="MODEL", help="使用本地 Ollama 模型生成中文解说及回复")
    play.add_argument("--no-preview", action="store_true", help="关闭终端棋盘显示")
    args = parser.parse_args(argv)
    if args.command == "list":
        print("\n".join(f"{key}\t{title}" for key, title in GAMES.items()))
        return 0
    args.title = GAMES[args.game]
    args.chat = list(dict.fromkeys(args.chat or ["local"]))
    if args.record and (args.record.suffix.lower() != ".mp4" or args.record.exists()):
        parser.error("--record 需要尚未使用的 .mp4 路径")
    streams = []
    for name in args.stream_env:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            parser.error("--stream-env 需要环境变量名")
        url = os.environ.get(name, "")
        try:
            parsed = urlsplit(url)
            valid = parsed.scheme in {"rtmp", "rtmps"} and bool(parsed.hostname)
        except ValueError:
            valid = False
        if not valid or any(c.isspace() for c in url):
            parser.error(f"{name} 需要包含完整 RTMP(S) 推流地址")
        if url not in streams:
            streams.append(url)
    from .session import run
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        run(args, streams)
    except KeyboardInterrupt:
        print("已停止。", file=sys.stderr)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"启动或运行失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
