#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrafficAudit V2.1 控制面板 QSS：由语义色板动态生成，昼夜两套完全协调。"""

from __future__ import annotations

from string import Template

from .theme import LIGHT_PALETTE

FONT_FAMILY = "Microsoft YaHei UI"
RADIUS = 10

# 兼容旧版本直接引用色值的代码
CANVAS = LIGHT_PALETTE["canvas"]
CARD = LIGHT_PALETTE["card"]
BORDER = LIGHT_PALETTE["border"]
TECH_BLUE = LIGHT_PALETTE["primary"]
TEAL = LIGHT_PALETTE["green"]
WARN_RED = LIGHT_PALETTE["danger"]
TEXT = LIGHT_PALETTE["text"]
TEXT_SUB = LIGHT_PALETTE["text_muted"]

_STYLE_TEMPLATE = Template(
    r"""
* {
    font-family: "$font_family";
    color: $text;
}

QWidget#CentralWidget {
    background: $canvas;
}

/* ---------- 卡片 ---------- */
QFrame#Card {
    background: $card;
    border: 1px solid $border;
    border-radius: ${radius}px;
}

QFrame#VLine {
    color: $border;
    background: $border;
    width: 1px;
    margin: 10px 4px;
}

QFrame[role="info"] {
    background: $info_bg;
    border: 1px solid $info_border;
    border-radius: 8px;
}

QFrame[role="result"] {
    background: $subtle_bg;
    border: 1px solid $info_border;
    border-radius: 8px;
}

/* ---------- 文本 ---------- */
QLabel#AppTitle {
    font-size: 21px;
    font-weight: 800;
    color: $primary;
}
QLabel#TimeBlueValue {
    font-size: 16px;
    font-weight: 700;
    color: $primary;
}
QLabel#TimeBlueValueCompact {
    font-size: 13px;
    font-weight: 700;
    color: $primary;
}
QLabel#StatusTime {
    font-size: 9px;
    color: $text_muted;
}
QLabel#SideTitle {
    font-size: 11px;
    font-weight: bold;
    color: $text;
}
QLabel#SectionTitle {
    font-size: 13px;
    font-weight: bold;
    color: $text;
}
QLabel#MetricTitle {
    font-size: 11px;
    color: $text_secondary;
}
QLabel#BigValue {
    font-size: 21px;
    font-weight: bold;
    color: $primary;
}
QLabel#SubtleLabel {
    font-size: 9px;
    color: $text_muted;
}
QLabel#SmallText {
    font-size: 10px;
    color: $text;
}
/* 中性辅助文字（小流量换算 ≈ xxx MB 等） */
QLabel#HintError {
    font-size: 9px;
    color: $danger;
}
QLabel#HintText {
    font-size: 9px;
    color: $danger;
}
QLabel#BadgeRunning {
    font-size: 10px;
    font-weight: bold;
    color: $badge_run_fg;
    background: $badge_run_bg;
    border-radius: 11px;
    padding: 3px 10px;
}
QLabel#BadgeStopped {
    font-size: 10px;
    font-weight: bold;
    color: $badge_stop_fg;
    background: $badge_stop_bg;
    border-radius: 11px;
    padding: 3px 10px;
}
QLabel#BadgeAbnormal {
    font-size: 10px;
    font-weight: bold;
    color: $badge_err_fg;
    background: $badge_err_bg;
    border-radius: 11px;
    padding: 3px 10px;
}

/* ---------- 按钮 ---------- */
QPushButton {
    font-size: 10px;
    padding: 4px 12px;
    border: 1px solid $border_strong;
    border-radius: 7px;
    background: $card;
    color: $text;
}
QPushButton:hover {
    border-color: $primary;
    background: $hover_bg;
}
QPushButton:pressed {
    background: $hover_bg;
    color: $primary_pressed;
}
QPushButton#PrimaryButton {
    background: $primary;
    border: 1px solid $primary;
    color: #FFFFFF;
    font-weight: bold;
}
QPushButton#PrimaryButton:hover {
    background: $primary_hover;
    border-color: $primary_hover;
}
QPushButton#PrimaryButton:pressed {
    background: $primary_pressed;
}
QPushButton#SecondaryButton {
    background: $btn_secondary_bg;
    border: 1px solid $btn_secondary_border;
    color: $btn_secondary_fg;
}
QPushButton#SecondaryButton:hover {
    background: $hover_bg;
}
QPushButton[role="quick"] {
    font-size: 9px;
    padding: 3px 8px;
    border-radius: 6px;
    border: 1px solid $border;
    color: $text_secondary;
    background: $subtle_bg;
}
QPushButton[role="quick"]:hover {
    color: $primary;
    border-color: $primary;
    background: $hover_bg;
}
QPushButton[role="segment"] {
    font-size: 9px;
    padding: 3px 10px;
    border-radius: 6px;
    background: $subtle_bg;
    color: $text_secondary;
    border: 1px solid $border;
}
QPushButton[role="segment"]:hover {
    background: $hover_bg;
    color: $primary;
}
QPushButton[role="segment"]:checked {
    background: $primary;
    border-color: $primary;
    color: #FFFFFF;
    font-weight: bold;
}

/* ---------- 输入控件 ---------- */
QDateEdit, QComboBox, QLineEdit {
    font-size: 10px;
    padding: 2px 6px;
    border: 1px solid $border_strong;
    border-radius: 6px;
    background: $card;
    color: $text;
    selection-background-color: $primary;
    selection-color: #FFFFFF;
}
QDateEdit:focus, QComboBox:focus, QLineEdit:focus {
    border-color: $primary;
}
QDateEdit::drop-down, QComboBox::drop-down {
    border: none;
    width: 16px;
}
QDateEdit QAbstractItemView, QComboBox QAbstractItemView {
    border: 1px solid $border;
    border-radius: 6px;
    background: $card;
    color: $text;
    selection-background-color: $info_border;
    selection-color: $text;
}
QCalendarWidget {
    background: $card;
    color: $text;
}
QCalendarWidget QWidget {
    background: $card;
    color: $text;
}
QCalendarWidget QToolButton {
    color: $text;
    background: $subtle_bg;
    border: 1px solid $border;
    border-radius: 4px;
}
QCalendarWidget QMenu {
    background: $card;
    color: $text;
}
QCalendarWidget QSpinBox {
    background: $card;
    color: $text;
}
QCalendarWidget QTableView {
    background: $card;
    alternate-background-color: $table_alt;
    gridline-color: $grid;
    selection-background-color: $primary;
    selection-color: #FFFFFF;
}
QCheckBox {
    font-size: 10px;
    color: $text;
    spacing: 6px;
}
QCheckBox::indicator {
    width: 13px;
    height: 13px;
    border: 1px solid $border_strong;
    border-radius: 3px;
    background: $card;
}
QCheckBox::indicator:checked {
    background: $primary;
    border-color: $primary;
}

/* ---------- 表格 ---------- */
QTableWidget {
    font-size: 9px;
    background: $card;
    alternate-background-color: $table_alt;
    gridline-color: $grid;
    border: 1px solid $border;
    border-radius: 6px;
    selection-background-color: $info_border;
    selection-color: $text;
}
QHeaderView::section {
    background: $subtle_bg;
    color: $text_secondary;
    font-size: 9px;
    font-weight: bold;
    padding: 4px 6px;
    border: none;
    border-bottom: 1px solid $border;
}
QTableWidget::item {
    padding: 2px 4px;
    border-bottom: 1px solid $grid;
    color: $text;
}

/* ---------- 滚动条 ---------- */
QScrollBar:vertical {
    background: $subtle_bg;
    width: 9px;
    margin: 0px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: $border_strong;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: $primary;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: $subtle_bg;
    height: 8px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: $border_strong;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: $primary;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
}

/* ---------- 弹窗与提示 ---------- */
QDialog, QMessageBox {
    background: $card;
    color: $text;
}
QMessageBox QLabel {
    color: $text;
}
QToolTip {
    background: $card;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 10px;
}
"""
)


def build_stylesheet(palette: dict[str, str]) -> str:
    """根据语义色板生成完整 QSS。"""
    values = dict(palette)
    return _STYLE_TEMPLATE.substitute(
        values, font_family=FONT_FAMILY, radius=str(RADIUS)
    )


APP_STYLESHEET = build_stylesheet(LIGHT_PALETTE)
