#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TrafficAudit 2.0 独立无窗口后台常驻采样进程 + 本地 HTTP/JSON IPC 服务。

职责：
  1. 绑定 127.0.0.1:47821（SO_EXCLUSIVEADDRUSE 单实例锁），同时对外提供本地 IPC：
       GET  /health      健康检查与当前轮次状态
       POST /sample_now  触发立即采样落盘
       POST /stop        执行末次采样并优雅停机
  2. 每 60 秒调用 net_collector.collect_nic_readings() 采集全部网卡并写入 SQLite。
  3. 提供控制面板调用的客户端工具函数：启停后台进程、兼容清理旧版 V1 采样进程。
"""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import psutil

from autostart import get_clean_subprocess_env, get_launch_command
from constants import (
    BASE_DIR,
    DB_PATH,
    FLOAT_IPC_PORT,
    IPC_HOST,
    IPC_PORT,
    LOG_PATH,
    MB,
    SAMPLING_INTERVAL,
)
import db
from net_collector import collect_nic_readings


def _setup_logger() -> logging.Logger:
    logger = logging.getLogger("traffic_audit.daemon")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = RotatingFileHandler(
        LOG_PATH,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    return logger


class ExclusiveHTTPServer(ThreadingHTTPServer):
    """Windows 下使用 SO_EXCLUSIVEADDRUSE 确保严格单实例。"""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


class DaemonRuntime:
    def __init__(
        self,
        interval: int = SAMPLING_INTERVAL,
        db_path: str = DB_PATH,
        panel_open: bool = False,
        spawn_float: bool = True,
    ) -> None:
        self.interval = max(10, int(interval))
        self.db_path = db_path
        self.panel_visible = bool(panel_open)
        self.spawn_float = bool(spawn_float)
        self.logger = _setup_logger()
        self.stop_event = threading.Event()
        self.sample_lock = threading.Lock()
        self.started_monotonic = time.monotonic()
        self.started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.last_sample_ts: str | None = None
        self.session_id: int | None = None
        self.session_start_time: str | None = None
        self.httpd: ExclusiveHTTPServer | None = None

    def ensure_session(self) -> tuple[int, bool]:
        """确保存在活跃轮次，返回 (session_id, is_brand_new_baseline)。"""
        active = db.get_active_session(self.db_path)
        if active is None:
            active = db.start_new_session(db_path=self.db_path)
            self.session_id = int(active["id"])
            self.session_start_time = str(active["start_time"])
            return self.session_id, True

        self.session_id = int(active["id"])
        self.session_start_time = str(active["start_time"])
        summary = db.get_session_summary(self.session_id, self.db_path)
        is_fresh = (summary is None) or (int(summary.get("sample_count", 0)) == 0)
        return self.session_id, is_fresh

    def do_sample(self, baseline_only: bool = False) -> dict[str, Any]:
        with self.sample_lock:
            active = db.get_active_session(self.db_path)
            if active is None:
                return {"ok": False, "error": "no active session"}
            self.session_id = int(active["id"])
            self.session_start_time = str(active["start_time"])

            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            boot_time, readings = collect_nic_readings(ts)
            d_recv, d_sent = db.record_samples(
                session_id=self.session_id,
                ts=ts,
                boot_time=boot_time,
                nic_readings=readings,
                baseline_only=baseline_only,
                db_path=self.db_path,
            )
            self.last_sample_ts = ts
            if baseline_only:
                self.logger.info(
                    "轮次 #%s 建立初始基线，共检测 %d 张网卡",
                    self.session_id,
                    len(readings),
                )
            else:
                self.logger.info(
                    "轮次 #%s +下载 %.2f MB  +上传 %.2f MB（活跃网卡 %d）",
                    self.session_id,
                    d_recv / MB,
                    d_sent / MB,
                    sum(1 for r in readings if r["is_up"]),
                )
            return {
                "ok": True,
                "ts": ts,
                "session_id": self.session_id,
                "delta_recv": d_recv,
                "delta_sent": d_sent,
                "baseline_only": baseline_only,
            }

    def health_payload(self) -> dict[str, Any]:
        return {
            "ok": True,
            "version": "2.1",
            "pid": os.getpid(),
            "session_id": self.session_id,
            "session_start_time": self.session_start_time,
            "started_at": self.started_at,
            "last_sample_ts": self.last_sample_ts,
            "uptime_sec": int(time.monotonic() - self.started_monotonic),
            "panel_visible": self.panel_visible,
        }

    def set_panel_visible(self, visible: bool) -> None:
        self.panel_visible = bool(visible)
        path = "/hide" if self.panel_visible else "/show"
        threading.Thread(
            target=_float_ipc_request, args=("POST", path, 0.8), daemon=True
        ).start()

    def _spawn_float_window(self) -> None:
        if not self.spawn_float:
            return
        if _is_port_occupied(FLOAT_IPC_PORT):
            # 浮窗已在运行，按当前面板状态同步显示/隐藏
            self.set_panel_visible(self.panel_visible)
            return
        cmd = get_launch_command("--float", *(["--hidden"] if self.panel_visible else []))
        creation_flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
        try:
            subprocess.Popen(
                cmd,
                cwd=BASE_DIR,
                env=get_clean_subprocess_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=creation_flags,
            )
            self.logger.info("已拉起桌面浮窗 (panel_visible=%s)", self.panel_visible)
        except Exception as exc:
            self.logger.warning("拉起桌面浮窗失败: %s", exc)

    def request_stop(self) -> None:
        try:
            _float_ipc_request("POST", "/quit", timeout=1.0)
        except Exception:
            pass
        try:
            self.do_sample(baseline_only=False)
        except Exception as exc:
            self.logger.warning("停机前末次采样异常: %s", exc)
        self.stop_event.set()
        if self.httpd is not None:
            threading.Thread(target=self.httpd.shutdown, daemon=True).start()

    def _make_handler(self):
        runtime = self

        class IPCHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, data: dict[str, Any]) -> None:
                raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path == "/health":
                    self._send_json(200, runtime.health_payload())
                else:
                    self._send_json(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:
                if self.path == "/sample_now":
                    try:
                        res = runtime.do_sample(baseline_only=False)
                        self._send_json(200, res)
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": str(exc)})
                elif self.path == "/panel_visible":
                    runtime.set_panel_visible(True)
                    self._send_json(200, {"ok": True, "panel_visible": True})
                elif self.path == "/panel_hidden":
                    runtime.set_panel_visible(False)
                    self._send_json(200, {"ok": True, "panel_visible": False})
                elif self.path == "/stop":
                    self._send_json(200, {"ok": True, "stopping": True})
                    threading.Thread(target=runtime.request_stop, daemon=True).start()
                else:
                    self._send_json(404, {"ok": False, "error": "not found"})

        return IPCHandler

    def run(self) -> int:
        db.init_db(self.db_path)

        try:
            self.httpd = ExclusiveHTTPServer((IPC_HOST, IPC_PORT), self._make_handler())
        except OSError as exc:
            self.logger.info("端口 %d 已被占用，已有采样实例在运行，本次退出 (%s)", IPC_PORT, exc)
            return 0

        server_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        server_thread.start()

        sid, is_fresh = self.ensure_session()
        self.logger.info(
            "后台采样启动 PID=%d 轮次=#%s 间隔=%ds 首次建基线=%s",
            os.getpid(),
            sid,
            self.interval,
            is_fresh,
        )

        try:
            self.do_sample(baseline_only=is_fresh)
        except Exception as exc:
            self.logger.exception("首次采样失败: %s", exc)

        # 启动伴随桌面浮窗
        self._spawn_float_window()

        try:
            while not self.stop_event.wait(self.interval):
                try:
                    self.do_sample(baseline_only=False)
                except Exception as exc:
                    self.logger.exception("定时采样异常: %s", exc)
        except KeyboardInterrupt:
            self.logger.info("收到 KeyboardInterrupt，准备退出")
        finally:
            try:
                if self.httpd is not None:
                    self.httpd.shutdown()
                    self.httpd.server_close()
            except Exception:
                pass
            self.logger.info("后台采样进程已停止 PID=%d", os.getpid())
        return 0


def run_daemon(
    interval: int = SAMPLING_INTERVAL,
    db_path: str = DB_PATH,
    panel_open: bool = False,
    spawn_float: bool = True,
) -> int:
    return DaemonRuntime(
        interval=interval,
        db_path=db_path,
        panel_open=panel_open,
        spawn_float=spawn_float,
    ).run()


# ==================== IPC 客户端与进程控制辅助函数 ====================

def _http_ipc_request(port: int, method: str, path: str, timeout: float = 1.5) -> dict[str, Any] | None:
    url = f"http://{IPC_HOST}:{port}{path}"
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
    # 明确绕过系统代理，确保直连 127.0.0.1
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def _ipc_request(method: str, path: str, timeout: float = 1.5) -> dict[str, Any] | None:
    return _http_ipc_request(IPC_PORT, method, path, timeout=timeout)


def _float_ipc_request(method: str, path: str, timeout: float = 1.0) -> dict[str, Any] | None:
    return _http_ipc_request(FLOAT_IPC_PORT, method, path, timeout=timeout)


def ipc_notify_panel(visible: bool, timeout: float = 0.6) -> None:
    """通知后台主面板显示/隐藏状态，驱动浮窗自动渐隐避让或渐显回归。"""
    path = "/panel_visible" if visible else "/panel_hidden"
    _ipc_request("POST", path, timeout=timeout)


def ipc_notify_float_theme(timeout: float = 0.6) -> None:
    """通知浮窗立即同步最新主题模式并触发渐变。"""
    _float_ipc_request("POST", "/theme_changed", timeout=timeout)


def ipc_health(timeout: float = 1.2) -> dict[str, Any] | None:
    res = _ipc_request("GET", "/health", timeout=timeout)
    if isinstance(res, dict) and res.get("ok"):
        return res
    return None


def ipc_sample_now(timeout: float = 3.0) -> dict[str, Any] | None:
    return _ipc_request("POST", "/sample_now", timeout=timeout)


def ipc_stop(timeout: float = 4.0) -> bool:
    res = _ipc_request("POST", "/stop", timeout=timeout)
    return bool(isinstance(res, dict) and res.get("ok"))


def _is_port_occupied(port: int) -> bool:
    """用尝试绑定端口的方式精准判定端口是否被占用。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        s.bind((IPC_HOST, port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def is_port_occupied() -> bool:
    return _is_port_occupied(IPC_PORT)


def terminate_legacy_daemon() -> bool:
    """
    若旧版 V1 traffic_audit.py daemon 占用着 47821 端口（不支持 HTTP IPC），
    先结束可能自动重启它的旧版计划任务，再精准结束旧采样进程并等待端口释放。
    """
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.run(
            ["schtasks", "/end", "/tn", "TrafficAudit"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=5,
            creationflags=creation_flags,
        )
    except Exception:
        pass

    killed = False
    my_pid = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if proc.info["pid"] == my_pid:
                continue
            cmdline = proc.info.get("cmdline") or []
            joined = " ".join(cmdline).lower()
            if "traffic_audit.py" in joined and "daemon" in joined:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except psutil.TimeoutExpired:
                    proc.kill()
                killed = True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if killed:
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and is_port_occupied():
            time.sleep(0.15)
    return not is_port_occupied()


def start_daemon_process(timeout: float = 6.0, panel_open: bool = False) -> tuple[bool, str]:
    """启动无窗口独立后台采样进程并等待 /health 就绪。"""
    health = ipc_health(timeout=1.0)
    if health:
        if panel_open:
            ipc_notify_panel(True)
        return True, f"后台采样已在运行 (PID={health.get('pid')})"

    if is_port_occupied():
        if not terminate_legacy_daemon():
            return False, f"端口 {IPC_PORT} 被其他未知程序占用，无法启动后台服务"

    cmd = get_launch_command("--daemon", *(["--panel-open"] if panel_open else []))
    creation_flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    try:
        subprocess.Popen(
            cmd,
            cwd=BASE_DIR,
            env=get_clean_subprocess_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creation_flags,
        )
    except Exception as exc:
        return False, f"启动后台进程失败: {exc}"

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.25)
        h = ipc_health(timeout=0.8)
        if h:
            return True, f"后台采样已启动 (PID={h.get('pid')})"

    return False, "后台进程启动超时，请检查 daemon.log"


def stop_daemon_process(timeout: float = 6.0) -> tuple[bool, str]:
    """优雅停止后台采样进程（先做末次采样落盘），超时兜底清理。"""
    health = ipc_health(timeout=1.0)
    if health:
        pid = health.get("pid")
        ipc_stop(timeout=3.0)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not is_port_occupied():
                return True, "后台采样已优雅停止"
            time.sleep(0.2)
        # 兜底结束该 PID
        if pid:
            try:
                p = psutil.Process(int(pid))
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                pass
        if not is_port_occupied():
            return True, "后台采样已停止"
        return False, "后台采样进程未能及时释放端口"

    if is_port_occupied():
        if terminate_legacy_daemon():
            return True, "已停止旧版后台采样进程"
        return False, f"端口 {IPC_PORT} 被未知程序占用"

    return True, "后台采样未在运行"
