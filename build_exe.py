#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TrafficAudit 单文件 EXE 构建脚本。
功能：
  1. 用 PySide6 绘制精致的多分辨率 app.ico 图标（圆角科技蓝底 + 白色/青绿流量柱状徽标）。
  2. 调用 PyInstaller --onefile --noconsole 打包为单个 TrafficAudit.exe，
     精准排除未使用的 QtWebEngine / QtPdf / Qt3D / QtMultimedia 等重型模块控制体积。
  3. 输出至同目录 TrafficAudit.exe，并清理临时构建目录。
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys


def _configure_utf8_stdio() -> None:
    """避免英文 Windows 环境下 stdout/stderr 默认 cp1252 导致打印中文时报 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


_configure_utf8_stdio()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(BASE_DIR, "app.ico")
BUILD_DIR = os.path.join(BASE_DIR, "_pyi_build")
DIST_DIR = os.path.join(BASE_DIR, "_pyi_dist")
TARGET_EXE = os.path.join(BASE_DIR, "TrafficAudit.exe")

# 排除未用到的重型 Qt 与无关库，防止单文件体积膨胀到 200MB+
EXCLUDES = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtQml",
    "PySide6.QtQmlModels",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtSql",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPrintSupport",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtXml",
    "PySide6.QtHttpServer",
    "PySide6.QtSpatialAudio",
    "tkinter",
    "matplotlib",
    "numpy",
    "pandas",
    "scipy",
    "PIL",
    "unittest",
    "pydoc",
    "doctest",
]


def generate_app_icon(ico_path: str) -> None:
    """生成包含 16/32/48/64/256 多尺寸 PNG 帧的 Windows 标准 .ico 图标。"""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath

    app = QGuiApplication.instance() or QGuiApplication([])
    _ = app

    sizes = (16, 32, 48, 64, 256)
    png_frames: list[tuple[int, bytes]] = []

    for sz in sizes:
        img = QImage(sz, sz, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pad = sz * 0.06
        rect = QRectF(pad, pad, sz - 2 * pad, sz - 2 * pad)
        radius = sz * 0.22

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor("#2563EB"))
        grad.setColorAt(1.0, QColor("#1D4ED8"))
        bg = QPainterPath()
        bg.addRoundedRect(rect, radius, radius)
        p.fillPath(bg, grad)

        # 三根阶梯流量柱（左低中右高，顶部点缀青绿上传色块）
        bar_w = sz * 0.145
        gap = sz * 0.085
        start_x = (sz - (bar_w * 3 + gap * 2)) / 2.0
        base_y = sz * 0.77
        bar_specs = [
            (0.28, False),
            (0.42, False),
            (0.56, True),
        ]
        for idx, (ratio, accent_top) in enumerate(bar_specs):
            x = start_x + idx * (bar_w + gap)
            h = sz * ratio
            y = base_y - h
            r = max(1.5, bar_w * 0.28)
            bar_path = QPainterPath()
            bar_path.addRoundedRect(QRectF(x, y, bar_w, h), r, r)
            p.fillPath(bar_path, QColor("#FFFFFF"))
            if accent_top:
                cap_h = h * 0.30
                cap_path = QPainterPath()
                cap_path.addRoundedRect(QRectF(x, y, bar_w, cap_h), r, r)
                p.fillPath(cap_path, QColor("#34D399"))

        p.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        png_frames.append((sz, bytes(buf.data())))
        buf.close()

    # 按 Windows ICO 规范打包（PNG 压缩帧）
    header = struct.pack("<HHH", 0, 1, len(png_frames))
    offset = 6 + 16 * len(png_frames)
    entries = bytearray()
    payload = bytearray()
    for sz, data in png_frames:
        dim = 0 if sz >= 256 else sz
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)

    with open(ico_path, "wb") as f:
        f.write(header)
        f.write(entries)
        f.write(payload)
    print(f"图标已生成: {ico_path} ({os.path.getsize(ico_path)} bytes)")


def build() -> int:
    generate_app_icon(ICON_PATH)

    for d in (BUILD_DIR, DIST_DIR):
        if os.path.exists(d):
            shutil.rmtree(d, ignore_errors=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--name",
        "TrafficAudit",
        "--icon",
        ICON_PATH,
        "--add-data",
        f"{ICON_PATH};.",
        "--workpath",
        BUILD_DIR,
        "--distpath",
        DIST_DIR,
        "--specpath",
        BUILD_DIR,
        "--collect-submodules",
        "ui",
    ]
    for mod in EXCLUDES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(os.path.join(BASE_DIR, "main.py"))

    print("开始 PyInstaller 单文件构建...")
    proc = subprocess.run(cmd, cwd=BASE_DIR)
    if proc.returncode != 0:
        print(f"构建失败，退出码: {proc.returncode}")
        return proc.returncode

    built_exe = os.path.join(DIST_DIR, "TrafficAudit.exe")
    if not os.path.exists(built_exe):
        print("未找到构建产物 TrafficAudit.exe")
        return 1

    shutil.copy2(built_exe, TARGET_EXE)
    size_mb = os.path.getsize(TARGET_EXE) / (1024 * 1024)
    print(f"构建成功: {TARGET_EXE} ({size_mb:.1f} MB)")

    # 清理临时中间目录
    for d in (BUILD_DIR, DIST_DIR):
        shutil.rmtree(d, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(build())
