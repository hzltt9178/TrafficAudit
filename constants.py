#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrafficAudit 2.0 共享常量配置。"""

import os
import sys

IS_FROZEN = bool(getattr(sys, "frozen", False))
# 打包为单文件 exe 时，数据文件始终保存在 TrafficAudit.exe 同级目录，而非 _MEIPASS 临时目录
BASE_DIR = (
    os.path.dirname(os.path.abspath(sys.executable))
    if IS_FROZEN
    else os.path.dirname(os.path.abspath(__file__))
)
RESOURCE_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
DB_PATH = os.path.join(BASE_DIR, "traffic.db")
DB_V1_BACKUP_PATH = os.path.join(BASE_DIR, "traffic.db.v1.bak")
REPORT_DIR = os.path.join(BASE_DIR, "reports")
LOG_PATH = os.path.join(BASE_DIR, "daemon.log")

IPC_HOST = "127.0.0.1"
IPC_PORT = 47821
FLOAT_IPC_PORT = 47822
PANEL_LOCAL_SERVER_NAME = "TrafficAuditMainPanelV2"

SAMPLING_INTERVAL = 60  # 秒
UI_REFRESH_INTERVAL_MS = 60_000  # 1 分钟

GB = 1024 ** 3
MB = 1024 ** 2
KB = 1024

RUN_KEY = "TrafficAudit"
LEGACY_TASK_NAME = "TrafficAudit"
SCHEMA_VERSION = 2
APP_NAME = "TrafficAudit"
