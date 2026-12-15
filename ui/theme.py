#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrafficAudit V2.1 主题引擎：语义色板、系统深浅色感知、三态持久化与 350ms 交叉淡变。

主面板与桌面浮窗共用本模块：
  - 主面板通过 ThemeManager.theme_changed 重绘 QSS / 标题栏 / 图表；
  - 浮窗通过 lerp_color 对色板做 350ms 线性插值，拒绝硬切；
  - 三态 'auto' / 'light' / 'dark' 持久化在 app_settings('theme_mode')，
    1.5s 轮询保证跨进程（浮窗 ↔ 主面板）快速感知。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QWidget

import db
from constants import DB_PATH

# --------------------------------------------------------------------------
# 语义色板（主面板 QSS 与浮窗自绘共用同一套 key）
# --------------------------------------------------------------------------
LIGHT_PALETTE: dict[str, str] = {
    "canvas": "#F5F7FA",
    "card": "#FFFFFF",
    "subtle_bg": "#F8FAFC",
    "border": "#E5E9F0",
    "border_strong": "#CBD5E1",
    "text": "#0F172A",
    "text_secondary": "#475569",
    "text_muted": "#64748B",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_pressed": "#1E40AF",
    "green": "#10B981",
    "danger": "#EF4444",
    "hover_bg": "#F1F5F9",
    "table_alt": "#F8FAFC",
    "grid": "#E2E8F0",
    "badge_run_bg": "#DCFCE7",
    "badge_run_fg": "#15803D",
    "badge_stop_bg": "#F1F5F9",
    "badge_stop_fg": "#475569",
    "badge_err_bg": "#FEF3C7",
    "badge_err_fg": "#B45309",
    "info_bg": "#EFF6FF",
    "info_border": "#BFDBFE",
    "btn_secondary_bg": "#ECFDF5",
    "btn_secondary_fg": "#047857",
    "btn_secondary_border": "#A7F3D0",
    "toggle_off": "#CBD5E1",
    "knob": "#FFFFFF",
}

DARK_PALETTE: dict[str, str] = {
    "canvas": "#0F172A",
    "card": "#1E293B",
    "subtle_bg": "#162033",
    "border": "#334155",
    "border_strong": "#475569",
    "text": "#F1F5F9",
    "text_secondary": "#CBD5E1",
    "text_muted": "#94A3B8",
    "primary": "#3B82F6",
    "primary_hover": "#60A5FA",
    "primary_pressed": "#2563EB",
    "green": "#34D399",
    "danger": "#F87171",
    "hover_bg": "#273549",
    "table_alt": "#192438",
    "grid": "#334155",
    "badge_run_bg": "#064E3B",
    "badge_run_fg": "#6EE7B7",
    "badge_stop_bg": "#334155",
    "badge_stop_fg": "#CBD5E1",
    "badge_err_bg": "#78350F",
    "badge_err_fg": "#FCD34D",
    "info_bg": "#172554",
    "info_border": "#1E40AF",
    "btn_secondary_bg": "#064E3B",
    "btn_secondary_fg": "#6EE7B7",
    "btn_secondary_border": "#065F46",
    "toggle_off": "#475569",
    "knob": "#F8FAFC",
}

_VALID_MODES = ("auto", "light", "dark")
_POLL_INTERVAL_MS = 1500
_CROSSFADE_MS = 350


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------
def detect_system_dark() -> bool:
    """优先读 Windows 注册表 AppsUseLightTheme（0 深色 / 1 浅色），回退 Qt scheme。"""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(value) == 0
        except Exception:
            pass

    app = QApplication.instance()
    if app is not None:
        try:
            hints = app.styleHints()
            if hints is not None and hasattr(Qt, "ColorScheme"):
                return hints.colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            pass
    return False


def apply_windows_titlebar_theme(widget: QWidget, dark: bool) -> None:
    """让 Windows 系统标题栏跟随深浅色（DWMWA_USE_IMMERSIVE_DARK_MODE）。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        if not hwnd:
            return
        value = ctypes.c_int(1 if dark else 0)
        dwmapi = ctypes.windll.dwmapi
        # Win10 1903+ 用 20；旧版本兼容 19。
        for attr in (20, 19):
            try:
                result = dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
                )
            except Exception:
                continue
            if result == 0:
                break
    except Exception:
        # 无窗口 / offscreen / 非 Windows 环境下静默忽略。
        pass


def lerp_color(c1: str | QColor, c2: str | QColor, t: float) -> QColor:
    """在两色间线性插值，供浮窗 350ms 色板渐变使用。"""
    a = QColor(c1) if isinstance(c1, str) else QColor(c1)
    b = QColor(c2) if isinstance(c2, str) else QColor(c2)
    if not a.isValid():
        a = QColor("#FFFFFF")
    if not b.isValid():
        b = QColor(a)
    t = max(0.0, min(1.0, float(t)))
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * t,
        a.greenF() + (b.greenF() - a.greenF()) * t,
        a.blueF() + (b.blueF() - a.blueF()) * t,
        a.alphaF() + (b.alphaF() - a.alphaF()) * t,
    )


class ThemeCrossFadeOverlay(QWidget):
    """抓取旧主题整窗画面，覆盖在主窗口顶层，350ms 淡出后 deleteLater。

    用法（先抓取、再换肤、最后淡出）：
        overlay = ThemeCrossFadeOverlay(main_window)
        ... 应用新 QSS / 标题栏 / 图表主题 ...
        overlay.start()
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._snapshot: QPixmap = parent.grab()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(parent.rect())

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)

        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(_CROSSFADE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.finished.connect(self._on_finished)

        self.show()
        self.raise_()

    def paintEvent(self, event) -> None:  # noqa: N802
        from PySide6.QtGui import QPainter

        painter = QPainter(self)
        painter.drawPixmap(self.rect(), self._snapshot)
        painter.end()

    def start(self) -> None:
        """启动 350ms 淡出；重复调用安全。"""
        if self._anim.state() != QPropertyAnimation.State.Running:
            self._anim.start()

    def _on_finished(self) -> None:
        parent = self.parentWidget()
        if parent is not None and getattr(parent, "_theme_overlay", None) is self:
            parent._theme_overlay = None  # type: ignore[attr-defined]
        self.deleteLater()


class ThemeManager(QObject):
    """白天/黑夜/跟随系统三态主题管理器（跨进程轮询 + 信号通知）。"""

    theme_changed = Signal(str, dict)  # effective 'light'|'dark', palette dict

    def __init__(self, db_path: str = DB_PATH, parent=None) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self._mode = self._load_mode()
        self._effective = self._resolve_effective(self._mode)
        self._palette = dict(DARK_PALETTE if self._effective == "dark" else LIGHT_PALETTE)
        self._last_system_dark = detect_system_dark()

        app = QApplication.instance()
        if app is not None:
            try:
                app.styleHints().colorSchemeChanged.connect(self._on_system_scheme_changed)
            except Exception:
                pass

        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_INTERVAL_MS)
        self._timer.timeout.connect(self.check_now)
        self._timer.start()

    # ------------------------------------------------------------------
    def _load_mode(self) -> str:
        try:
            mode = db.get_setting("theme_mode", "auto", db_path=self.db_path)
        except Exception:
            mode = "auto"
        return mode if mode in _VALID_MODES else "auto"

    @staticmethod
    def _resolve_effective(mode: str) -> str:
        if mode == "auto":
            return "dark" if detect_system_dark() else "light"
        return mode

    def _on_system_scheme_changed(self, *_args) -> None:
        self.check_now()

    def check_now(self, force: bool = False) -> None:
        """轮询系统深浅色与持久化模式；变化时更新并发出 theme_changed。"""
        mode = self._load_mode()
        effective = self._resolve_effective(mode)
        if (
            not force
            and mode == self._mode
            and effective == self._effective
            and (mode != "auto" or detect_system_dark() == self._last_system_dark)
        ):
            return

        self._last_system_dark = detect_system_dark()
        self._mode = mode
        self._effective = effective
        self._palette = dict(DARK_PALETTE if effective == "dark" else LIGHT_PALETTE)
        self.theme_changed.emit(effective, dict(self._palette))

    # ------------------------------------------------------------------
    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, value: str) -> None:
        self.set_mode(value)

    @property
    def effective_theme(self) -> str:
        return self._effective

    @property
    def palette(self) -> dict[str, str]:
        return self._palette

    def set_mode(self, mode: str) -> None:
        if mode not in _VALID_MODES:
            return
        if mode != self._mode:
            self._mode = mode
            try:
                db.set_setting("theme_mode", mode, db_path=self.db_path)
            except Exception:
                pass
        self.check_now(force=True)

    def cycle_mode(self) -> str:
        """按 auto -> light -> dark -> auto 循环，返回新模式。"""
        index = _VALID_MODES.index(self._mode) if self._mode in _VALID_MODES else 0
        next_mode = _VALID_MODES[(index + 1) % len(_VALID_MODES)]
        self.set_mode(next_mode)
        return next_mode
