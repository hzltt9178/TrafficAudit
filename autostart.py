#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Windows 开机自启统一管理模块。

- 统一使用 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\\TrafficAudit
  注册当前用户开机自启（无需管理员权限，无 UAC 弹窗），指向 pythonw.exe main.py --daemon。
- 同步清理旧版遗留的 Windows 计划任务 "TrafficAudit"，避免关闭开关后电脑重启仍被旧计划任务拉起。
"""

from __future__ import annotations

import os
import subprocess
import sys
import winreg

from constants import BASE_DIR, IS_FROZEN, LEGACY_TASK_NAME, RUN_KEY

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"

_PYI_ENV_KEYS = (
    "_MEIPASS2",
    "_PYI_ARCHIVE_FILE",
    "_PYI_APPLICATION_HOME_DIR",
    "_PYI_PARENT_PROCESS_LEVEL",
    "_PYI_SPLASH_IPC",
)


def get_pythonw_path() -> str:
    """定位当前 Python 环境对应的 pythonw.exe（无控制台窗口）；打包态返回 exe 自身。"""
    exe = os.path.abspath(sys.executable)
    if IS_FROZEN:
        return exe
    directory, name = os.path.split(exe)
    if name.lower() == "python.exe":
        pyw = os.path.join(directory, "pythonw.exe")
        if os.path.exists(pyw):
            return pyw
    if name.lower() == "pythonw.exe":
        return exe
    pyw = exe.lower().replace("python.exe", "pythonw.exe")
    return pyw if os.path.exists(pyw) else exe


def get_launch_command(*extra_args: str) -> list[str]:
    """返回启动自身（源码 pythonw main.py 或打包后的 TrafficAudit.exe）的完整参数列表。"""
    if IS_FROZEN:
        return [os.path.abspath(sys.executable), *extra_args]
    return [get_pythonw_path(), os.path.join(BASE_DIR, "main.py"), *extra_args]


def get_clean_subprocess_env() -> dict[str, str]:
    """清理 PyInstaller 单文件父进程环境变量，确保独立子进程各自解压运行互不干扰。"""
    env = os.environ.copy()
    if IS_FROZEN:
        for k in _PYI_ENV_KEYS:
            env.pop(k, None)
    return env


def build_daemon_command() -> str:
    parts = get_launch_command("--daemon")
    if len(parts) >= 2 and parts[1].endswith(".py"):
        return f'"{parts[0]}" "{parts[1]}" ' + " ".join(parts[2:])
    return f'"{parts[0]}" ' + " ".join(parts[1:])


def _delete_legacy_scheduled_task() -> tuple[bool, str]:
    """清理旧版手动创建的 Windows 计划任务 TrafficAudit（如存在）。"""
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        q = subprocess.run(
            ["schtasks", "/query", "/tn", LEGACY_TASK_NAME],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=8,
            creationflags=creation_flags,
        )
        if q.returncode != 0:
            return True, "无旧版计划任务"
        d = subprocess.run(
            ["schtasks", "/delete", "/tn", LEGACY_TASK_NAME, "/f"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=8,
            creationflags=creation_flags,
        )
        if d.returncode == 0:
            return True, "已清理旧版计划任务"
        err = (d.stderr or d.stdout or "").strip()
        return False, f"旧版计划任务清理失败（可能需要管理员权限）: {err}"
    except Exception as exc:
        return False, f"检查旧版计划任务异常: {exc}"


def is_autostart_enabled() -> bool:
    """检查当前注册表开机自启项是否已开启并指向本程序（兼容源码与单文件 EXE）。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_KEY)
            if not isinstance(val, str):
                return False
            low = val.lower()
            return "--daemon" in low and ("main.py" in low or "trafficaudit.exe" in low)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def enable_autostart() -> tuple[bool, str]:
    """注册开机自启，并尝试清理旧版计划任务防止双重自启。"""
    cmd = build_daemon_command()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, RUN_KEY, 0, winreg.REG_SZ, cmd)
    except OSError as exc:
        return False, f"写入开机自启注册表失败: {exc}"

    task_ok, task_msg = _delete_legacy_scheduled_task()
    if task_ok:
        return True, f"已开启开机自启（{task_msg}）"
    return True, f"已开启开机自启；提示：{task_msg}"


def disable_autostart() -> tuple[bool, str]:
    """取消注册表开机自启，并同步清理旧版计划任务。"""
    reg_msg = "已取消开机自启"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, RUN_KEY)
            except FileNotFoundError:
                reg_msg = "注册表启动项原未设置"
    except OSError as exc:
        return False, f"取消开机自启失败: {exc}"

    task_ok, task_msg = _delete_legacy_scheduled_task()
    if task_ok:
        return True, f"{reg_msg}（{task_msg}）"
    return False, f"{reg_msg}，但{task_msg}"
