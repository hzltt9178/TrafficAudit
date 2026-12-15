#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TrafficAudit 桌面极简常驻浮窗。

特性：
  - 随后台采样服务同生共死：后台启动时渐显出现，后台停止或失联时渐隐退出。
  - 打开完整主面板时自动 300ms 渐隐避让；关闭/最小化主面板后自动 300ms 渐显回归。
  - 极简双主题蓝核心指标：状态绿点 + TrafficAudit + 主题蓝总用量 + 主题蓝已统计小时数（无右键菜单）。
  - 鼠标左键拖动（松手靠近屏幕边缘 24px 自动轻柔贴边吸附并记忆位置）；左键单击打开/唤起主面板。
  - 跟随系统或用户三态主题设置，切换时 350ms 色板线性插值平滑渐变，拒绝硬切。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

from autostart import get_clean_subprocess_env, get_launch_command
from constants import (
    APP_NAME,
    BASE_DIR,
    DB_PATH,
    FLOAT_IPC_PORT,
    GB,
    IPC_HOST,
    MB,
    PANEL_LOCAL_SERVER_NAME,
)
import daemon
import db
from .theme import DARK_PALETTE, LIGHT_PALETTE, ThemeManager, lerp_color

SHADOW_PAD = 10
CARD_W = 212
CARD_H = 58
SNAP_THRESHOLD = 24
EDGE_MARGIN = 8
FADE_DURATION_MS = 300
THEME_DURATION_MS = 350
TARGET_OPACITY = 0.96


class _ExclusiveFloatServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


class FloatingTrafficWidget(QWidget):
    """桌面迷你悬浮卡片。"""

    _sig_show = Signal()
    _sig_hide = Signal()
    _sig_quit = Signal()
    _sig_theme_refresh = Signal()
    _sig_health_checked = Signal(object)

    def __init__(
        self,
        db_path: str = DB_PATH,
        start_hidden: bool = False,
        enable_ipc: bool = True,
    ) -> None:
        super().__init__(None)
        self.db_path = db_path
        self._start_hidden = start_hidden
        self._quitting = False
        self._hovering = False
        self._dragging = False
        self._press_global = QPoint()
        self._drag_offset = QPoint()
        self._usage_text = "0.0 MB"
        self._hours_text = "已统计 0 小时"
        self._last_open_ts = 0.0
        self._httpd: _ExclusiveFloatServer | None = None

        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("单击打开 TrafficAudit 控制面板 · 按住拖动位置")
        self.setFixedSize(CARD_W + SHADOW_PAD * 2, CARD_H + SHADOW_PAD * 2)

        # 主题管理与 350ms 色板平滑插值
        self._theme = ThemeManager(db_path=self.db_path, parent=self)
        self._is_dark = self._theme.effective_theme == "dark"
        self._palette_from = dict(DARK_PALETTE if self._is_dark else LIGHT_PALETTE)
        self._palette_to = dict(self._palette_from)
        self._palette_cur = dict(self._palette_from)
        self._theme_anim = QVariantAnimation(self)
        self._theme_anim.setDuration(THEME_DURATION_MS)
        self._theme_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._theme_anim.valueChanged.connect(self._on_theme_step)
        self._theme.theme_changed.connect(self._on_theme_changed)

        # 300ms 渐显/渐隐动画
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(FADE_DURATION_MS)
        self._fade_anim.finished.connect(self._on_fade_finished)
        self._fade_action: str = ""  # "hide" | "quit" | ""

        # 吸附滑动微动画
        self._snap_anim = QPropertyAnimation(self, b"pos", self)
        self._snap_anim.setDuration(140)
        self._snap_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        # 线程安全 IPC 信号绑定
        self._sig_show.connect(self.fade_show)
        self._sig_hide.connect(self.fade_hide)
        self._sig_quit.connect(self.fade_quit)
        self._sig_theme_refresh.connect(self._force_theme_check)
        self._sig_health_checked.connect(self._handle_health_result)

        self._restore_position()
        self.refresh_data()

        if enable_ipc:
            self._start_ipc_server()

        # 数据每 15 秒刷新一次
        self._data_timer = QTimer(self)
        self._data_timer.setInterval(15_000)
        self._data_timer.timeout.connect(self.refresh_data)
        self._data_timer.start()

        # 后台存活与面板避让状态每 2.5 秒校验一次（异步线程不卡界面）
        self._health_inflight = False
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(2_500)
        self._health_timer.timeout.connect(self._poll_daemon_health)
        if enable_ipc:
            self._health_timer.start()

        self.setWindowOpacity(0.0)
        if not self._start_hidden:
            QTimer.singleShot(30, self.fade_show)

    # ------------------------------------------------------------------
    # IPC 服务（单实例锁 + 接收 /show /hide /quit /theme_changed）
    # ------------------------------------------------------------------
    def _start_ipc_server(self) -> None:
        widget = self

        class FloatIPCHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _ok(self, data: dict[str, Any]) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path == "/health":
                    self._ok({"ok": True, "visible": widget.isVisible()})
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self) -> None:
                if self.path == "/show":
                    widget._sig_show.emit()
                    self._ok({"ok": True})
                elif self.path == "/hide":
                    widget._sig_hide.emit()
                    self._ok({"ok": True})
                elif self.path == "/quit":
                    widget._sig_quit.emit()
                    self._ok({"ok": True})
                elif self.path == "/theme_changed":
                    widget._sig_theme_refresh.emit()
                    self._ok({"ok": True})
                else:
                    self.send_response(404)
                    self.end_headers()

        try:
            self._httpd = _ExclusiveFloatServer((IPC_HOST, FLOAT_IPC_PORT), FloatIPCHandler)
            threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        except OSError:
            # 已有浮窗实例在运行，静默退出
            QTimer.singleShot(0, lambda: QApplication.quit())

    def _poll_daemon_health(self) -> None:
        if self._quitting or self._health_inflight:
            return
        self._health_inflight = True

        def _worker() -> None:
            health = daemon.ipc_health(timeout=0.8)
            self._sig_health_checked.emit(health)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_health_result(self, health: object) -> None:
        self._health_inflight = False
        if self._quitting:
            return
        if not isinstance(health, dict) or not health.get("ok"):
            self.fade_quit()
            return
        panel_visible = bool(health.get("panel_visible", False))
        if panel_visible and self.isVisible() and self._fade_action != "hide":
            self.fade_hide()
        elif not panel_visible and not self.isVisible() and self._fade_action != "quit":
            self.fade_show()

    # ------------------------------------------------------------------
    # 数据刷新
    # ------------------------------------------------------------------
    def refresh_data(self) -> None:
        try:
            session = db.get_active_session(self.db_path) or db.get_latest_session(self.db_path)
            if not session:
                self._usage_text = "0.0 MB"
                self._hours_text = "已统计 0 小时"
                self.update()
                return
            sid = int(session["id"])
            summary = db.get_session_summary(sid, self.db_path) or {}
            total = int(summary.get("total_bytes", 0))
            if total < GB:
                self._usage_text = f"{total / MB:.1f} MB"
            else:
                self._usage_text = f"{total / GB:.2f} GB"

            start_dt = db._parse_dt(session["start_time"])
            ref_dt = (
                db._parse_dt(session["end_time"])
                if session.get("status") == "closed" and session.get("end_time")
                else datetime.now()
            )
            hours = max(0, int((ref_dt - start_dt).total_seconds() // 3600))
            self._hours_text = f"已统计 {hours} 小时"
        except Exception:
            pass
        self.update()

    # ------------------------------------------------------------------
    # 350ms 昼夜主题平滑插值
    # ------------------------------------------------------------------
    def _force_theme_check(self) -> None:
        if hasattr(self._theme, "check_now"):
            self._theme.check_now()
        elif hasattr(self._theme, "_poll"):
            self._theme._poll()

    def _on_theme_changed(self, effective: str, palette: dict[str, str]) -> None:
        self._is_dark = effective == "dark"
        self._palette_from = dict(self._palette_cur)
        self._palette_to = dict(palette)
        self._theme_anim.stop()
        self._theme_anim.setStartValue(0.0)
        self._theme_anim.setEndValue(1.0)
        self._theme_anim.start()

    def _on_theme_step(self, value: Any) -> None:
        t = float(value)
        blended: dict[str, str] = {}
        for k in ("card", "border", "border_strong", "text", "text_muted", "primary", "green"):
            c1 = self._palette_from.get(k, "#FFFFFF")
            c2 = self._palette_to.get(k, c1)
            blended[k] = lerp_color(c1, c2, t).name()
        self._palette_cur.update(blended)
        self.update()

    # ------------------------------------------------------------------
    # 300ms 渐显 / 渐隐动画
    # ------------------------------------------------------------------
    def fade_show(self) -> None:
        if self._quitting:
            return
        self.refresh_data()
        self._fade_action = ""
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
        self._fade_anim.stop()
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(TARGET_OPACITY)
        self._fade_anim.start()

    def fade_hide(self) -> None:
        if self._quitting or not self.isVisible():
            return
        self._fade_action = "hide"
        self._fade_anim.stop()
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def fade_quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._data_timer.stop()
        self._health_timer.stop()
        if not self.isVisible() or self.windowOpacity() <= 0.02:
            self._shutdown_and_quit()
            return
        self._fade_action = "quit"
        self._fade_anim.stop()
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _on_fade_finished(self) -> None:
        action = self._fade_action
        self._fade_action = ""
        if action == "hide":
            self.hide()
        elif action == "quit":
            self._shutdown_and_quit()

    def _shutdown_and_quit(self) -> None:
        try:
            if self._httpd is not None:
                threading.Thread(target=self._httpd.shutdown, daemon=True).start()
        except Exception:
            pass
        self.hide()
        QApplication.quit()

    # ------------------------------------------------------------------
    # 位置记忆与屏幕边缘吸附
    # ------------------------------------------------------------------
    def _screen_available(self) -> QRect:
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)

    def _clamp_pos(self, pos: QPoint) -> QPoint:
        avail = self._screen_available()
        min_x = avail.left() - SHADOW_PAD + EDGE_MARGIN
        max_x = avail.right() - CARD_W - SHADOW_PAD - EDGE_MARGIN
        min_y = avail.top() - SHADOW_PAD + EDGE_MARGIN
        max_y = avail.bottom() - CARD_H - SHADOW_PAD - EDGE_MARGIN
        x = max(min_x, min(max_x, pos.x()))
        y = max(min_y, min(max_y, pos.y()))
        return QPoint(x, y)

    def _restore_position(self) -> None:
        saved = db.get_setting("float_pos", "", db_path=self.db_path)
        if saved and "," in saved:
            try:
                xs, ys = saved.split(",", 1)
                self.move(self._clamp_pos(QPoint(int(xs), int(ys))))
                return
            except ValueError:
                pass
        avail = self._screen_available()
        x = avail.right() - CARD_W - SHADOW_PAD - 18
        y = avail.bottom() - CARD_H - SHADOW_PAD - 18
        self.move(QPoint(x, y))

    def _snap_to_edges_and_save(self) -> None:
        avail = self._screen_available()
        cur = self._clamp_pos(self.pos())
        card_left = cur.x() + SHADOW_PAD
        card_right = card_left + CARD_W
        card_top = cur.y() + SHADOW_PAD
        card_bottom = card_top + CARD_H

        target_x = cur.x()
        target_y = cur.y()

        if abs(card_left - avail.left()) <= SNAP_THRESHOLD + EDGE_MARGIN:
            target_x = avail.left() - SHADOW_PAD + EDGE_MARGIN
        elif abs(avail.right() - card_right) <= SNAP_THRESHOLD + EDGE_MARGIN:
            target_x = avail.right() - CARD_W - SHADOW_PAD - EDGE_MARGIN

        if abs(card_top - avail.top()) <= SNAP_THRESHOLD + EDGE_MARGIN:
            target_y = avail.top() - SHADOW_PAD + EDGE_MARGIN
        elif abs(avail.bottom() - card_bottom) <= SNAP_THRESHOLD + EDGE_MARGIN:
            target_y = avail.bottom() - CARD_H - SHADOW_PAD - EDGE_MARGIN

        target = QPoint(target_x, target_y)
        db.set_setting("float_pos", f"{target.x()},{target.y()}", db_path=self.db_path)
        if target != self.pos():
            self._snap_anim.stop()
            self._snap_anim.setStartValue(self.pos())
            self._snap_anim.setEndValue(target)
            self._snap_anim.start()

    # ------------------------------------------------------------------
    # 鼠标交互（无右键菜单，仅左键拖动 + 单击打开完整面板）
    # ------------------------------------------------------------------
    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovering = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovering = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = self._press_global - self.pos()
            self._dragging = False
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if event.buttons() & Qt.MouseButton.LeftButton:
            gp = event.globalPosition().toPoint()
            if not self._dragging and (gp - self._press_global).manhattanLength() > 5:
                self._dragging = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging:
                self.move(self._clamp_pos(gp - self._drag_offset))
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            if self._dragging:
                self._dragging = False
                self._snap_to_edges_and_save()
            else:
                self._open_main_panel()
            event.accept()

    def _open_main_panel(self) -> None:
        """单击浮窗：优先直连唤起已有主面板，否则带 1.5s 防连点保护启动单个主面板。"""
        now = time.monotonic()
        if now - self._last_open_ts < 1.5:
            return
        self._last_open_ts = now

        # 若已有主面板在运行，直接发信号置顶激活，不拉起新进程
        try:
            from PySide6.QtNetwork import QLocalSocket

            sock = QLocalSocket()
            sock.connectToServer(PANEL_LOCAL_SERVER_NAME)
            if sock.waitForConnected(150):
                sock.write(b"ACTIVATE")
                sock.flush()
                sock.waitForBytesWritten(150)
                sock.disconnectFromServer()
                return
        except Exception:
            pass

        cmd = get_launch_command()
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.Popen(
                cmd,
                cwd=BASE_DIR,
                env=get_clean_subprocess_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=creation_flags,
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 自绘圆角浮窗（与主面板昼夜主题完全一致）
    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        card_rect = QRectF(SHADOW_PAD, SHADOW_PAD, CARD_W, CARD_H)
        radius = 12.0

        # 柔和多层外阴影
        shadow_base = QColor(0, 0, 0)
        for step, alpha in ((5, 10), (3, 16), (1.5, 24)):
            srect = card_rect.adjusted(-step, -step + 1.5, step, step + 2.5)
            path = QPainterPath()
            path.addRoundedRect(srect, radius + step * 0.5, radius + step * 0.5)
            shadow_base.setAlpha(alpha if not self._is_dark else int(alpha * 1.4))
            painter.fillPath(path, shadow_base)

        # 卡片底色与边框
        bg_color = QColor(self._palette_cur.get("card", "#FFFFFF"))
        border_key = "primary" if self._hovering else "border"
        border_color = QColor(self._palette_cur.get(border_key, "#E5E9F0"))
        if self._hovering:
            border_color.setAlpha(185)

        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, radius, radius)
        painter.fillPath(card_path, bg_color)
        painter.setPen(QPen(border_color, 1.25))
        painter.drawPath(card_path)

        # 第 1 行：状态绿点 + 加粗 TrafficAudit
        dot_color = QColor(self._palette_cur.get("green", "#10B981"))
        dot_center = QPointF(card_rect.left() + 17.0, card_rect.top() + 18.0)
        glow = QColor(dot_color)
        glow.setAlpha(60)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(dot_center, 6.2, 6.2)
        painter.setBrush(dot_color)
        painter.drawEllipse(dot_center, 3.6, 3.6)

        title_font = QFont("Microsoft YaHei UI", 9, QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor(self._palette_cur.get("text", "#0F172A")))
        painter.drawText(
            QRectF(card_rect.left() + 28.0, card_rect.top() + 8.0, CARD_W - 40.0, 20.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            APP_NAME,
        )

        # 第 2 行：左侧主题蓝总用量 · 右侧主题蓝已统计小时数
        primary = QColor(self._palette_cur.get("primary", "#2563EB"))
        painter.setPen(primary)

        usage_font = QFont("Microsoft YaHei UI", 11, QFont.Weight.Bold)
        painter.setFont(usage_font)
        painter.drawText(
            QRectF(card_rect.left() + 13.0, card_rect.top() + 29.0, CARD_W * 0.52, 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._usage_text,
        )

        hours_font = QFont("Microsoft YaHei UI", 9, QFont.Weight.Bold)
        painter.setFont(hours_font)
        painter.drawText(
            QRectF(card_rect.left() + CARD_W * 0.48, card_rect.top() + 30.0, CARD_W * 0.52 - 13.0, 21.0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            self._hours_text,
        )

        painter.end()


def run_float_window(start_hidden: bool = False, db_path: str = DB_PATH) -> int:
    db.init_db(db_path)
    app = QApplication([])
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    widget = FloatingTrafficWidget(db_path=db_path, start_hidden=start_hidden, enable_ipc=True)
    # 保持引用防止被 GC
    app._float_widget = widget  # type: ignore[attr-defined]
    return app.exec()
