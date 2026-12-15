#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrafficAudit 宽屏一屏免滚动控制面板主窗口（V2.1 主题引擎版）。"""

from __future__ import annotations

import threading
from datetime import datetime

from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import autostart
import daemon
import db
import exporter
from constants import APP_NAME, DB_PATH, GB, MB, UI_REFRESH_INTERVAL_MS
from .chart_widget import DailyChartWidget
from .history_dialog import HistoryDialog
from .nic_dialog import NicDetailsDialog
from .query_panel import QueryPanelWidget
from .styles import build_stylesheet
from .theme import ThemeCrossFadeOverlay, ThemeManager, apply_windows_titlebar_theme
from .widgets import CardFrame, ClickableLabel, ToggleSwitch, repolish, show_export_result

_VIEW_DAYS = {"按小时": None, "近7天": 7, "近30天": 30, "全部": None}
_THEME_LABELS = {"auto": "◐ 跟随", "light": "☀ 白天", "dark": "☾ 黑夜"}


class MainWindow(QMainWindow):
    """一屏完整显示、无外部滚动条的控制面板。"""

    def __init__(
        self,
        db_path: str = DB_PATH,
        parent=None,
        theme_manager: ThemeManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self._status = "stopped"
        self._busy = False
        self._current_session_id: int | None = None
        self._days_limit: int | None = 30
        self._chart_mode = "day"
        self._theme_overlay: ThemeCrossFadeOverlay | None = None
        db.init_db(self.db_path)

        self.theme_manager = theme_manager or ThemeManager(db_path=self.db_path, parent=self)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.theme_manager.palette))
        apply_windows_titlebar_theme(self, self.theme_manager.effective_theme == "dark")

        self.setWindowTitle(APP_NAME)
        central = QWidget()
        central.setObjectName("CentralWidget")
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        root.addWidget(self._build_top_bar())
        root.addWidget(self._build_kpi_row())

        self.query_panel = QueryPanelWidget(db_path=self.db_path)
        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self._build_chart_card(), 6)
        body.addWidget(self.query_panel, 4)
        root.addLayout(body, 1)

        self._clamp_to_screen()

        self._timer = QTimer(self)
        self._timer.setInterval(UI_REFRESH_INTERVAL_MS)
        self._timer.timeout.connect(self.refresh_dashboard)
        self.autostart_toggle.toggled.connect(self._on_master_toggled)
        self.status_badge.clicked.connect(self._on_badge_clicked)
        self.refresh_button.clicked.connect(self._on_manual_refresh)
        self.nic_button.clicked.connect(self._open_nic_dialog)
        self.history_button.clicked.connect(self._open_history_dialog)
        self.theme_button.clicked.connect(self._on_theme_cycle)
        self.export_button.clicked.connect(self._on_export_session)
        self.chart.unit_changed.connect(self._on_chart_unit)
        self.theme_manager.theme_changed.connect(self._on_theme_changed)

        self._update_theme_button()
        self.refresh_dashboard()
        self._timer.start()

    # ==================================================================
    # 布局构建
    # ==================================================================
    def _clamp_to_screen(self) -> None:
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else QRect(0, 0, 1160, 650)
        min_w = min(1040, available.width())
        min_h = min(600, available.height())
        self.setMinimumSize(min_w, min_h)
        width = max(min_w, min(1160, available.width()))
        height = max(min_h, min(650, available.height()))
        self.resize(width, height)
        self.move(
            available.x() + max(0, (available.width() - width) // 2),
            available.y() + max(0, (available.height() - height) // 2),
        )

    def _build_top_bar(self) -> QFrame:
        bar = CardFrame()
        bar.setFixedHeight(68)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(10)

        title = QLabel("TrafficAudit")
        title.setObjectName("AppTitle")
        layout.addWidget(title)

        self.status_badge = ClickableLabel("⚪ 已停止")
        self._apply_badge_style("stopped")
        layout.addWidget(self.status_badge)

        self.refresh_label = QLabel("上次刷新 --:--:--")
        self.refresh_label.setObjectName("StatusTime")
        layout.addWidget(self.refresh_label)

        self.refresh_button = QPushButton("↻ 刷新")
        self.refresh_button.setFixedHeight(27)
        layout.addWidget(self.refresh_button)
        self.nic_button = QPushButton("网卡详情")
        self.nic_button.setFixedHeight(27)
        layout.addWidget(self.nic_button)

        # 轻入口：历史归档 + 主题三态
        self.history_button = QPushButton("历史轮次")
        self.history_button.setProperty("role", "quick")
        self.history_button.setFixedHeight(27)
        repolish(self.history_button)
        layout.addWidget(self.history_button)

        self.theme_button = QPushButton(_THEME_LABELS["auto"])
        self.theme_button.setProperty("role", "quick")
        self.theme_button.setFixedHeight(27)
        self.theme_button.setToolTip("当前主题模式，点击切换：跟随系统 / 白天 / 黑夜")
        repolish(self.theme_button)
        layout.addWidget(self.theme_button)

        layout.addStretch(1)

        divider = QFrame()
        divider.setObjectName("VLine")
        divider.setFrameShape(QFrame.Shape.VLine)
        repolish(divider)
        layout.addWidget(divider)

        side_info = QVBoxLayout()
        side_info.setSpacing(1)
        side_title = QLabel("后台常驻 & 开机自启")
        side_title.setObjectName("SideTitle")
        side_hint = QLabel("关闭本窗口不影响后台统计与开机自启")
        side_hint.setObjectName("SubtleLabel")
        side_info.addWidget(side_title)
        side_info.addWidget(side_hint)
        layout.addLayout(side_info)

        self.autostart_toggle = ToggleSwitch(on_color="#2563EB")
        self.autostart_toggle.set_theme(self.theme_manager.palette)
        layout.addWidget(self.autostart_toggle)

        self.autostart_state = QLabel("已关闭")
        self.autostart_state.setObjectName("SmallText")
        layout.addWidget(self.autostart_state)
        return bar

    def _build_kpi_row(self) -> QWidget:
        row = QWidget()
        row.setFixedHeight(96)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # 1. 统计时间（主题蓝醒目排版）
        card, card_layout = self._kpi_card("统计时间")
        self.time_primary = QLabel("—")
        self.time_primary.setObjectName("TimeBlueValue")
        self.time_phase = QLabel("尚无统计轮次")
        self.time_phase.setObjectName("SubtleLabel")
        card_layout.addWidget(self.time_primary)
        card_layout.addWidget(self.time_phase)
        layout.addWidget(card, 1)

        # 2. 已经统计
        card, card_layout = self._kpi_card("已经统计")
        self.hours_value = QLabel("0 小时")
        self.hours_value.setObjectName("BigValue")
        self.hours_sub = QLabel("每满 1 小时更新")
        self.hours_sub.setObjectName("SubtleLabel")
        card_layout.addWidget(self.hours_value)
        card_layout.addWidget(self.hours_sub)
        layout.addWidget(card, 1)

        # 3. 流量总用量
        card, card_layout = self._kpi_card("流量总用量")
        self.total_value = QLabel("0.000 GB")
        self.total_value.setObjectName("BigValue")
        self.total_mb = QLabel("")
        self.total_mb.setObjectName("SubtleLabel")
        self.total_split = QLabel("↓ 0.000 GB   ↑ 0.000 GB")
        self.total_split.setObjectName("SubtleLabel")
        card_layout.addWidget(self.total_value)
        card_layout.addWidget(self.total_mb)
        card_layout.addWidget(self.total_split)
        layout.addWidget(card, 1)

        # 4. 数据导出
        card, card_layout = self._kpi_card("数据导出")
        self.export_button = QPushButton("导出统计表 (.xlsx)")
        self.export_button.setObjectName("PrimaryButton")
        self.export_button.setFixedHeight(30)
        self.export_hint = QLabel("待满整点后导出")
        self.export_hint.setObjectName("SubtleLabel")
        self.export_hint.setWordWrap(True)
        card_layout.addWidget(self.export_button)
        card_layout.addWidget(self.export_hint)
        layout.addWidget(card, 1)
        return row

    @staticmethod
    def _kpi_card(title: str) -> tuple[CardFrame, QVBoxLayout]:
        card = CardFrame()
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(3)
        label = QLabel(title)
        label.setObjectName("MetricTitle")
        layout.addWidget(label)
        return card, layout

    def _build_chart_card(self) -> CardFrame:
        card = CardFrame()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.chart_title = QLabel("流量明细图 (GB)")
        self.chart_title.setObjectName("SectionTitle")
        header.addWidget(self.chart_title)

        legend = QHBoxLayout()
        legend.setSpacing(8)
        self.legend_download = QLabel("■ 下载")
        self.legend_download.setStyleSheet(
            f"color: {self.theme_manager.palette.get('primary', '#2563EB')}; font-size: 9px;"
        )
        self.legend_upload = QLabel("■ 上传")
        self.legend_upload.setStyleSheet(
            f"color: {self.theme_manager.palette.get('green', '#10B981')}; font-size: 9px;"
        )
        legend.addWidget(self.legend_download)
        legend.addWidget(self.legend_upload)
        header.addLayout(legend)
        header.addStretch(1)

        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        for text in ("按小时", "近7天", "近30天", "全部"):
            button = QPushButton(text)
            button.setProperty("role", "segment")
            button.setCheckable(True)
            button.setFixedHeight(24)
            button.setChecked(text == "近30天")
            repolish(button)
            self.view_group.addButton(button)
            header.addWidget(button)
        self.view_group.buttonClicked.connect(self._on_view_changed)
        layout.addLayout(header)

        self.chart = DailyChartWidget()
        self.chart.set_theme(self.theme_manager.palette)
        layout.addWidget(self.chart, 1)
        return card

    # ==================================================================
    # 状态与刷新
    # ==================================================================
    @staticmethod
    def _format_time(value: object) -> str:
        try:
            return db._parse_dt(value).strftime("%Y/%m/%d %H:%M:%S")
        except (ValueError, TypeError):
            return str(value or "")

    def _apply_badge_style(self, status: str) -> None:
        names = {
            "running": "BadgeRunning",
            "stopped": "BadgeStopped",
            "abnormal": "BadgeAbnormal",
        }
        texts = {
            "running": "🟢 监控运行中",
            "stopped": "⚪ 已停止",
            "abnormal": "🟠 后台异常(点恢复)",
        }
        self.status_badge.setObjectName(names[status])
        self.status_badge.setText(texts[status])
        self.status_badge.setToolTip("点击重新拉起后台采样" if status == "abnormal" else "")
        repolish(self.status_badge)

    def _set_toggle_quietly(self, checked: bool) -> None:
        self.autostart_toggle.blockSignals(True)
        self.autostart_toggle.setChecked(checked)
        self.autostart_toggle.blockSignals(False)

    def refresh_dashboard(self) -> None:
        """刷新 KPI / 徽章 / 图表；跟随模式下同步「本轮至今」查询面板。"""
        health = daemon.ipc_health(timeout=0.6)
        active = db.get_active_session(self.db_path)

        if active and health:
            status = "running"
        elif active and not health:
            status = "abnormal"
        elif health and not active:
            status = "running"
        else:
            status = "stopped"
        self._status = status

        self._apply_badge_style(status)
        monitoring_on = status in ("running", "abnormal")
        self._set_toggle_quietly(monitoring_on)
        self.autostart_state.setText("已开启" if monitoring_on else "已关闭")
        reg_state = "已开启" if autostart.is_autostart_enabled() else "已关闭"
        self.autostart_state.setToolTip(f"开机自启注册表：{reg_state}")
        self.refresh_label.setText("上次刷新 " + datetime.now().strftime("%H:%M:%S"))

        session = active or db.get_latest_session(self.db_path)
        session_id = int(session["id"]) if session else None
        self._current_session_id = session_id
        self.query_panel.set_current_session(session)

        self._refresh_time_card(session)
        self._refresh_usage_card(session_id)
        self._refresh_export_card(session_id)
        self._refresh_chart(session_id)
        self.query_panel.refresh_if_following()

    def _refresh_time_card(self, session: dict | None) -> None:
        if not session:
            self.time_primary.setObjectName("TimeBlueValue")
            self.time_primary.setText("—")
            self.time_phase.setText("尚无统计轮次")
            repolish(self.time_primary)
            return
        start_text = self._format_time(session.get("start_time"))
        end_time = session.get("end_time")
        if session.get("status") == "active" or not end_time:
            # 开启态：蓝色大字只显示开始时间，绝不显示关闭时间
            self.time_primary.setObjectName("TimeBlueValue")
            self.time_primary.setText(start_text)
            self.time_phase.setText("本轮进行中")
        else:
            # 关闭态：蓝色紧凑双行显示起止
            self.time_primary.setObjectName("TimeBlueValueCompact")
            self.time_primary.setText(f"起 {start_text}\n止 {self._format_time(end_time)}")
            self.time_phase.setText("本轮已结束")
        repolish(self.time_primary)

    def _refresh_usage_card(self, session_id: int | None) -> None:
        summary = db.get_session_summary(session_id, self.db_path) if session_id else None
        recv = int(summary.get("recv_bytes", 0)) if summary else 0
        sent = int(summary.get("sent_bytes", 0)) if summary else 0
        total = recv + sent
        self.total_value.setText(f"{total / GB:.3f} GB")
        show_mb = 0 < total < GB
        self.total_mb.setText(f"≈ {total / MB:.1f} MB（1 GB = 1024 MB）" if show_mb else "")
        self.total_mb.setVisible(show_mb)
        self.total_split.setText(f"↓ {recv / GB:.3f} GB   ↑ {sent / GB:.3f} GB")

        if not session_id:
            self.hours_value.setText("0 小时")
            self.hours_value.setToolTip("0 小时 0 分钟")
            return
        session = db.get_latest_session(self.db_path) or {}
        try:
            start = db._parse_dt(session.get("start_time"))
            ref_value = session.get("end_time") if session.get("status") == "closed" else None
            ref = db._parse_dt(ref_value) if ref_value else datetime.now()
            seconds = max(0, int((ref - start).total_seconds()))
        except (ValueError, TypeError):
            seconds = 0
        hours, minutes = seconds // 3600, (seconds // 60) % 60
        self.hours_value.setText(f"{hours} 小时")
        self.hours_value.setToolTip(f"{hours} 小时 {minutes} 分钟")

    def _refresh_export_card(self, session_id: int | None) -> None:
        if not session_id:
            self.export_hint.setText("尚无统计轮次")
            return
        hourly = db.get_hourly_usage_for_session(session_id, db_path=self.db_path)
        if not hourly.get("has_data"):
            self.export_hint.setText("待满整点后导出")
            return
        last_label = str(hourly.get("last_hour_label", ""))
        short_last = last_label[5:16] if len(last_label) >= 16 else last_label
        self.export_hint.setText(f"截至上一完整小时：{short_last}")

    def _refresh_chart(self, session_id: int | None) -> None:
        if not session_id:
            self.chart.set_data([], mode=self._chart_mode)
        elif self._chart_mode == "hour":
            rows = db.get_session_hourly_chart_data(session_id, db_path=self.db_path)
            self.chart.set_data(rows, mode="hour")
        else:
            rows = db.get_session_daily_usage(
                session_id, days_limit=self._days_limit, db_path=self.db_path
            )
            self.chart.set_data(rows, mode="day")

    def _on_view_changed(self, button: QPushButton) -> None:
        text = button.text()
        self._chart_mode = "hour" if text == "按小时" else "day"
        self._days_limit = _VIEW_DAYS.get(text)
        self.refresh_dashboard()

    def _on_chart_unit(self, unit: str) -> None:
        self.chart_title.setText(f"流量明细图 ({unit})")

    # ==================================================================
    # 主题
    # ==================================================================
    def _theme_mode_text(self) -> str:
        return _THEME_LABELS.get(self.theme_manager.mode, _THEME_LABELS["auto"])

    def _update_theme_button(self) -> None:
        self.theme_button.setText(self._theme_mode_text())
        self.theme_button.setToolTip("当前主题模式，点击切换：跟随系统 / 白天 / 黑夜")

    def _on_theme_cycle(self) -> None:
        self.theme_manager.cycle_mode()
        threading.Thread(target=daemon.ipc_notify_float_theme, daemon=True).start()

    def _on_theme_changed(self, effective: str, palette: dict[str, str]) -> None:
        overlay = None
        if self.isVisible():
            # 先抓取旧画面，再换肤，最后 350ms 淡出，避免硬切闪烁
            overlay = ThemeCrossFadeOverlay(self)
            self._theme_overlay = overlay

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(palette))
        apply_windows_titlebar_theme(self, effective == "dark")
        self.chart.set_theme(palette)
        self.autostart_toggle.set_theme(palette)
        self.legend_download.setStyleSheet(
            f"color: {palette.get('primary', '#2563EB')}; font-size: 9px;"
        )
        self.legend_upload.setStyleSheet(
            f"color: {palette.get('green', '#10B981')}; font-size: 9px;"
        )
        self._update_theme_button()

        if overlay is not None:
            overlay.start()

    # ==================================================================
    # 交互
    # ==================================================================
    def _on_manual_refresh(self) -> None:
        if daemon.ipc_health(timeout=0.5):
            daemon.ipc_sample_now(timeout=2.0)
        self.refresh_dashboard()

    def _open_nic_dialog(self) -> None:
        dialog = NicDetailsDialog(
            self._current_session_id,
            db_path=self.db_path,
            dark=self.theme_manager.effective_theme == "dark",
            parent=self,
        )
        dialog.overrides_changed.connect(self.refresh_dashboard)
        dialog.exec()

    def _open_history_dialog(self) -> None:
        dialog = HistoryDialog(
            db_path=self.db_path,
            dark=self.theme_manager.effective_theme == "dark",
            parent=self,
        )
        dialog.exec()

    def _on_export_session(self) -> None:
        if not self._current_session_id:
            QMessageBox.information(self, "暂无数据", "尚无统计轮次可导出。")
            return
        ok, path, msg = exporter.export_session_excel(
            self._current_session_id, db_path=self.db_path
        )
        show_export_result(self, ok, path, msg, "本轮统计表导出")

    def _on_badge_clicked(self) -> None:
        if self._status == "abnormal":
            self._recover_backend()

    def _recover_backend(self) -> None:
        ok, msg = daemon.start_daemon_process(panel_open=True)
        if not ok:
            QMessageBox.critical(self, "恢复失败", f"后台采样恢复失败：{msg}")
            return
        aok, amsg = autostart.enable_autostart()
        if not aok:
            QMessageBox.warning(self, "开机自启", amsg)
        self.refresh_dashboard()

    def _on_master_toggled(self, checked: bool) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            if checked:
                self._turn_on()
            else:
                self._turn_off()
        finally:
            self._busy = False

    def _turn_on(self) -> None:
        """原子化开启：建轮次 → 启后台（伴随浮窗静默待命）→ 注册自启；失败回滚。"""
        try:
            db.start_new_session(db_path=self.db_path)
            ok, msg = daemon.start_daemon_process(panel_open=True)
            if not ok:
                db.close_active_session(db_path=self.db_path)
                self._set_toggle_quietly(False)
                QMessageBox.critical(
                    self, "启动失败", f"后台采样启动失败：{msg}\n本轮次已回滚关闭。"
                )
                self.refresh_dashboard()
                return
            aok, amsg = autostart.enable_autostart()
            if not aok:
                QMessageBox.warning(self, "开机自启", amsg)
        except Exception as exc:  # 外部进程/注册表调用，失败需反馈用户
            self._set_toggle_quietly(False)
            QMessageBox.critical(self, "启动异常", str(exc))
        self.refresh_dashboard()

    def _turn_off(self) -> None:
        """原子化关闭：确认 → 末次采样停机 → 写结束时间 → 取消自启。"""
        answer = QMessageBox.question(
            self,
            "确认关闭",
            "确定结束本轮统计并关闭后台常驻与开机自启吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._set_toggle_quietly(True)
            return
        try:
            daemon.stop_daemon_process()
            db.close_active_session(db_path=self.db_path)
            autostart.disable_autostart()
        except Exception as exc:  # 外部进程/注册表调用，失败需反馈用户
            QMessageBox.warning(self, "关闭异常", str(exc))
        self.refresh_dashboard()

    # ==================================================================
    # 生命周期：浮窗避让联动
    # ==================================================================
    @staticmethod
    def _notify_panel(visible: bool) -> None:
        threading.Thread(
            target=daemon.ipc_notify_panel, args=(visible,), daemon=True
        ).start()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._notify_panel(True)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                self._timer.stop()
                self._notify_panel(False)
            elif self.isVisible() and not self.isMinimized():
                self.refresh_dashboard()
                self._timer.start()
                self._notify_panel(True)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        try:
            daemon.ipc_notify_panel(False, timeout=0.35)
        except Exception:
            pass
        event.accept()

    def bring_to_front(self) -> None:
        """单实例 QLocalServer 唤起主面板并置顶激活。"""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
