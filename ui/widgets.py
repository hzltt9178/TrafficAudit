#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""控制面板通用控件：平滑切换开关、卡片容器、可点击标签与导出结果弹窗。"""

from __future__ import annotations

import os

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    Qt,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QLabel,
    QMessageBox,
)

from .styles import CARD, TECH_BLUE


class CardFrame(QFrame):
    """带统一浅色圆角样式的卡片容器。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)


class ClickableLabel(QLabel):
    """可点击的状态徽章（后台异常时用于一键恢复）。"""

    clicked = Signal()

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ToggleSwitch(QAbstractButton):
    """自绘平滑切换开关：蓝色/绿色开启、灰色关闭，带圆角滑块动画。"""

    def __init__(
        self,
        parent=None,
        width: int = 52,
        height: int = 28,
        on_color: str = TECH_BLUE,
    ) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(width, height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._on_color = QColor(on_color)
        self._off_color = QColor("#CBD5E1")
        self._knob_color = QColor(CARD)
        self._pos = 1.0 if self.isChecked() else 0.0
        self._anim = QPropertyAnimation(self, b"position", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.toggled.connect(self._animate_to)

    def set_theme(self, palette: dict[str, str]) -> None:
        """随昼夜主题更新开启色 / 关闭色 / 滑块色。"""
        if not palette:
            return
        self._on_color = QColor(palette.get("primary", TECH_BLUE))
        self._off_color = QColor(palette.get("toggle_off", "#CBD5E1"))
        self._knob_color = QColor(palette.get("knob", CARD))
        self.update()

    # -- Qt 属性，供 QPropertyAnimation 驱动 ---------------------------------
    def get_position(self) -> float:
        return self._pos

    def set_position(self, value: float) -> None:
        self._pos = max(0.0, min(1.0, float(value)))
        self.update()

    position = Property(float, get_position, set_position)

    def _animate_to(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        if abs(self._pos - target) < 0.001:
            return
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(target)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802 (Qt 虚拟槽)
        """覆盖以便程序化 setChecked（含 blockSignals 时）也同步滑块位置。"""
        super().setChecked(checked)
        self._animate_to(checked)

    def sizeHint(self):  # type: ignore[override]
        from PySide6.QtCore import QSize

        return QSize(self.width(), self.height())

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        w, h = self.width(), self.height()
        track = QRectF(0, 0, w, h)
        painter.setBrush(self._on_color if self.isChecked() else self._off_color)
        painter.drawRoundedRect(track, h / 2.0, h / 2.0)

        margin = 3.0
        diameter = h - 2.0 * margin
        travel = w - diameter - 2.0 * margin
        x = margin + travel * self._pos

        # 轻微投影让滑块更立体
        painter.setBrush(QColor(15, 23, 42, 45))
        painter.drawEllipse(QRectF(x + 0.5, margin + 1.5, diameter, diameter))
        painter.setBrush(self._knob_color)
        painter.drawEllipse(QRectF(x, margin, diameter, diameter))
        painter.end()


def repolish(widget) -> None:
    """objectName / property 改变后强制重新应用 QSS。"""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def open_file_path(path: str) -> None:
    """用系统默认程序打开 Excel 文件。"""
    try:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
            return
    except Exception:
        pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def open_containing_folder(path: str) -> None:
    """打开文件所在目录。"""
    folder = os.path.dirname(os.path.abspath(path))
    try:
        if os.name == "nt":
            os.startfile(folder)  # type: ignore[attr-defined]
            return
    except Exception:
        pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def show_export_result(
    parent,
    ok: bool,
    path: str,
    msg: str,
    title: str = "导出完成",
) -> None:
    """统一导出结果提示：失败告警；成功提供「打开文件 / 打开所在目录」。"""
    if not ok:
        QMessageBox.warning(parent, "导出失败", msg or "导出失败，请稍后重试。")
        return

    box = QMessageBox(QMessageBox.Icon.Information, title, f"{msg}\n\n{path}", parent=parent)
    btn_file = box.addButton("打开文件", QMessageBox.ButtonRole.ActionRole)
    btn_dir = box.addButton("打开所在目录", QMessageBox.ButtonRole.ActionRole)
    box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
    box.exec()
    clicked = box.clickedButton()
    if clicked == btn_file:
        open_file_path(path)
    elif clicked == btn_dir:
        open_containing_folder(path)
