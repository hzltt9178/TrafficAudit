#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网卡详情与外网汇总口径对话框（模态）。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import db
import net_collector
from constants import DB_PATH, GB
from .theme import apply_windows_titlebar_theme, detect_system_dark
from .widgets import repolish

_INFO_TEXT = (
    "智能全外网去重汇总 — 自动统计所有经过本机的真实外网流量（含直连与代理），"
    "不因虚拟隧道网卡重复计数。"
)
_INFO_NOTE = "本面板仅提供智能去重口径，不提供“全网卡原始累加”模式。"


class NicDetailsDialog(QDialog):
    """展示网卡实时状态与本轮累计，并允许用户覆盖“是否计入外网汇总”。"""

    overrides_changed = Signal()

    def __init__(
        self,
        session_id: int | None = None,
        db_path: str = DB_PATH,
        dark: bool | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._session_id = session_id
        self.db_path = db_path
        self._live: dict[str, dict] = {}

        self.setWindowTitle("网卡详情 · 外网汇总口径")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(920, 460)
        apply_windows_titlebar_theme(
            self, detect_system_dark() if dark is None else dark
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        info = QFrame()
        info.setObjectName("info")
        info.setProperty("role", "info")
        info.setFrameShape(QFrame.Shape.NoFrame)
        repolish(info)
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(12, 8, 12, 8)
        info_layout.setSpacing(3)
        info_title = QLabel(_INFO_TEXT)
        info_title.setWordWrap(True)
        info_title.setObjectName("SmallText")
        info_note = QLabel(_INFO_NOTE)
        info_note.setObjectName("HintText")
        info_layout.addWidget(info_title)
        info_layout.addWidget(info_note)
        root.addWidget(info)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(
            ["网卡名称", "描述", "类型标签", "实时状态", "本轮累计(GB)", "计入外网汇总"]
        )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self._table, 1)

        bottom = QHBoxLayout()
        self._hint = QLabel("切换复选框后，历史样本的汇总口径立即随之变化。")
        self._hint.setObjectName("SubtleLabel")
        reset_btn = QPushButton("恢复自动识别")
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("PrimaryButton")
        bottom.addWidget(self._hint, 1)
        bottom.addWidget(reset_btn)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

        reset_btn.clicked.connect(self._on_reset)
        close_btn.clicked.connect(self.accept)

        self._reload_table()

    # ------------------------------------------------------------------
    def _reload_table(self) -> None:
        try:
            _, readings = net_collector.collect_nic_readings()
            self._live = {str(r.get("nic_name", "")): r for r in readings}
            if readings:
                db.upsert_nic_registry(readings, db_path=self.db_path)
        except Exception:
            self._live = {}

        rows = db.get_all_nics_with_usage(self._session_id, db_path=self.db_path)
        self._table.setRowCount(len(rows))
        for row_index, item in enumerate(rows):
            name = str(item.get("nic_name", ""))
            description = str(item.get("description", "") or "")

            values = [
                name,
                description,
                net_collector.CATEGORY_LABELS.get(str(item.get("category", "other")), "其他虚拟网卡"),
                self._live_status(name),
                f"{self._gb(item.get('total_bytes')):.3f}",
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 4:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(row_index, col, cell)

            override = item.get("user_override")
            effective = int(override) if override is not None else int(item.get("include_in_total", 0))
            checkbox = QCheckBox()
            checkbox.setProperty("nic_name", name)
            checkbox.setChecked(effective == 1)
            checkbox.stateChanged.connect(self._on_override_changed)
            self._table.setCellWidget(row_index, 5, checkbox)

    def _live_status(self, name: str) -> str:
        live = self._live.get(name)
        if live is None:
            return "未检测到"
        return "在线" if live.get("is_up") else "离线"

    @staticmethod
    def _gb(value: object) -> float:
        return max(0.0, float(value or 0) / GB)

    # ------------------------------------------------------------------
    def _on_override_changed(self, state: int) -> None:  # noqa: ARG002
        checkbox = self.sender()
        if not isinstance(checkbox, QCheckBox):
            return
        name = str(checkbox.property("nic_name") or "")
        if not name:
            return
        db.set_nic_override(name, 1 if checkbox.isChecked() else 0, db_path=self.db_path)
        self._hint.setText(f"已更新「{name}」的汇总口径。")
        self.overrides_changed.emit()

    def _on_reset(self) -> None:
        db.reset_nic_overrides(db_path=self.db_path)
        self._reload_table()
        self._hint.setText("已恢复自动识别（智能全外网去重汇总）。")
        self.overrides_changed.emit()
        QMessageBox.information(self, "恢复完成", "已恢复自动识别口径。")
