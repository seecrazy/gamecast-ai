"""Command-line interface for the autonomous game broadcaster."""
import argparse
import math
import os
import signal
import subprocess
import sys
from pathlib import Path
from .settings import DESKTOP_GOAL, GAMES, GOALS, PERSONA, RULE_DEMOS, SNAKE_INPUTS, model_url, stream_urls


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("需要正整数")
    return number


def seconds(value):
    duration = float(value)
    if not math.isfinite(duration) or not 0 <= duration <= 300:
        raise argparse.ArgumentTypeError("需要 0 至 300 秒之间的有限数值")
    return duration


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m gamecast", description="自主游戏主播")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="列出内置验收游戏")
    commands.add_parser("desktop-check", help="检查本机桌面游戏适配")
    console = commands.add_parser("web", help="启动本地 Web 控制台")
    console.add_argument("--port", type=int, default=8765, help="回环接口端口，0 为自动分配")
    play = commands.add_parser("play", help="启动游戏与解说")
    game_target = play.add_mutually_exclusive_group()
    game_target.add_argument("--game", choices=GAMES)
    game_target.add_argument("--app", type=Path, metavar="GAME", help="启动并控制 macOS .app 或 Windows .exe")
    play.add_argument("--window", help="用于选择该应用的游戏窗口标题")
    play.add_argument("--demo-rules", action="store_true", help="使用旧版规则演示，仅适用于内置游戏")
    play.add_argument("--snake-input", choices=SNAKE_INPUTS, default="board",
                      help="内置贪吃蛇观察方式：board 为截图加坐标，pixels 为纯截图")
    play.add_argument("--seed", type=int, default=1, help="游戏随机种子")
    play.add_argument("--ticks", type=positive, help="运行指定轮模型决策后结束，规则演示按游戏步数")
    play.add_argument("--fps", type=int, choices=range(1, 31), metavar="1..30", default=8)
    play.add_argument("--record", type=Path, metavar="FILE.mp4", help="写入新的视频文件")
    play.add_argument("--stream-env", action="append", default=[], metavar="ENV", help="推流地址环境变量，可重复")
    play.add_argument("--chat", choices=("local", "twitch", "youtube", "bridge"), action="append",
                      help="评论来源，可重复；默认 local")
    play.add_argument("--reply", action="store_true", help="允许主播向已配置的平台发送回复")
    play.add_argument("--speak", action="store_true", help="在本机扬声器播放解说")
    play.add_argument("--model", metavar="MODEL", help="支持图片输入的语言模型，可由 GAMECAST_MODEL 提供")
    play.add_argument("--backend", choices=("ollama", "openai"), default="ollama",
                      help="ollama 或 OpenAI-compatible")
    play.add_argument("--model-url", help="模型服务根地址或 OpenAI-compatible /v1 地址")
    play.add_argument("--model-timeout", type=seconds, default=90)
    play.add_argument("--action-ttl", type=seconds, default=20, help="桌面游戏观察到操作的最大允许延迟")
    play.add_argument("--decision-interval", type=seconds, default=0.25)
    play.add_argument("--goal", help="交给玩家的游戏目标或规则说明")
    play.add_argument("--persona", default=PERSONA)
    play.add_argument("--no-preview", action="store_true", help="关闭终端棋盘显示")
    args = parser.parse_args(argv)
    if args.command == "list":
        print("\n".join(f"{key}\t{title}" for key, title in GAMES.items()))
        return 0
    if args.command == "web":
        if not 0 <= args.port <= 65535:
            parser.error("--port 需要 0 到 65535 之间的整数")
        from .console import serve
        try:
            return serve(args.port)
        except OSError as exc:
            print(f"控制台启动失败：{exc}", file=sys.stderr)
            return 1
    if args.command == "desktop-check":
        from .desktop import desktop_status
        try:
            access = desktop_status()
            ready = access.pop("ready")
            for name, state in access.items():
                print(f"{name} {state}")
            return 0 if ready else 1
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            print(f"检查失败：{exc}", file=sys.stderr)
            return 1
    args.game = args.game or "snake"
    if args.window and not args.app:
        parser.error("--window 需要 --app")
    if args.demo_rules and (args.app or args.game not in RULE_DEMOS):
        parser.error("--demo-rules 仅支持 snake 和 maze，其余游戏需要视觉模型")
    args.title = args.app.stem if args.app else GAMES[args.game]
    args.goal = args.goal or (DESKTOP_GOAL if args.app else GOALS[args.game])
    if not args.demo_rules:
        args.model = args.model or os.environ.get("GAMECAST_MODEL")
        if not args.model:
            parser.error("视觉游戏需要 --model 或 GAMECAST_MODEL。规则演示使用 --demo-rules。")
        args.model_url = args.model_url or os.environ.get("GAMECAST_MODEL_URL") or model_url(args.backend)
        args.model_key = os.environ.get("GAMECAST_MODEL_API_KEY")
        if not args.model_timeout or not args.action_ttl:
            parser.error("--model-timeout 和 --action-ttl 必须大于零")
    args.chat = list(dict.fromkeys(args.chat or ["local"]))
    if args.record and (args.record.suffix.lower() != ".mp4" or args.record.exists()):
        parser.error("--record 需要尚未使用的 .mp4 路径")
    try:
        streams = stream_urls(args.stream_env)
    except ValueError as exc:
        parser.error(str(exc))
    if args.demo_rules:
        from .session import run
    else:
        from .live import run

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
