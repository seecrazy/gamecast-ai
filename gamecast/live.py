"""Run the vision model as the sole decision maker while media and chat tick."""
import queue
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from .chat import ChatHub
from .controls import BuiltinGame
from .media import MediaOutput
from .player import PlayerError, VisionPlayer
from .session import printable


def run(args, streams):
    player = VisionPlayer(args.backend, args.model, args.model_url,
                          api_key=args.model_key, timeout=args.model_timeout)
    history = deque(maxlen=12)
    actionable = deque()
    recent_chat = deque(maxlen=8)
    exchange = queue.Queue(maxsize=1)
    results = queue.Queue(maxsize=1)
    chat_status = {}
    comment_id = rounds = failures = 0
    memory = ""
    inflight = False
    speak = None
    next_action = next_request = 0.0
    request_started = action_deadline = 0.0

    def inference():
        while True:
            task = exchange.get()
            if task is None:
                return
            image, arguments, references, started = task
            try:
                result = player.decide(image, **arguments)
            except PlayerError as exc:
                result = exc
            results.put((result, references, started, time.monotonic()))

    with ExitStack() as stack:
        if args.app:
            from .desktop import DESKTOP_KEYS, DesktopGame
            game = stack.enter_context(DesktopGame(args.app, window_title=args.window))
            keys, mouse = DESKTOP_KEYS, True
        else:
            game = BuiltinGame(args.game, args.seed)
            keys, mouse = game.keys, game.mouse

        image, rgb = game.capture()
        frame_at = time.monotonic()
        operation = None
        active_action = None
        desktop = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="game-window")) if args.app else None

        chat = ChatHub(args.chat, auto_reply=args.reply)
        stack.callback(chat.close)
        chat.start()
        if args.speak:
            from .speaker import Speaker
            speak = Speaker()
            stack.callback(speak.close)
        media = None
        if args.record or streams:
            if args.record:
                args.record.parent.mkdir(parents=True, exist_ok=True)
            media = stack.enter_context(MediaOutput(args.fps, record=args.record, targets=streams))

        def apply(action):
            kind = action["type"]
            if kind == "wait":
                return "wait"
            if not args.app:
                return game.apply(action)
            if kind == "key":
                game.act(action["key"], duration_ms=action["duration_ms"])
            elif kind == "click":
                game.act("click", action["x"], action["y"], button=action.get("button", "left"))
            else:
                game.act("move", action["x"], action["y"])
            return "input sent"

        def desktop_operation(action):
            result = apply(action) if action else None
            frame = game.capture()
            return result, frame, time.monotonic()

        def report(action, result):
            history.append({"action": action, "result": result})
            print(f"[操作] {action} → {result}", flush=True)

        def stop_worker():
            try:
                exchange.put_nowait(None)
            except queue.Full:
                pass

        threading.Thread(target=inference, name="vision-player", daemon=True).start()
        stack.callback(stop_worker)
        print(f"[玩家] {args.title} · {args.backend} · {args.model}", flush=True)
        while True:
            tick_started = time.monotonic()
            lines = []
            if operation and operation.done():
                result, (image, rgb), frame_at = operation.result()
                operation = None
                if active_action:
                    report(active_action, result)
                    active_action = None
            for platform, state in chat.statuses().items():
                if chat_status.get(platform) != state:
                    print(f"[{platform}] {printable(state)}", flush=True)
                    chat_status[platform] = state
            for comment in chat.poll():
                comment_id += 1
                rid = str(comment_id)
                recent_chat.append((rid, comment))
                print(f"[{comment.platform}] {printable(comment.author)}：{printable(comment.text)}", flush=True)

            try:
                decision, references, observed, completed = results.get_nowait()
            except queue.Empty:
                if inflight and tick_started - request_started >= args.model_timeout:
                    raise RuntimeError("视觉模型决策超时，未发送游戏输入")
            else:
                if completed - request_started >= args.model_timeout:
                    raise RuntimeError("视觉模型决策超时，未发送游戏输入")
                inflight = False
                next_request = time.monotonic() + args.decision_interval
                if isinstance(decision, PlayerError):
                    failures += 1
                    print(f"[模型] {decision}，本轮未发送操作。", flush=True)
                    if failures >= 3:
                        raise RuntimeError("连续三轮没有有效模型决策")
                else:
                    failures = 0
                    rounds += 1
                    memory = decision.memory or memory
                    if time.monotonic() - observed <= args.action_ttl or not args.app:
                        actionable.extend(decision.actions)
                        action_deadline = observed + args.action_ttl
                    else:
                        history.append({"result": "observation expired; inputs skipped"})
                        print("[玩家] 观察已过期，本轮操作已跳过。", flush=True)
                    if decision.commentary:
                        text = printable(decision.commentary)
                        print(f"[解说] {text}", flush=True)
                        lines.append(text)
                    for reply in decision.replies:
                        comment = references.get(reply["id"])
                        if comment is None:
                            continue
                        text = printable(reply["text"])
                        if comment.platform == "local":
                            print(f"[回复/local] @{printable(comment.author)} {text}", flush=True)
                        elif chat.reply(comment, text):
                            print(f"[回复已入队/{comment.platform}] @{printable(comment.author)} {text}", flush=True)

            now = time.monotonic()
            if desktop and actionable and now > action_deadline:
                actionable.clear()
                history.append({"result": "observation expired; remaining inputs skipped"})
            if actionable and operation is None and now >= next_action:
                action = actionable.popleft()
                if action["type"] == "wait":
                    next_action = now + action["duration_ms"] / 1000
                    report(action, "wait")
                elif desktop:
                    active_action = action
                    operation = desktop.submit(desktop_operation, action)
                else:
                    report(action, apply(action))
                    image, rgb = game.capture()
                    frame_at = time.monotonic()
            if media:
                media.write_rgb(rgb, " ".join(lines))
            if speak:
                speak.speak(" ".join(lines))
            now = time.monotonic()
            if not actionable and active_action is None and not inflight and now >= next_action:
                if args.ticks is not None and rounds >= args.ticks:
                    break
                if now >= next_request:
                    references = dict(recent_chat)
                    recent_chat.clear()
                    comments = [{"id": rid, "author": c.author, "text": c.text, "platform": c.platform}
                                for rid, c in references.items()]
                    exchange.put_nowait((image, {
                        "game": args.title, "goal": args.goal, "persona": args.persona,
                        "keys": keys, "history": list(history), "comments": comments,
                        "memory": memory, "mouse": mouse, "max_actions": 1
                    }, references, frame_at if desktop else now))
                    request_started = now
                    inflight = True
            if desktop and operation is None:
                operation = desktop.submit(desktop_operation, None)
            time.sleep(max(0, 1 / args.fps - (time.monotonic() - tick_started)))
        # Keep the last observation on air while the final line is spoken.
        audio_deadline = time.monotonic() + 8
        while (media and media.speaking or speak and speak.speaking) and time.monotonic() < audio_deadline:
            time.sleep(1 / args.fps)
            if media:
                media.write_rgb(rgb)
            if speak:
                speak.speak("")
    print(f"{args.title}结束，共 {rounds} 轮模型决策。", flush=True)
