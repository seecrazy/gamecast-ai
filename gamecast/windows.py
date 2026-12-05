"""Window-scoped capture and game input for an interactive Windows desktop."""

import ctypes
from ctypes import wintypes as win
from io import BytesIO
import math
from pathlib import Path
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

from .desktop_errors import DesktopFocusLost
from .media import HEIGHT, WIDTH


KEY_CODES = {
    **{key.lower(): ord(key) for key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
    **{f"f{number}": 0x6F + number for number in range(1, 13)},
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "escape": 0x1B,
    "space": 0x20, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
}
WINDOWS_KEYS = frozenset(KEY_CODES)

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_MOUSEMOVE = 0x0200
BUTTONS = {"left": (0x0201, 0x0202, 1), "right": (0x0204, 0x0205, 2)}
MAPVK_VK_TO_VSC_EX = 4
CWP_SKIPINVISIBLE_DISABLED_TRANSPARENT = 0x0007


class GUIThreadInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", win.DWORD), ("flags", win.DWORD), ("hwndActive", win.HWND),
        ("hwndFocus", win.HWND), ("hwndCapture", win.HWND), ("hwndMenuOwner", win.HWND),
        ("hwndMoveSize", win.HWND), ("hwndCaret", win.HWND), ("rcCaret", win.RECT),
    ]


class Win32:
    def __init__(self):
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.enumerator = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
        self._bind("EnumWindows", win.BOOL, self.enumerator, win.LPARAM)
        self._bind("GetForegroundWindow", win.HWND)
        self._bind("GetWindowThreadProcessId", win.DWORD, win.HWND, ctypes.POINTER(win.DWORD))
        self._bind("GetWindowTextLengthW", ctypes.c_int, win.HWND)
        self._bind("GetWindowTextW", ctypes.c_int, win.HWND, win.LPWSTR, ctypes.c_int)
        self._bind("IsWindowVisible", win.BOOL, win.HWND)
        self._bind("IsIconic", win.BOOL, win.HWND)
        self._bind("IsChild", win.BOOL, win.HWND, win.HWND)
        self._bind("SetForegroundWindow", win.BOOL, win.HWND)
        self._bind("GetClientRect", win.BOOL, win.HWND, ctypes.POINTER(win.RECT))
        self._bind("ClientToScreen", win.BOOL, win.HWND, ctypes.POINTER(win.POINT))
        self._bind("ScreenToClient", win.BOOL, win.HWND, ctypes.POINTER(win.POINT))
        self._bind("GetWindowDpiAwarenessContext", win.HANDLE, win.HWND)
        self._bind("SetThreadDpiAwarenessContext", win.HANDLE, win.HANDLE)
        self._bind("GetDpiForWindow", win.UINT, win.HWND)
        self._bind("GetGUIThreadInfo", win.BOOL, win.DWORD, ctypes.POINTER(GUIThreadInfo))
        self._bind("ChildWindowFromPointEx", win.HWND, win.HWND, win.POINT, win.UINT)
        self._bind("MapVirtualKeyW", win.UINT, win.UINT, win.UINT)
        self._bind("PostMessageW", win.BOOL, win.HWND, win.UINT, win.WPARAM, win.LPARAM)

    def _bind(self, name, result, *arguments):
        function = getattr(self.user, name)
        function.argtypes = arguments
        function.restype = result
        setattr(self, name, function)

    def windows(self):
        candidates = []

        @self.enumerator
        def gather(hwnd, unused):
            if self.IsWindowVisible(hwnd) and not self.IsIconic(hwnd):
                candidates.append(hwnd)
            return True

        if not self.EnumWindows(gather, 0):
            raise RuntimeError("无法枚举 Windows 桌面窗口。")
        return candidates

    def owner(self, hwnd):
        pid = win.DWORD()
        thread = self.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value, thread

    def title(self, hwnd):
        length = self.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(min(length, 4096) + 1)
        self.GetWindowTextW(hwnd, buffer, len(buffer))
        return buffer.value

    @contextmanager
    def dpi_context(self, hwnd):
        old = self.SetThreadDpiAwarenessContext(self.GetWindowDpiAwarenessContext(hwnd))
        if not old:
            raise RuntimeError("无法读取指定窗口的 DPI 上下文。")
        try:
            yield
        finally:
            self.SetThreadDpiAwarenessContext(old)

    def geometry(self, hwnd):
        rect = win.RECT()
        origin = win.POINT()
        with self.dpi_context(hwnd):
            if not self.GetClientRect(hwnd, ctypes.byref(rect)) or not self.ClientToScreen(hwnd, ctypes.byref(origin)):
                raise RuntimeError("无法读取 Windows 游戏窗口尺寸。")
            dpi = self.GetDpiForWindow(hwnd)
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if not dpi or not 1 <= width <= 8192 or not 1 <= height <= 8192 or width * height > 34_000_000:
            raise RuntimeError("Windows 游戏窗口尺寸不适合捕获。")
        return origin.x, origin.y, width, height, dpi

    def focused(self, hwnd, pid):
        _, thread = self.owner(hwnd)
        info = GUIThreadInfo()
        info.cbSize = ctypes.sizeof(info)
        if self.GetGUIThreadInfo(thread, ctypes.byref(info)):
            child = info.hwndFocus
            if child and self.IsChild(hwnd, child) and self.owner(child)[0] == pid:
                return child
        return hwnd

    def pointer_target(self, hwnd, pid, x, y):
        point = win.POINT(x, y)
        with self.dpi_context(hwnd):
            if not self.ClientToScreen(hwnd, ctypes.byref(point)):
                raise RuntimeError("无法定位游戏鼠标目标。")
            target = hwnd
            while True:
                local = win.POINT(point.x, point.y)
                if not self.ScreenToClient(target, ctypes.byref(local)):
                    raise RuntimeError("无法定位游戏鼠标目标。")
                child = self.ChildWindowFromPointEx(target, local, CWP_SKIPINVISIBLE_DISABLED_TRANSPARENT)
                if not child or child == target:
                    return target, local.x, local.y
                if not self.IsChild(hwnd, child) or self.owner(child)[0] != pid:
                    raise RuntimeError("游戏鼠标目标不属于绑定的进程。")
                target = child

    def post(self, hwnd, message, data, detail):
        if not self.PostMessageW(hwnd, message, data, detail):
            raise RuntimeError("Windows 拒绝向游戏窗口发送操作，请检查游戏的输入方式和权限。")


def _runtime():
    if sys.platform != "win32" or sys.getwindowsversion().build < 14393:
        raise RuntimeError("需要 Windows 10 1607 或更新版本，以及交互式桌面。")
    try:
        from PIL import Image, ImageGrab
    except ImportError as problem:
        raise RuntimeError("Windows 游戏捕获需要 Pillow：py -m pip install -r requirements-windows.txt") from problem
    from inspect import signature
    if "window" not in signature(ImageGrab.grab).parameters:
        raise RuntimeError("需要 Pillow 11.2.1 或更新版本以捕获 Windows 游戏窗口。")
    return Win32(), Image, ImageGrab


def desktop_check():
    """Perform a non-invasive desktop and dependency check."""
    api, _, _ = _runtime()
    ready = bool(api.GetForegroundWindow())
    return {"ready": ready, "capture": ready, "input": ready}


class WindowsGame:
    def __init__(self, app_path, window_title=None):
        path = Path(app_path).expanduser()
        if not path.is_absolute() or path.suffix.lower() != ".exe" or not path.is_file():
            raise ValueError("Windows 桌面游戏需要存在的 .exe 绝对路径。")
        self.path = path.resolve()
        if self.path.suffix.lower() != ".exe":
            raise ValueError("Windows 桌面目标必须解析为 .exe 文件。")
        self.title = window_title or ""
        self.lock = threading.Lock()
        self.process = None
        self.hwnd = None

    def __enter__(self):
        self.api, self.image, self.grabber = _runtime()
        if not self.api.GetForegroundWindow():
            raise RuntimeError("当前 Windows 进程无法访问交互式前台桌面。")
        self.process = subprocess.Popen([str(self.path)], cwd=self.path.parent, shell=False,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 15
        last_activation = None
        while time.monotonic() < deadline and self.process.poll() is None:
            foreground = self.api.GetForegroundWindow()
            for hwnd in self.api.windows():
                if self.api.owner(hwnd)[0] != self.process.pid:
                    continue
                if self.title and self.api.title(hwnd) != self.title:
                    continue
                if foreground == hwnd:
                    self.initial_geometry = self.api.geometry(hwnd)
                    self.hwnd = hwnd
                    return self
                if hwnd != last_activation:
                    self.api.SetForegroundWindow(hwnd)
                    last_activation = hwnd
                    break
            time.sleep(0.15)
        if self.process.poll() is not None:
            raise RuntimeError("游戏进程已退出。请选择实际游戏的 .exe，而非启动器。")
        raise RuntimeError("未找到前台游戏窗口。请检查窗口标题，并在启动后将该窗口置于前台。")

    def _bound(self):
        if not self.hwnd or self.process.poll() is not None or self.api.owner(self.hwnd)[0] != self.process.pid:
            raise RuntimeError("绑定的 Windows 游戏进程或窗口已关闭。")
        if self.api.GetForegroundWindow() != self.hwnd or self.api.IsIconic(self.hwnd):
            raise DesktopFocusLost("Windows 游戏已失去前台焦点，已暂停发送输入。")
        geometry = self.api.geometry(self.hwnd)
        if geometry != self.initial_geometry:
            raise RuntimeError("Windows 游戏窗口尺寸、位置或 DPI 已变化，请重新开始会话。")
        return geometry

    def capture(self):
        with self.lock:
            _, _, width, height, _ = self._bound()
            try:
                client = self.grabber.grab(window=self.hwnd)
            except OSError as exc:
                raise RuntimeError("Windows 游戏窗口捕获失败。") from exc
            self._bound()
            if client.size != (width, height):
                raise RuntimeError("Windows 截图尺寸与输入坐标不一致。")
            if client.getbbox() is None:
                raise RuntimeError("游戏窗口返回全黑画面，请检查窗口化模式和捕获兼容性。")
            observation = client.copy()
            observation.thumbnail((1280, 720), self.image.Resampling.LANCZOS)
            jpeg = BytesIO()
            observation.save(jpeg, format="JPEG", quality=82)
            observation.thumbnail((WIDTH, HEIGHT), self.image.Resampling.LANCZOS)
            canvas = self.image.new("RGB", (WIDTH, HEIGHT))
            canvas.paste(observation, ((WIDTH - observation.width) // 2, (HEIGHT - observation.height) // 2))
            return jpeg.getvalue(), canvas.tobytes()

    def act(self, action, x=None, y=None, duration_ms=35, button="left"):
        if type(duration_ms) is not int or not 0 <= duration_ms <= 1000:
            raise ValueError("游戏操作持续时间需在 0 至 1000 毫秒之间。")
        if action in {"click", "move"}:
            if button not in BUTTONS or not all(
                type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1 for value in (x, y)
            ):
                raise ValueError("游戏鼠标坐标或按钮无效。")
        elif action != "wait" and action not in WINDOWS_KEYS:
            raise ValueError("不支持的游戏操作。")
        with self.lock:
            _, _, width, height, _ = self._bound()
            if action == "wait":
                return True
            if action in {"click", "move"}:
                target, local_x, local_y = self.api.pointer_target(
                    self.hwnd, self.process.pid, round(x * (width - 1)), round(y * (height - 1))
                )
                offset = (local_y & 0xFFFF) << 16 | (local_x & 0xFFFF)
                self._bound()
                if action == "move":
                    self.api.post(target, WM_MOUSEMOVE, 0, offset)
                    return True
                down, up, pressed = BUTTONS[button]
                self._press(target, down, up, pressed, 0, offset, offset, duration_ms)
            else:
                code = KEY_CODES[action]
                target = self.api.focused(self.hwnd, self.process.pid)
                scan = self.api.MapVirtualKeyW(code, MAPVK_VK_TO_VSC_EX)
                detail = 1 | ((scan & 0xFF) << 16)
                if scan >> 8:
                    detail |= 1 << 24
                self._bound()
                self._press(target, WM_KEYDOWN, WM_KEYUP, code, code, detail, detail | 0xC0000000, duration_ms)
        return True

    def _press(self, hwnd, down, up, down_data, up_data, down_detail, up_detail, duration_ms):
        self.api.post(hwnd, down, down_data, down_detail)
        try:
            time.sleep(duration_ms / 1000)
        finally:
            if self.process.poll() is None and self.api.owner(hwnd)[0] == self.process.pid:
                self.api.post(hwnd, up, up_data, up_detail)

    def __exit__(self, exc_type, exc, tb):
        with self.lock:
            self.hwnd = None
            # Ending a session releases AI control and leaves the game running.
            self.process = None
