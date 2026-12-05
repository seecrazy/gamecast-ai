"""macOS foreground game-window capture and directed input."""
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .desktop_errors import DesktopFocusLost


DESKTOP_KEYS = frozenset(
    list("abcdefghijklmnopqrstuvwxyz0123456789")
    + ["up", "down", "left", "right", "space", "enter", "tab", "backspace", "escape"]
    + [f"f{i}" for i in range(1, 13)]
)


def desktop_helper():
    if platform.system() != "Darwin" or int(platform.mac_ver()[0].split(".")[0]) < 14:
        raise RuntimeError("桌面游戏适配需要 macOS 14 或更新版本。")
    source = Path(__file__).with_name("native") / "Desktop.swift"
    arch = platform.machine()
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    cache = Path.home() / "Library" / "Caches" / "GameCastAI" / (digest + "-" + arch)
    target = cache / "GameCastDesktop"
    if target.is_file():
        return target
    compiler = shutil.which("swiftc")
    if compiler is None:
        raise RuntimeError("编译桌面适配器需要 Apple Command Line Tools。")
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        binary = Path(tmp) / target.name
        try:
            result = subprocess.run([compiler, "-target", f"{arch}-apple-macosx14.0",
                                     "-O", "-parse-as-library", str(source), "-o", str(binary)],
                                    capture_output=True, timeout=180)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("编译 macOS 游戏适配器超时。") from error
        if result.returncode:
            detail = result.stderr.decode(errors="replace")[-1200:]
            raise RuntimeError("编译游戏适配器失败，请检查 Xcode 或 Command Line Tools。\n" + detail)
        os.replace(binary, target)
    return target


class DesktopGame:
    def __init__(self, app_path, window_title=None):
        path = Path(app_path).expanduser().resolve()
        if path.suffix.lower() != ".app" or not (path / "Contents/Info.plist").is_file():
            raise ValueError("桌面游戏需要本机有效的 .app 包路径。")
        self.path = path
        self.title = window_title or ""
        self.helper = None
        self.identity = None
        self.workspace = None
        self.lock = threading.Lock()

    def _call(self, command, *args, timeout=10):
        with subprocess.Popen([str(self.helper), command, str(self.path), *args],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True) as proc:
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except (KeyboardInterrupt, subprocess.TimeoutExpired) as exc:
                proc.terminate()
                try:
                    proc.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                if isinstance(exc, KeyboardInterrupt):
                    raise
                raise RuntimeError("macOS 游戏窗口操作超时。") from exc
        if proc.returncode:
            message = stderr.decode(errors="replace").strip() or "macOS 游戏窗口操作失败。"
            if "隐私与安全性" in message:
                message += f" 宿主终端或桌面助手路径：{self.helper}"
            if "失去前台焦点" in message:
                raise DesktopFocusLost(message)
            raise RuntimeError(message)
        return stdout

    def __enter__(self):
        self.helper = desktop_helper()
        identity = json.loads(self._call("launch", self.title, timeout=45))
        self.workspace = tempfile.TemporaryDirectory(prefix="gamecast-window-")
        self.identity = [str(identity[k]) for k in ("pid", "date", "window", "geometry")]
        return self

    def capture(self):
        with self.lock:
            if self.identity is None:
                raise RuntimeError("尚未绑定游戏窗口。")
            self._call("capture", *self.identity, self.workspace.name)
            folder = Path(self.workspace.name)
            jpeg = (folder / "frame.jpg").read_bytes()
            rgb = (folder / "frame.rgb").read_bytes()
            if len(rgb) != 640 * 360 * 3 or not jpeg.startswith(b"\xff\xd8"):
                raise RuntimeError("游戏窗口返回了无效画面。")
            return jpeg, rgb

    def act(self, action, x=None, y=None, duration_ms=35, button="left"):
        if type(duration_ms) is not int or not 0 <= duration_ms <= 1000:
            raise ValueError("游戏操作持续时间需在 0 至 1000 毫秒之间。")
        args = [action, str(duration_ms)]
        if action in {"move", "click"}:
            if button not in {"left", "right"}:
                raise ValueError("鼠标按钮需为 left 或 right。")
            if not all(type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1 for v in (x, y)):
                raise ValueError("鼠标坐标需为 0 至 1 之间的数值。")
            args.extend([str(x), str(y), button])
        elif action != "wait" and action not in DESKTOP_KEYS:
            raise ValueError("不支持的游戏操作。")
        with self.lock:
            if self.identity is None:
                raise RuntimeError("尚未绑定游戏窗口。")
            self._call("act", *self.identity, *args)
        return True

    def __exit__(self, exc_type, exc, tb):
        with self.lock:
            self.identity = None
            if self.workspace:
                self.workspace.cleanup()


def desktop_target():
    """Select the desktop backend only when a desktop game is requested."""
    system = platform.system()
    if system == "Windows":
        from .windows import WindowsGame, WINDOWS_KEYS
        return WindowsGame, WINDOWS_KEYS
    if system == "Darwin":
        return DesktopGame, DESKTOP_KEYS
    raise RuntimeError("桌面游戏当前支持 Windows 和 macOS")


def desktop_status():
    system = platform.system()
    if system == "Windows":
        from .windows import desktop_check
        return desktop_check()
    if system == "Darwin":
        helper = desktop_helper()
        status = json.loads(subprocess.check_output([str(helper), "check"], timeout=10))
        return {"ready": all(status.values()), "助手": str(helper), "屏幕录制": status["capture"],
                "辅助功能": status["input"]}
    return {"ready": False, "桌面适配": "当前支持 Windows 和 macOS"}
