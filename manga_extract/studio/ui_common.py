"""Small constants shared by the studio widgets."""

from __future__ import annotations

from .project import (
    STATUS_PENDING,
    STATUS_RECOGNIZED,
    STATUS_REVIEWED,
    STATUS_TRANSLATED,
)

# Transient states while a page waits in the recognition queue / is being read.
STATUS_QUEUED = "queued"
STATUS_BUSY = "busy"

STATUS_LABELS = {
    STATUS_PENDING: "未识别",
    STATUS_QUEUED: "排队中",
    STATUS_BUSY: "识别中…",
    STATUS_RECOGNIZED: "已识别",
    STATUS_TRANSLATED: "已翻译",
    STATUS_REVIEWED: "已校对",
}

STATUS_COLORS = {
    STATUS_PENDING: "#8a8a8a",
    STATUS_QUEUED: "#6b7a90",
    STATUS_BUSY: "#f7630c",
    STATUS_RECOGNIZED: "#0078d4",
    STATUS_TRANSLATED: "#8764b8",
    STATUS_REVIEWED: "#107c10",
}

# Window background of the Fluent look (light / dark).
BG_LIGHT = "#f3f3f3"
BG_DARK = "#202020"

DEFAULT_ACCENT = "#0078d4"


def system_accent(default: str = DEFAULT_ACCENT) -> str:
    """The user's Windows accent colour as ``#rrggbb`` (``default`` elsewhere)."""
    import sys

    if sys.platform != "win32":
        return default
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as key:
            value, _kind = winreg.QueryValueEx(key, "AccentColorMenu")
    except OSError:
        return default
    # Stored as 0xAABBGGRR.
    red, green, blue = value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF
    return f"#{red:02x}{green:02x}{blue:02x}"


def apply_titlebar_theme(widget, dark: bool) -> None:
    """让 Windows 原生标题栏跟随深色/浅色主题（Win10 2004+ / Win11）。"""
    import ctypes
    import sys

    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def apply_dialog_theme(dialog, dark: bool | None = None,
                       card_name: str = "dialogCard") -> None:
    """统一子弹窗的背景、文字、卡片边框与原生标题栏主题。"""
    from qfluentwidgets import isDarkTheme

    is_dark = isDarkTheme() if dark is None else dark
    bg = BG_DARK if is_dark else BG_LIGHT
    card = "#2b2b2b" if is_dark else "#ffffff"
    border = "rgba(255,255,255,0.10)" if is_dark else "rgba(0,0,0,0.10)"
    fg = "#f3f3f3" if is_dark else "#1f2937"
    sub_fg = "#cbd5e1" if is_dark else "#475569"
    cls_name = dialog.metaObject().className()
    dialog.setStyleSheet(
        f"{cls_name}, QDialog {{ background: {bg}; color: {fg}; }}"
        f"#{card_name} {{ background: {card}; border: 1px solid {border}; border-radius: 8px; }}"
        f"#{card_name} QLabel {{ color: {sub_fg}; background: transparent; }}"
        f"QLabel {{ color: {fg}; background: transparent; }}"
    )
    apply_titlebar_theme(dialog, is_dark)
