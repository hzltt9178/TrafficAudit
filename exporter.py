#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrafficAudit 按小时 Excel 流量统计表导出。"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import db
from constants import DB_PATH, GB, REPORT_DIR

_HEADERS = [
    "时段（小时）",
    "本机下载(GB)",
    "本机上传(GB)",
    "本机合计(GB)",
]

_HEAD_FILL = PatternFill("solid", fgColor="2F5496")
_HEAD_FONT = Font(color="FFFFFF", bold=True)
_THIN = Side(style="thin", color="BBBBBB")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)

_WIDTHS = [30, 16, 16, 16]


def _display_width(text: str) -> int:
    """估算文本显示宽度（宽字符按 2 计），用于自适应合并标题行高。"""
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _file_tag(text: str) -> str:
    """把时间文本转成适合文件名的短标签。"""
    try:
        return db._parse_dt(text).strftime("%Y%m%d_%H%M")
    except (ValueError, TypeError):
        safe = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in str(text))
        return safe[:32] or "unknown"


def _build_workbook(
    rows: list[dict[str, Any]], title_text: str, note_text: str
) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "小时流量表"

    ws.merge_cells("A1:D1")
    ws["A1"] = title_text
    ws["A1"].font = Font(bold=True, size=12)
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 34 if _display_width(title_text) > 64 else 24

    ws.merge_cells("A2:D2")
    ws["A2"] = note_text
    ws["A2"].font = Font(size=9, color="666666")
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[2].height = 28 if _display_width(note_text) > 84 else 20

    for col, header in enumerate(_HEADERS, 1):
        cell = ws.cell(row=3, column=col, value=header)
        cell.fill = _HEAD_FILL
        cell.font = _HEAD_FONT
        cell.alignment = Alignment(horizontal="center")
        cell.border = _BORDER

    for offset, row in enumerate(rows):
        r = 4 + offset
        ws.cell(row=r, column=1, value=row.get("label", ""))
        ws.cell(row=r, column=2, value=round(float(row.get("recv_bytes", 0)) / GB, 3))
        ws.cell(row=r, column=3, value=round(float(row.get("sent_bytes", 0)) / GB, 3))
        ws.cell(row=r, column=4, value=round(float(row.get("total_bytes", 0)) / GB, 3))

        for col in range(1, 5):
            cell = ws.cell(row=r, column=col)
            cell.border = _BORDER
            cell.alignment = Alignment(horizontal="center")
        for col in (2, 3, 4):
            ws.cell(row=r, column=col).number_format = "0.000"

    last = 3 + len(rows)
    if rows:
        total_row = last + 1
        ws.cell(row=total_row, column=1, value="合计")
        for col, letter in ((2, "B"), (3, "C"), (4, "D")):
            ws.cell(
                row=total_row,
                column=col,
                value=f"=SUM({letter}4:{letter}{last})",
            )
        for col in range(1, 5):
            cell = ws.cell(row=total_row, column=col)
            cell.font = Font(bold=True)
            cell.border = _BORDER
            cell.alignment = Alignment(horizontal="center")
        for col in (2, 3, 4):
            ws.cell(row=total_row, column=col).number_format = "0.000"

    for idx, width in enumerate(_WIDTHS, 1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A4"
    return wb


def _save(wb: Workbook, output_path: str | None, default_path: str) -> str:
    target = output_path or default_path
    parent = os.path.dirname(os.path.abspath(target))
    os.makedirs(parent, exist_ok=True)
    wb.save(target)
    return target


def export_session_excel(
    session_id: int,
    output_path: str | None = None,
    now_dt: datetime | None = None,
    db_path: str = DB_PATH,
) -> tuple[bool, str, str]:
    """导出某一轮次的按小时流量统计表（截断至上一完整小时）。"""
    hourly = db.get_hourly_usage_for_session(session_id, now_dt=now_dt, db_path=db_path)
    if not hourly.get("has_data"):
        return (
            False,
            "",
            f"当前轮次尚未产生完整小时数据，请在 {hourly.get('next_export_time', '')} 之后导出",
        )

    rows = hourly["rows"]
    start_tag = _file_tag(hourly.get("start_time", ""))
    end_tag = _file_tag(hourly.get("cutoff_time", ""))
    default_path = os.path.join(
        REPORT_DIR, f"流量统计_本轮_{start_tag}_至_{end_tag}.xlsx"
    )
    title = (
        f"本机流量统计表  |  轮次 #{session_id}  |  "
        f"{hourly.get('first_hour_label', '')} 至 {hourly.get('last_hour_label', '')}"
    )
    note = (
        "说明：每行一个完整小时（首小时如非整点起步会标注实际起算时间），"
        "单位为 GB（按 1024^3 字节换算）。"
    )
    wb = _build_workbook(rows, title, note)
    saved = _save(wb, output_path, default_path)
    return True, saved, f"已导出 {len(rows)} 小时数据"


def export_range_excel(
    start_dt_str: str,
    end_dt_str: str,
    output_path: str | None = None,
    session_id: int | None = None,
    db_path: str = DB_PATH,
) -> tuple[bool, str, str]:
    """导出自定义整点区间的按小时流量统计表（传入 session_id 时仅导出该轮次）。"""
    try:
        start_dt = db._parse_dt(start_dt_str)
        end_dt = db._parse_dt(end_dt_str)
    except ValueError as exc:
        return False, "", f"时间格式无效: {exc}"
    if end_dt <= start_dt:
        return False, "", "结束时间必须晚于开始时间"

    usage = db.query_range_usage(
        start_dt_str, end_dt_str, session_id=session_id, db_path=db_path
    )
    rows = usage["hourly_rows"]
    start_tag = _file_tag(usage["start_display"])
    end_tag = _file_tag(usage["end_display"])
    default_path = os.path.join(
        REPORT_DIR, f"流量统计_区间_{start_tag}_至_{end_tag}.xlsx"
    )
    title = (
        f"本机流量统计表  |  自定义区间  |  "
        f"{usage['start_display']} 至 {usage['end_display']}"
    )
    note = "说明：每行一个整点小时（左闭右开），单位为 GB（按 1024^3 字节换算）。"
    wb = _build_workbook(rows, title, note)
    saved = _save(wb, output_path, default_path)
    return True, saved, f"已导出 {len(rows)} 小时数据"
