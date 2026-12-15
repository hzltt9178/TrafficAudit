#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""流量明细图（QPainter 自绘）：按天/按小时、昼夜主题、MB/GB 自适应与丝滑左右滑动。"""

from __future__ import annotations

import math
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from constants import GB, MB
from .theme import LIGHT_PALETTE


class DailyChartWidget(QWidget):
    """下载在下（蓝）、上传在上（绿）的堆叠柱状图。

    ``set_data(rows, mode='day')``：
      - day  : {day, recv_bytes, sent_bytes, total_bytes}
      - hour : {hour_key, day, label, full_label, recv_bytes, sent_bytes, total_bytes}

    按小时数据超过 WINDOW_SIZE 根时默认停在最新一段，可用滚轮或左键拖拽平滑查看更早小时。
    """

    WINDOW_SIZE = 24
    unit_changed = Signal(str)  # 'MB' | 'GB'，供父卡片标题同步

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumHeight(170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._palette: dict[str, str] = dict(LIGHT_PALETTE)
        self._rows: list[dict] = []
        self._mode = "day"
        self._unit = "GB"
        self._divisor = GB
        self._max_total = 0.0
        self._hover_index = -1
        self._bar_rects: list[tuple[float, float, float, int]] = []  # x, w, center, row_index

        self._offset = 0.0  # 视窗最左柱（可为小数以支持平滑拖拽）
        self._dragging = False
        self._drag_start_x = 0.0
        self._drag_start_offset = 0.0

    # ------------------------------------------------------------------
    # 公共 API
    # ------------------------------------------------------------------
    def set_theme(self, palette: dict[str, str]) -> None:
        """更新画布、网格、文字、下载蓝/上传绿等颜色并重绘。"""
        self._palette = dict(palette or LIGHT_PALETTE)
        self.update()

    def set_data(self, rows: list[dict] | None, mode: str = "day") -> None:
        self._rows = list(rows or [])
        self._mode = "hour" if mode == "hour" else "day"

        # 以整段数据决定单位，滚动时纵轴刻度保持稳定。
        max_bytes = max(
            (float(r.get("total_bytes", 0) or 0) for r in self._rows), default=0.0
        )
        unit = "MB" if max_bytes < GB else "GB"
        self._divisor = MB if unit == "MB" else GB
        self._max_total = max_bytes / self._divisor
        self._offset = self._max_offset()
        self._hover_index = -1

        if unit != self._unit:
            self._unit = unit
            self.unit_changed.emit(unit)
        self.update()

    def unit_label(self) -> str:
        """当前纵轴单位：'MB' 或 'GB'。"""
        return self._unit

    # ------------------------------------------------------------------
    def _c(self, key: str, default: str = "#FFFFFF") -> QColor:
        return QColor(self._palette.get(key, default))

    @property
    def _scrollable(self) -> bool:
        return self._mode == "hour" and len(self._rows) > self.WINDOW_SIZE

    def _max_offset(self) -> float:
        if not self._scrollable:
            return 0.0
        return float(len(self._rows) - self.WINDOW_SIZE)

    def _set_offset(self, value: float) -> None:
        clamped = max(0.0, min(self._max_offset(), float(value)))
        if abs(clamped - self._offset) > 1e-6:
            self._offset = clamped
            self.update()

    @staticmethod
    def _nice_ceiling(value: float) -> float:
        if value <= 0:
            return 1.0
        exponent = math.floor(math.log10(value))
        base = 10.0 ** exponent
        normalized = value / base
        for step in (1.0, 2.0, 2.5, 5.0, 10.0):
            if normalized <= step:
                return step * base
        return 10.0 * base

    @staticmethod
    def _gb(value: object) -> float:
        return max(0.0, float(value or 0) / GB)

    def _scaled(self, value: object) -> float:
        return max(0.0, float(value or 0) / self._divisor)

    def _fmt_value(self, value: float) -> str:
        if self._unit == "MB":
            return f"{value:.1f}"
        if self._max_total < 5:
            return f"{value:.2f}"
        return f"{value:.1f}"

    @staticmethod
    def _day_label(day: object) -> str:
        text = str(day)
        try:
            return datetime.strptime(text[:10], "%Y-%m-%d").strftime("%m-%d")
        except ValueError:
            return text[5:] if len(text) >= 10 else text

    @staticmethod
    def _date_label(day: object) -> str:
        text = str(day)[:10]
        return text[5:] if len(text) >= 10 else text

    def _rounded_bar_path(self, x: float, y: float, w: float, h: float, radius: float):
        """自下而上的圆角矩形（仅顶部圆角，底部贴地）。"""
        r = max(0.0, min(radius, w / 2.0, h))
        path = QPainterPath()
        path.moveTo(x, y + h)
        path.lineTo(x, y + r)
        path.quadTo(QPointF(x, y), QPointF(x + r, y))
        path.lineTo(x + w - r, y)
        path.quadTo(QPointF(x + w, y), QPointF(x + w, y + r))
        path.lineTo(x + w, y + h)
        path.closeSubpath()
        return path

    # ------------------------------------------------------------------
    # 绘制
    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.fillRect(self.rect(), self._c("card", "#FFFFFF"))

        width, height = self.width(), self.height()
        bottom_margin = 40 if self._scrollable else 32
        left, right, top, bottom = 52.0, 14.0, 26.0, bottom_margin
        plot = QRectF(
            left, top, max(1.0, width - left - right), max(1.0, height - top - bottom)
        )

        if not self._rows:
            self._paint_empty(painter, width, height)
            painter.end()
            return

        scale_max = self._nice_ceiling(self._max_total)
        font = QFont("Microsoft YaHei UI", 8)
        painter.setFont(font)

        # Y 轴网格与刻度
        grid_color = self._c("grid", "#E2E8F0")
        painter.setPen(grid_color)
        for i in range(5):
            y = plot.bottom() - plot.height() * (i / 4.0)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(self._c("text_muted", "#64748B"))
            painter.drawText(
                QRectF(0, y - 8, plot.left() - 8, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                self._fmt_value(scale_max * i / 4.0),
            )
            painter.setPen(grid_color)
        painter.setPen(self._c("border_strong", "#CBD5E1"))
        painter.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))

        n = len(self._rows)
        slot = plot.width() / (self.WINDOW_SIZE if self._scrollable else max(1, n))
        bar_w = max(4.0, min(46.0, slot * 0.62))
        self._bar_rects = []

        # 可见柱体索引（按小时且超长时使用浮点窗口）
        if self._scrollable:
            start = int(math.floor(self._offset))
            indices = list(range(start, min(n, start + self.WINDOW_SIZE + 1)))
        else:
            indices = list(range(n))

        # 悬停列高亮（定位到真实数据行）
        if 0 <= self._hover_index < n:
            center = self._center_for(self._hover_index, plot, slot)
            if plot.left() <= center <= plot.right():
                painter.fillRect(
                    QRectF(center - slot / 2.0, plot.top(), slot, plot.height()),
                    self._alpha(self._c("primary", "#2563EB"), 18),
                )

        blue = self._c("primary", "#2563EB")
        green = self._c("green", "#10B981")
        if 0 <= self._hover_index < n:
            blue = blue.lighter(115)
            green = green.lighter(115)

        painter.save()
        painter.setClipRect(plot)
        for index in indices:
            center_x = self._center_for(index, plot, slot)
            if center_x < plot.left() - slot or center_x > plot.right() + slot:
                continue
            x = center_x - bar_w / 2.0
            row = self._rows[index]
            recv = self._scaled(row.get("recv_bytes"))
            sent = self._scaled(row.get("sent_bytes"))
            total = recv + sent
            recv_h = plot.height() * (recv / scale_max)
            sent_h = plot.height() * (sent / scale_max)
            bottom_y = plot.bottom()

            if total > 0:
                painter.fillPath(
                    self._rounded_bar_path(
                        x, bottom_y - recv_h - sent_h, bar_w, recv_h + sent_h, 5.0
                    ),
                    blue,
                )
                if sent_h > 0.01:
                    painter.fillPath(
                        self._rounded_bar_path(
                            x, bottom_y - recv_h - sent_h, bar_w, sent_h, 5.0
                        ),
                        green,
                    )
                label_y = max(plot.top() - 15.0, bottom_y - recv_h - sent_h - 17.0)
                painter.setPen(self._c("text", "#0F172A"))
                painter.drawText(
                    QRectF(x - 14, label_y, bar_w + 28, 15),
                    Qt.AlignmentFlag.AlignCenter,
                    self._fmt_value(total),
                )
            elif slot > 26:
                painter.fillRect(
                    QRectF(x, bottom_y - 1.5, bar_w, 1.5),
                    self._c("border", "#E5E9F0"),
                )

            self._bar_rects.append((x, bar_w, center_x, index))
        painter.restore()

        # X 轴标签
        painter.setPen(self._c("text_muted", "#64748B"))
        if self._mode == "hour":
            step = 2 if slot >= 28 else 3
            for index in indices:
                center_x = self._center_for(index, plot, slot)
                if center_x < plot.left() or center_x > plot.right():
                    continue
                if index % step != 0 and index != indices[0]:
                    continue
                row = self._rows[index]
                painter.drawText(
                    QRectF(center_x - slot / 2.0, plot.bottom() + 3, slot, 13),
                    Qt.AlignmentFlag.AlignCenter,
                    str(row.get("label", ""))[:5],
                )
                # 跨天 / 视窗首柱标出日期（双行）
                if str(row.get("label", ""))[:5] == "00:00" or index == indices[0]:
                    painter.setPen(self._c("text_muted", "#64748B"))
                    painter.drawText(
                        QRectF(center_x - slot / 2.0, plot.bottom() + 17, slot, 12),
                        Qt.AlignmentFlag.AlignCenter,
                        self._date_label(row.get("day", "")),
                    )
                    painter.setPen(self._c("text_muted", "#64748B"))
        else:
            max_labels = max(1, int(plot.width() / 62))
            step = math.ceil(n / max_labels)
            for index, row in enumerate(self._rows):
                if index % step != 0:
                    continue
                center_x = self._center_for(index, plot, slot)
                painter.drawText(
                    QRectF(center_x - slot / 2.0, plot.bottom() + 6, slot, 18),
                    Qt.AlignmentFlag.AlignCenter,
                    self._day_label(row.get("day")),
                )

        if self._scrollable:
            self._paint_scroll_indicator(painter, plot)

        painter.end()

    def _center_for(self, index: int, plot: QRectF, slot: float) -> float:
        if self._mode == "hour" and self._scrollable:
            return plot.left() + (index - self._offset + 0.5) * slot
        return plot.left() + slot * (index + 0.5)

    @staticmethod
    def _alpha(color: QColor, alpha: int) -> QColor:
        result = QColor(color)
        result.setAlpha(alpha)
        return result

    def _paint_scroll_indicator(self, painter: QPainter, plot: QRectF) -> None:
        """底部极简细长滚动指示条：圆角轨道 + 主题色滑块。"""
        track = QRectF(plot.left(), self.height() - 9, plot.width(), 4.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._c("hover_bg", "#E5E9F0"))
        painter.drawRoundedRect(track, 2.0, 2.0)

        max_offset = self._max_offset()
        ratio = (self._offset / max_offset) if max_offset > 0 else 0.0
        thumb_w = max(28.0, track.width() * self.WINDOW_SIZE / len(self._rows))
        thumb_x = track.left() + (track.width() - thumb_w) * ratio
        painter.setBrush(self._c("primary", "#2563EB"))
        painter.drawRoundedRect(QRectF(thumb_x, track.top(), thumb_w, 4.0), 2.0, 2.0)

    def _paint_empty(self, painter: QPainter, width: int, height: int) -> None:
        painter.setPen(self._c("text_muted", "#94A3B8"))
        font = QFont("Microsoft YaHei UI", 11)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "暂无流量明细数据")
        font.setPointSize(9)
        painter.setFont(font)
        painter.setPen(self._c("text_muted", "#94A3B8"))
        painter.drawText(
            QRectF(0, height / 2.0 + 22, width, 20),
            Qt.AlignmentFlag.AlignCenter,
            "开启后台监控后，逐小时数据将在此展示",
        )

    # ------------------------------------------------------------------
    # 鼠标交互：滚轮 / 拖拽 / 悬停
    # ------------------------------------------------------------------
    def enterEvent(self, event) -> None:  # noqa: N802
        if self._scrollable and not self._dragging:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if not self._dragging:
            self.unsetCursor()
        if self._hover_index != -1:
            self._hover_index = -1
            self.update()
        QToolTip.hideText()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._scrollable:
            self._dragging = True
            self._drag_start_x = event.position().x()
            self._drag_start_offset = self._offset
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if self._dragging and self._scrollable:
            slot = max(1.0, (self.width() - 66.0) / self.WINDOW_SIZE)
            delta_bars = -(pos.x() - self._drag_start_x) / slot
            self._set_offset(self._drag_start_offset + delta_bars)
            event.accept()
            return

        index = -1
        for x, bar_w, _center, row_index in self._bar_rects:
            if x <= pos.x() <= x + bar_w:
                index = row_index
                break

        if index != self._hover_index:
            self._hover_index = index
            self.update()

        if 0 <= index < len(self._rows):
            row = self._rows[index]
            if self._mode == "hour":
                text = (
                    f"{row.get('full_label', row.get('label', ''))}\n"
                    f"下载：{self._scaled(row.get('recv_bytes')):.2f} {self._unit}\n"
                    f"上传：{self._scaled(row.get('sent_bytes')):.2f} {self._unit}\n"
                    f"合计：{self._scaled(row.get('total_bytes')):.2f} {self._unit}"
                )
            else:
                text = (
                    f"{row.get('day', '')}\n"
                    f"下载：{self._gb(row.get('recv_bytes')):.3f} GB\n"
                    f"上传：{self._gb(row.get('sent_bytes')):.3f} GB\n"
                    f"合计：{self._gb(row.get('total_bytes')):.3f} GB"
                )
            QToolTip.showText(event.globalPosition().toPoint(), text, self)
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(
                Qt.CursorShape.OpenHandCursor if self._scrollable else Qt.CursorShape.ArrowCursor
            )
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self._scrollable:
            super().wheelEvent(event)
            return
        delta = event.angleDelta()
        if abs(delta.y()) >= abs(delta.x()):
            # 向上 (y>0) 看更早，向下看更新
            direction = -1 if delta.y() > 0 else 1
        else:
            # 水平滚动：右 (x>0) 看更新，左看更早
            direction = 1 if delta.x() > 0 else -1
        self._set_offset(self._offset + direction * 3)
        event.accept()
