#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隐藏式「历史轮次」归档弹窗：浏览已关闭轮次并逐轮导出统计表。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import db
import exporter
from constants import DB_PATH, GB, MB
from .theme import apply_windows_titlebar_theme, detect_system_dark
from .widgets import show_export_result

_HEADERS = ["轮次", "开始时间", "关闭时间", "统计时长", "流量总用量", "操作"]


class HistoryDialog(QDialog):
    """所有已关闭历史轮次的归档视图（跟随当前昼夜 QSS 与沉浸式标题栏）。"""

    def __init__(
        self,
        db_path: str = DB_PATH,
        dark: bool | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self.setWindowTitle("历史轮次归档")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(880, 420)
        apply_windows_titlebar_theme(
            self, detect_system_dark() if dark is None else dark
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        tip = QLabel("仅展示已结束并归档的统计轮次；点击「导出统计表」按小时导出该轮 Excel。")
        tip.setObjectName("SubtleLabel")
        tip.setWordWrap(True)
        root.addWidget(tip)

        self._table = QTableWidget(0, len(_HEADERS))
        self._table.setHorizontalHeaderLabels(_HEADERS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self._table, 1)

        self._empty = QLabel("暂无已归档的历史轮次。\n结束一轮统计后，这里会自动出现归档记录。")
        self._empty.setObjectName("SubtleLabel")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._empty, 1)
        self._empty.hide()

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("PrimaryButton")
        close_btn.setFixedWidth(90)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

        self._reload()

    # ------------------------------------------------------------------
    def _reload(self) -> None:
        rows = db.list_closed_sessions_with_totals(db_path=self.db_path)
        self._table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            sid = int(row.get("id", 0))
            total = float(row.get("total_bytes", 0) or 0)
            values = [
                f"#{sid}",
                self._format_time(row.get("start_time")),
                self._format_time(row.get("end_time")) or "—",
                f"{int(row.get('duration_hours', 0) or 0)} 小时",
                f"{total / GB:.3f} GB",
                "",
            ]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column in (3, 4):
                    cell.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if column == 4:
                    cell.setToolTip(f"≈ {total / MB:.1f} MB" if total < GB else "")
                self._table.setItem(index, column, cell)

            export_btn = QPushButton("导出统计表")
            export_btn.setProperty("role", "quick")
            export_btn.setFixedHeight(24)
            export_btn.clicked.connect(lambda _checked=False, s=sid: self._export(s))
            self._table.setCellWidget(index, 5, export_btn)

        self._table.setVisible(bool(rows))
        self._empty.setVisible(not rows)

    @staticmethod
    def _format_time(value: object) -> str:
        try:
            return db._parse_dt(value).strftime("%Y/%m/%d %H:%M:%S")
        except (ValueError, TypeError):
            return str(value or "")

    def _export(self, sid: int) -> None:
        ok, saved, msg = exporter.export_session_excel(sid, db_path=self.db_path)
        show_export_result(self, ok, saved, msg, "历史轮次统计表导出")
