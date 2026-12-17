#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TrafficAudit 统一入口。

用法：
  python main.py                                    启动/唤起 PySide6 控制面板（单实例）
  pythonw main.py --daemon                          启动无窗口后台常驻采样服务（含伴随浮窗）
  pythonw main.py --float [--hidden]                启动桌面极简浮窗（由后台托管）
  python main.py --status                           命令行查看当前轮次与后台状态
  python main.py --export-session                   命令行导出当前/最近轮次按小时流量统计表
  python main.py --export-range START END           命令行导出自定义区间按小时流量统计表
"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time


def _configure_utf8_stdio() -> None:
    """避免英文 Windows 环境下命令行重定向输出中文时报 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


_configure_utf8_stdio()

# 确保以任意工作目录启动时均可找到同目录模块
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from constants import (
    APP_NAME,
    GB,
    PANEL_LOCAL_SERVER_NAME,
    RESOURCE_DIR,
    SAMPLING_INTERVAL,
)
import db


PANEL_MUTEX_NAME = "Local\\TrafficAudit_MainPanel_SingleInstance_Mutex"
ERROR_ALREADY_EXISTS = 183


def _acquire_panel_mutex() -> tuple[int | None, bool]:
    """通过 Windows 内核级命名互斥锁，从进程入口彻底杜绝同时打开两个控制面板。"""
    if sys.platform != "win32":
        return None, True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, PANEL_MUTEX_NAME)
    last_err = ctypes.get_last_error()
    if not handle:
        return None, True
    if last_err == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None, False
    return int(handle), True


def _release_panel_mutex(handle: int | None) -> None:
    if handle and sys.platform == "win32":
        try:
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(handle))
        except Exception:
            pass


def _try_activate_existing_panel() -> bool:
    """若已有控制面板在运行，通知其置顶激活并返回 True，防止重复多开。"""
    from PySide6.QtNetwork import QLocalSocket

    sock = QLocalSocket()
    sock.connectToServer(PANEL_LOCAL_SERVER_NAME)
    if sock.waitForConnected(200):
        sock.write(b"ACTIVATE")
        sock.flush()
        sock.waitForBytesWritten(200)
        sock.disconnectFromServer()
        return True
    return False


def launch_gui() -> int:
    # 第一时间抢占内核互斥锁，避免连点浮窗或双击快捷方式引发初始化竞态多开
    mutex_handle, acquired = _acquire_panel_mutex()
    if not acquired:
        from PySide6.QtCore import QCoreApplication

        _app = QCoreApplication(sys.argv)
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            if _try_activate_existing_panel():
                break
            time.sleep(0.12)
        return 0

    try:
        db.init_db()
        from PySide6.QtGui import QFont, QIcon
        from PySide6.QtNetwork import QLocalServer
        from PySide6.QtWidgets import QApplication
        from ui.main_window import MainWindow
        from ui.styles import build_stylesheet
        from ui.theme import ThemeManager

        app = QApplication(sys.argv)
        app.setApplicationName(APP_NAME)
        icon_path = os.path.join(RESOURCE_DIR, "app.ico")
        if os.path.exists(icon_path):
            app.setWindowIcon(QIcon(icon_path))
        app.setStyle("Fusion")
        font = QFont("Microsoft YaHei UI", 9)
        app.setFont(font)

        theme_manager = ThemeManager(parent=app)
        app.setStyleSheet(build_stylesheet(theme_manager.palette))

        window = MainWindow(theme_manager=theme_manager)

        # 注册单实例本地监听，接收来自桌面浮窗或重复双击的唤起信号
        QLocalServer.removeServer(PANEL_LOCAL_SERVER_NAME)
        server = QLocalServer(window)
        if server.listen(PANEL_LOCAL_SERVER_NAME):
            def _on_new_conn() -> None:
                while server.hasPendingConnections():
                    conn = server.nextPendingConnection()
                    if conn is None:
                        continue
                    conn.waitForReadyRead(100)
                    conn.readAll()
                    conn.disconnectFromServer()
                    window.bring_to_front()

            server.newConnection.connect(_on_new_conn)

        window.show()
        rc = app.exec()
        server.close()
        QLocalServer.removeServer(PANEL_LOCAL_SERVER_NAME)
        return rc
    finally:
        _release_panel_mutex(mutex_handle)


def print_status() -> int:
    import autostart
    import daemon

    db.init_db()
    health = daemon.ipc_health()
    latest = db.get_latest_session()
    print(f"后台采样   : {'运行中 (PID=' + str(health['pid']) + ')' if health else '未运行'}")
    print(f"开机自启   : {'已开启' if autostart.is_autostart_enabled() else '已关闭'}")
    if latest:
        summary = db.get_session_summary(int(latest["id"]))
        print(f"最近轮次   : #{latest['id']} ({latest['status']})")
        print(f"开始时间   : {latest['start_time']}")
        if latest["status"] != "active" and latest.get("end_time"):
            print(f"关闭时间   : {latest['end_time']}")
        if summary:
            print(
                f"本轮总用量 : {summary['total_bytes'] / GB:.3f} GB "
                f"(下载 {summary['recv_bytes'] / GB:.3f} GB / 上传 {summary['sent_bytes'] / GB:.3f} GB)"
            )
    else:
        print("最近轮次   : 暂无记录")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} - 本机全流量统计工具")
    parser.add_argument("--daemon", action="store_true", help="启动后台常驻采样服务")
    parser.add_argument("--panel-open", action="store_true", help="内部参数：启动后台时主面板处于打开状态")
    parser.add_argument("--no-float", action="store_true", help="内部参数：后台不自动拉起浮窗（用于无头测试）")
    parser.add_argument("--float", dest="run_float", action="store_true", help="启动桌面极简浮窗")
    parser.add_argument("--hidden", action="store_true", help="内部参数：浮窗静默待命（主面板关闭后渐显）")
    parser.add_argument("--interval", type=int, default=SAMPLING_INTERVAL, help="采样间隔秒数（默认 60）")
    parser.add_argument("--status", action="store_true", help="命令行查看当前状态")
    parser.add_argument("--export-session", action="store_true", help="导出当前/最近轮次按小时流量统计表")
    parser.add_argument(
        "--export-range",
        nargs=2,
        metavar=("START", "END"),
        help='导出自定义区间按小时流量统计表，如 "2026/12/09 12:00" "2026/12/11 16:00"',
    )

    args = parser.parse_args()

    if args.daemon:
        import daemon

        return daemon.run_daemon(
            interval=args.interval,
            panel_open=args.panel_open,
            spawn_float=not args.no_float,
        )

    if args.run_float:
        from ui.float_window import run_float_window

        return run_float_window(start_hidden=args.hidden)

    if args.status:
        return print_status()

    if args.export_session:
        import exporter

        db.init_db()
        latest = db.get_latest_session()
        if not latest:
            print("暂无可导出的统计轮次。")
            return 1
        ok, path, msg = exporter.export_session_excel(int(latest["id"]))
        print(f"{msg}" + (f": {path}" if ok and path else ""))
        return 0 if ok else 1

    if args.export_range:
        import exporter

        db.init_db()
        latest = db.get_latest_session()
        sid = int(latest["id"]) if latest else None
        ok, path, msg = exporter.export_range_excel(
            args.export_range[0], args.export_range[1], session_id=sid
        )
        print(f"{msg}" + (f": {path}" if ok and path else ""))
        return 0 if ok else 1

    return launch_gui()


if __name__ == "__main__":
    sys.exit(main())
