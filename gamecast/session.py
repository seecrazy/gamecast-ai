"""Own a single broadcast session and shut down each adapter on exit."""
import sys
import time
from collections import deque
from contextlib import ExitStack

from .game import SnakeGame, commentary
from .maze import Maze
from .media import MediaOutput
from .chat import ChatHub
from .host import LocalHost, answer


def printable(value):
    return "".join(c if c.isprintable() else " " for c in str(value))[:350]


def board(game):
    grid = [["·"] * game.width for _ in range(game.height)]
    for x, y in game.walls:
        grid[y][x] = "█"
    if game.food is not None:
        x, y = game.food
        grid[y][x] = "◆"
    for x, y in game.body[1:]:
        grid[y][x] = "●"
    x, y = game.body[0]
    grid[y][x] = "◎"
    return "\n".join(" ".join(row) for row in grid)


def run(args, streams):
    title = args.title
    game = SnakeGame(args.seed) if args.game == "snake" else Maze(args.seed)
    interactive = sys.stdout.isatty() and not args.no_preview
    history = deque(maxlen=6)

    def log(text):
        history.append(printable(text))
        if not interactive:
            print(history[-1], flush=True)

    with ExitStack() as stack:
        # Verify chat credentials before creating a recording or connecting to ingest.
        chat = ChatHub(args.chat, auto_reply=args.reply)
        stack.callback(chat.close)
        speaker = None
        if args.speak:
            from .speaker import Speaker
            speaker = Speaker()
            stack.callback(speaker.close)
        media = None
        if args.record or streams:
            if args.record:
                args.record.parent.mkdir(parents=True, exist_ok=True)
            media = stack.enter_context(MediaOutput(args.fps, record=args.record, targets=streams))
        chat.start()
        host = LocalHost(args.model)
        stack.callback(host.close)
        intro = f"{title}开局！" + ("目标是吃到食物并避开碰撞。" if args.game == "snake" else "这次要找到通向出口的路线。")
        host.submit(intro)
        status = {}
        reported_model_error = False
        deadline = time.monotonic()
        tick = 0
        while args.ticks is None or tick < args.ticks:
            event = game.step()
            tick += 1
            line = commentary(game, event) if args.game == "snake" else event
            if args.game == "maze" and not line and tick % (args.fps * 8) == 0:
                line = f"离出口还有 {len(game.route)} 步。"
            if line:
                host.submit(line)
            for platform, state in chat.statuses().items():
                if status.get(platform) != state:
                    log(f"[{platform}] {state}")
                    status[platform] = state
            for comment in chat.poll():
                log(f"[{comment.platform}] {comment.author}：{comment.text}")
                if comment.platform == "local" or args.reply:
                    host.submit(answer(title, game.score, game.round, comment.text), comment, comment.text)
            spoken = []
            for output in host.drain():
                text = printable(output.text)
                if output.comment:
                    source = output.comment
                    if source.platform != "local" and not chat.reply(source, text):
                        log(f"[{source.platform}] 回复未入队")
                        continue
                    log(f"[回复/{source.platform}] @{source.author} {text}")
                else:
                    log("[解说] " + text)
                spoken.append(text)
            if host.error.is_set() and not reported_model_error:
                log("本地模型连接失败，已使用游戏事件解说。")
                reported_model_error = True
            if speaker:
                speaker.speak(" ".join(spoken))
            if media:
                media.write(game, " ".join(spoken))
            if interactive:
                print("\033[2J\033[H" + f"{title}  第 {game.round} 局  得分 {game.score}\n"
                      + board(game) + "\n" + "\n".join(history), flush=True)
            deadline = max(time.monotonic(), deadline + 1 / args.fps)
            time.sleep(max(0, deadline - time.monotonic()))
    print(f"{title}结束，共 {tick} 步，得分 {game.score}。")
