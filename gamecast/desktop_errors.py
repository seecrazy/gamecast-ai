"""Errors used by host platform game-window adapters."""


class DesktopFocusLost(RuntimeError):
    """The bound window remains open but cannot currently accept game input."""
