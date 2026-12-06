"""Run the vision model as the sole decision maker while media and chat tick."""
import queue
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from .chat import ChatHub
from .controls import BuiltinGame
from .desktop_errors import DesktopFocusLost
from .media import MediaOutput
from .player import PlayerError, VisionPlayer
from .session import printable


def run(args, streams, *, cancel=None, on_log=None, on_frame=None, browser_chat=None):
    cancel = cancel if cancel is not None else threading.Event()

    def log(text):
        if on_log:
            on_log(text)
        else:
            print(text, flush=True)

    player = VisionPlayer(args.backend, args.model, args.model_url,
                          api_key=args.model_key, timeout=args.model_timeout)
    history = deque(maxlen=12)
    actionable = deque()
    recent_chat = deque(maxlen=8)
    worker_stopped = threading.Event()
    exchange = queue.Queue(maxsize=1)
    results = queue.Queue(maxsize=1)
    chat_status = {}
    comment_id = rounds = failures = 0
    memory = ""
    snake = not args.app and args.game == "snake"
    snake_board = snake and getattr(args, "snake_input", "board") == "board"
    snake_events = Counter()
    highest_score = 0
    inflight = False
    paused = False
    observation_epoch = 0
    probe_at = 0.0
    speak = None
    next_action = next_request = 0.0
    request_started = action_deadline = 0.0

    def inference():
        while not worker_stopped.is_set():
            task = exchange.get()
            if task is None or worker_stopped.is_set() or cancel.is_set():
                return
            image, arguments, references, started, epoch = task
            try:
                result = player.decide(image, **arguments)
            except PlayerError as exc:
                result = exc
            results.put((result, references, started, time.monotonic(), epoch))

    with ExitStack() as stack:
        if cancel.is_set():
            return
        if args.app:
            from .desktop import desktop_target
            game_type, keys = desktop_target()
            game = stack.enter_context(game_type(args.app, window_title=args.window))
            mouse = True
        else:
            game = BuiltinGame(args.game, args.seed)
            keys, mouse = game.keys, game.mouse

        if cancel.is_set():
            return
        image, rgb = game.capture()
        frame_at = time.monotonic()
        operation = None
        active_action = None
        desktop = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="game-window")) if args.app else None

        platforms = [name for name in args.chat if browser_chat is None or name != "local"]
        chat = ChatHub(platforms, auto_reply=args.reply)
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
            media = stack.enter_context(MediaOutput(args.fps, record=args.record, targets=streams, warning=on_log))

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
            halted = cancel.is_set() or worker_stopped.is_set()
            result = apply(action) if action and not halted else None
            frame = (image, rgb) if halted else game.capture()
            return result, frame, time.monotonic()

        def report(action, result):
            nonlocal highest_score
            if snake:
                snake_events[result] += 1
                highest_score = max(highest_score, game.state.score)
            history.append({"action": action, "result": result})
            log(f"[操作] {action} → {result}")

        def stop_worker():
            worker_stopped.set()
            try:
                exchange.put_nowait(None)
            except queue.Full:
                pass

        threading.Thread(target=inference, name="vision-player", daemon=True).start()
        stack.callback(stop_worker)
        log(f"[玩家] {args.title} · {args.backend} · {args.model}")
        while not cancel.is_set():
            tick_started = time.monotonic()
            lines = []
            if operation and operation.done():
                try:
                    result, (image, rgb), frame_at = operation.result()
                except DesktopFocusLost:
                    if not paused:
                        log("[玩家] 游戏窗口失去焦点，暂停操作。回到游戏窗口后继续。")
                        observation_epoch += 1
                    paused = True
                    actionable.clear()
                    probe_at = tick_started + 0.5
                else:
                    if paused:
                        log("[玩家] 游戏窗口已回到前台，恢复操作。")
                    paused = False
                    if active_action and result is not None:
                        report(active_action, result)
                operation = active_action = None
            for platform, state in chat.statuses().items():
                if chat_status.get(platform) != state:
                    log(f"[{platform}] {printable(state)}")
                    chat_status[platform] = state
            comments = chat.poll()
            if browser_chat is not None:
                for _ in range(16):
                    try:
                        comments.append(browser_chat.get_nowait())
                    except queue.Empty:
                        break
            for comment in comments:
                comment_id += 1
                rid = str(comment_id)
                recent_chat.append((rid, comment))
                log(f"[{comment.platform}] {printable(comment.author)}：{printable(comment.text)}")

            try:
                decision, references, observed, completed, epoch = results.get_nowait()
            except queue.Empty:
                if inflight and not paused and tick_started - request_started >= args.model_timeout:
                    raise RuntimeError("视觉模型决策超时，未发送游戏输入")
            else:
                inflight = False
                next_request = time.monotonic() + args.decision_interval
                if epoch != observation_epoch or paused:
                    recent_chat.extendleft(reversed(tuple(references.items())))
                elif completed - request_started >= args.model_timeout:
                    raise RuntimeError("视觉模型决策超时，未发送游戏输入")
                elif isinstance(decision, PlayerError):
                    failures += 1
                    log(f"[模型] {decision}，本轮未发送操作。")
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
                        log("[玩家] 观察已过期，本轮操作已跳过。")
                    if decision.commentary:
                        text = printable(decision.commentary)
                        log(f"[解说] {text}")
                        lines.append(text)
                    for reply in decision.replies:
                        comment = references.get(reply["id"])
                        if comment is None:
                            continue
                        text = printable(reply["text"])
                        if comment.platform == "local":
                            log(f"[回复/local] @{printable(comment.author)} {text}")
                        elif chat.reply(comment, text):
                            log(f"[回复已入队/{comment.platform}] @{printable(comment.author)} {text}")

            now = time.monotonic()
            if desktop and actionable and now > action_deadline:
                actionable.clear()
                history.append({"result": "observation expired; remaining inputs skipped"})
            if actionable and operation is None and now >= next_action and not cancel.is_set():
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
            if on_frame:
                on_frame(image)
            if media:
                media.write_rgb(rgb, " ".join(lines))
            if speak:
                speak.speak(" ".join(lines))
            now = time.monotonic()
            if not paused and not actionable and active_action is None and not inflight and now >= next_action:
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
                        "memory": memory, "mouse": mouse, "max_actions": 1,
                        "observation": game.observation() if snake_board else None, "key_turn": snake,
                    }, references, frame_at if desktop else now, observation_epoch))
                    request_started = now
                    inflight = True
            if desktop and operation is None and now >= probe_at and not cancel.is_set():
                operation = desktop.submit(desktop_operation, None)
            cancel.wait(max(0, 1 / args.fps - (time.monotonic() - tick_started)))
        # Keep the last observation on air while the final line is spoken.
        audio_deadline = time.monotonic() + 8
        while (media and media.speaking or speak and speak.speaking) and time.monotonic() < audio_deadline:
            if cancel.wait(1 / args.fps):
                break
            if media:
                media.write_rgb(rgb)
            if speak:
                speak.speak("")
    if snake:
        food = snake_events["eat"] + snake_events["win"]
        collisions = snake_events["wall_collision"] + snake_events["body_collision"]
        log(f"[成绩] 吃食 {food}，最高分 {highest_score}，碰撞 {collisions}，重开 {snake_events['restart']}。")
    log(f"{args.title}结束，共 {rounds} 轮模型决策。")
