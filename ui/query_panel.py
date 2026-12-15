#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""右侧区间查询面板：严格仅查当前轮次，默认「本轮至今」并随刷新智能联动。"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import db
import exporter
from constants import DB_PATH, GB, MB, REPORT_DIR
from .widgets import repolish, show_export_result

_HOURS = [f"{hour:02d}:00" for hour in range(24)]


class QueryPanelWidget(QFrame):
    """区间查询表单 + 结果卡片 + 局部滚动的按小时明细表（仅当前轮次）。"""

    def __init__(self, db_path: str = DB_PATH, parent=None) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self._current_session: dict | None = None
        self._follow_current_round = True
        self._updating_range = False
        self.setObjectName("Card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(7)

        title = QLabel("按小时区间查询 · 仅本轮")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(5)
        self._quick_buttons: dict[str, QPushButton] = {}
        for text in ("今日", "昨日", "近24h", "近7天", "本轮至今"):
            button = QPushButton(text)
            button.setProperty("role", "quick")
            button.setFixedHeight(24)
            repolish(button)
            button.clicked.connect(lambda _checked=False, t=text: self._on_quick(t))
            self._quick_buttons[text] = button
            quick_row.addWidget(button, 1)
        root.addLayout(quick_row)

        form = QVBoxLayout()
        form.setSpacing(5)
        self.start_date = self._make_date_edit()
        self.end_date = self._make_date_edit()
        self.start_time = self._make_hour_combo()
        self.end_time = self._make_hour_combo()

        for prefix, date_edit, hour_combo in (
            ("开始", self.start_date, self.start_time),
            ("结束", self.end_date, self.end_time),
        ):
            row = QHBoxLayout()
            row.setSpacing(6)
            label = QLabel(prefix)
            label.setObjectName("SubtleLabel")
            label.setFixedWidth(26)
            row.addWidget(label)
            row.addWidget(date_edit, 1)
            row.addWidget(hour_combo)
            form.addLayout(row)
        root.addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        query_btn = QPushButton("查询用量")
        query_btn.setObjectName("PrimaryButton")
        query_btn.setFixedHeight(27)
        export_btn = QPushButton("导出区间 Excel")
        export_btn.setObjectName("SecondaryButton")
        export_btn.setFixedHeight(27)
        actions.addWidget(query_btn, 1)
        actions.addWidget(export_btn, 1)
        root.addLayout(actions)
        query_btn.clicked.connect(self._on_query)
        export_btn.clicked.connect(self._on_export)

        result = QFrame()
        result.setObjectName("result")
        result.setProperty("role", "result")
        repolish(result)
        result_layout = QVBoxLayout(result)
        result_layout.setContentsMargins(12, 8, 12, 8)
        result_layout.setSpacing(2)

        sub_title = QLabel("区间总用量（GB）")
        sub_title.setObjectName("MetricTitle")
        self.total_value = QLabel("0.000 GB")
        self.total_value.setObjectName("BigValue")
        self.split_value = QLabel("↓ 0.000 GB    ↑ 0.000 GB")
        self.split_value.setObjectName("SmallText")
        self.hours_value = QLabel("有效记录：— / — 小时")
        self.hours_value.setObjectName("SubtleLabel")
        self.hint_value = QLabel("")
        self.hint_value.setObjectName("SubtleLabel")
        result_layout.addWidget(sub_title)
        result_layout.addWidget(self.total_value)
        result_layout.addWidget(self.split_value)
        result_layout.addWidget(self.hours_value)
        result_layout.addWidget(self.hint_value)
        root.addWidget(result)

        detail_title = QLabel("按小时明细")
        detail_title.setObjectName("MetricTitle")
        root.addWidget(detail_title)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["时段", "下载(GB)", "上传(GB)", "合计(GB)"])
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._table.setMinimumHeight(58)
        self._table.setMaximumHeight(156)
        self._table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        table_header = self._table.horizontalHeader()
        table_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(0, 142)
        for column in (1, 2, 3):
            table_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self._table, 1)

        # 默认「本轮至今」；用户输入变化会锁定为手动模式
        self._apply_quick_range("本轮至今")
        self.start_date.dateChanged.connect(self._on_manual_change)
        self.end_date.dateChanged.connect(self._on_manual_change)
        self.start_time.currentIndexChanged.connect(self._on_manual_change)
        self.end_time.currentIndexChanged.connect(self._on_manual_change)
        self._on_query()

    # ------------------------------------------------------------------
    @staticmethod
    def _make_date_edit() -> QDateEdit:
        edit = QDateEdit()
        edit.setCalendarPopup(True)
        edit.setDisplayFormat("yyyy/MM/dd")
        edit.setFixedHeight(25)
        return edit

    @staticmethod
    def _make_hour_combo() -> QComboBox:
        combo = QComboBox()
        combo.addItems(_HOURS)
        combo.setFixedHeight(25)
        return combo

    def set_current_session(self, session: dict | None) -> None:
        """记录当前轮次；所有查询与导出都只使用该轮次的 session_id。"""
        self._current_session = session

    def _session_id(self) -> int | None:
        if not self._current_session:
            return None
        try:
            return int(self._current_session["id"])
        except (KeyError, TypeError, ValueError):
            return None

    def refresh_if_following(self) -> None:
        """主面板每分钟刷新时调用：仅在跟随「本轮至今」时静默重查，绝不覆盖手动输入。"""
        if not self._follow_current_round:
            return
        self._apply_quick_range("本轮至今")
        self._on_query()

    def _on_manual_change(self, *_args) -> None:
        if not self._updating_range:
            self._follow_current_round = False

    # ------------------------------------------------------------------
    def _apply_quick_range(self, preset: str) -> None:
        self._updating_range = True
        try:
            now = datetime.now()
            today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            if preset == "今日":
                start, end = today, today + timedelta(days=1)
            elif preset == "昨日":
                start, end = today - timedelta(days=1), today
            elif preset == "近24h":
                start = (now - timedelta(hours=24)).replace(minute=0, second=0, microsecond=0)
                end = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            elif preset == "近7天":
                start, end = today - timedelta(days=6), today + timedelta(days=1)
            else:  # 本轮至今
                if not self._current_session:
                    start, end = today, today + timedelta(days=1)
                else:
                    try:
                        start = db._parse_dt(self._current_session["start_time"]).replace(
                            minute=0, second=0, microsecond=0
                        )
                    except (ValueError, TypeError, KeyError):
                        start = today
                    session_status = self._current_session.get("status")
                    end_time = self._current_session.get("end_time")
                    if session_status == "closed" and end_time:
                        try:
                            raw_end = db._parse_dt(end_time)
                        except (ValueError, TypeError):
                            raw_end = now
                    else:
                        raw_end = now
                    end = raw_end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
                    if end <= start:
                        end = start + timedelta(hours=1)

            self.start_date.setDate(QDate(start.year, start.month, start.day))
            self.start_time.setCurrentIndex(start.hour)
            self.end_date.setDate(QDate(end.year, end.month, end.day))
            self.end_time.setCurrentIndex(end.hour)
        finally:
            self._updating_range = False

    def _on_quick(self, preset: str) -> None:
        self._follow_current_round = preset == "本轮至今"
        self._apply_quick_range(preset)
        self._on_query()

    def _range(self) -> tuple[datetime, datetime, str, str]:
        start_date = self.start_date.date()
        end_date = self.end_date.date()
        start = datetime(
            start_date.year(), start_date.month(), start_date.day(), self.start_time.currentIndex()
        )
        end = datetime(
            end_date.year(), end_date.month(), end_date.day(), self.end_time.currentIndex()
        )
        fmt = "%Y-%m-%d %H:%M:%S"
        return start, end, start.strftime(fmt), end.strftime(fmt)

    def _validate(self) -> bool:
        start, end, _, _ = self._range()
        if end <= start:
            QMessageBox.warning(self, "时间范围无效", "结束时间必须晚于开始时间。")
            return False
        return True

    # ------------------------------------------------------------------
    def _on_query(self) -> None:
        if not self._validate():
            return
        sid = self._session_id()
        if sid is None:
            self._show_no_session()
            return
        _, _, start_str, end_str = self._range()
        usage = db.query_range_usage(
            start_str, end_str, session_id=sid, db_path=self.db_path
        )
        self._show_usage(usage)

    def _show_no_session(self) -> None:
        self.total_value.setText("0.000 GB")
        self.split_value.setText("↓ 0.000 GB    ↑ 0.000 GB")
        self.hours_value.setText("有效记录：— / — 小时")
        self.hint_value.setText("尚无统计轮次")
        self.hint_value.setObjectName("SubtleLabel")
        repolish(self.hint_value)
        self._table.setRowCount(0)

    def _show_usage(self, usage: dict) -> None:
        total = float(usage.get("total_bytes", 0))
        recv = float(usage.get("recv_bytes", 0))
        sent = float(usage.get("sent_bytes", 0))
        active = int(usage.get("active_hours", 0))
        span = int(usage.get("span_hours", 0))

        self.total_value.setText(f"{total / GB:.3f} GB")
        self.split_value.setText(f"↓ {self._with_mb(recv)}    ↑ {self._with_mb(sent)}")
        self.hours_value.setText(f"有效记录：{active} / {span} 小时")

        if 0 < total < GB:
            self.hint_value.setText(f"≈ {total / MB:.1f} MB（1 GB = 1024 MB）")
        elif active == 0:
            self.hint_value.setText("该区间内暂无采样记录（数值为 0）")
        else:
            self.hint_value.setText("")
        self.hint_value.setObjectName("SubtleLabel")
        repolish(self.hint_value)

        rows = usage.get("hourly_rows", [])
        self._table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            label = str(row.get("label", ""))
            values = (
                label[5:] if len(label) >= 16 else label,
                f"{self._gb(row.get('recv_bytes')):.3f}",
                f"{self._gb(row.get('sent_bytes')):.3f}",
                f"{self._gb(row.get('total_bytes')):.3f}",
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column > 0:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(index, column, cell)

    @staticmethod
    def _gb(value: object) -> float:
        return max(0.0, float(value or 0) / GB)

    @staticmethod
    def _with_mb(value: float) -> str:
        text = f"{value / GB:.3f} GB"
        if 0 < value < 0.01 * GB:
            text += f" ({value / MB:.1f} MB)"
        return text

    def _on_export(self) -> None:
        if not self._validate():
            return
        sid = self._session_id()
        if sid is None:
            QMessageBox.information(self, "暂无数据", "尚无统计轮次可导出。")
            return
        _, _, start_str, end_str = self._range()
        os.makedirs(REPORT_DIR, exist_ok=True)
        default_name = (
            f"流量统计_区间_{start_str[:16].replace('-', '').replace(':', '').replace(' ', '_')}"
            f"_至_{end_str[:16].replace('-', '').replace(':', '').replace(' ', '_')}.xlsx"
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出区间统计表",
            os.path.join(REPORT_DIR, default_name),
            "Excel 文件 (*.xlsx)",
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        ok, saved, msg = exporter.export_range_excel(
            start_str, end_str, output_path=path, session_id=sid, db_path=self.db_path
        )
        show_export_result(self, ok, saved or path, msg, "区间统计表导出")
