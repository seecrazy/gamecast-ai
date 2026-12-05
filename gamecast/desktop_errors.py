"""Recoverable states shared by desktop targets."""


class DesktopFocusLost(RuntimeError):
    """The game should be left untouched until its window returns to the foreground."""
