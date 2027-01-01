#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrafficAudit 2.0 SQLite V2 持久化层。

职责：V2 建表与 WAL 配置、V1 自动迁移、轮次管理、网卡口径覆盖，
以及所有按「动态有效口径」统计的聚合查询。

动态有效口径统一约定（所有汇总查询共用）：
    LEFT JOIN nic_registry r ON r.nic_name = s.nic
    WHERE COALESCE(r.user_override, s.counted) = 1
这样用户在网卡详情里改覆盖后，历史样本的汇总口径立即随之变化。
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from constants import DB_PATH, DB_V1_BACKUP_PATH, SCHEMA_VERSION

_SCHEMA_VERSION_STR = str(SCHEMA_VERSION)


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------
def _parse_dt(value: str | datetime) -> datetime:
    """解析 'YYYY-MM-DD HH:MM:SS' / 'YYYY/MM/DD HH:MM' 等常见时间文本。"""
    if isinstance(value, datetime):
        return value
    text = str(value).strip().replace("/", "-")
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"无法解析时间: {value!r}")


def _hour_start(dt: datetime) -> datetime:
    return dt.replace(minute=0, second=0, microsecond=0)


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


# --------------------------------------------------------------------------
# 连接与建表 / 迁移
# --------------------------------------------------------------------------
_CREATE_SQL = (
    """CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start_time TEXT NOT NULL,
        end_time TEXT,
        status TEXT NOT NULL,
        mode TEXT NOT NULL DEFAULT 'smart_external'
    )""",
    """CREATE TABLE IF NOT EXISTS nic_registry (
        nic_name TEXT PRIMARY KEY,
        description TEXT NOT NULL DEFAULT '',
        if_type INTEGER NOT NULL DEFAULT 0,
        is_physical INTEGER NOT NULL DEFAULT 0,
        category TEXT NOT NULL DEFAULT 'other',
        include_in_total INTEGER NOT NULL DEFAULT 0,
        user_override INTEGER,
        last_seen TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS nic_samples (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER,
        ts TEXT NOT NULL,
        hour_key TEXT NOT NULL,
        day_key TEXT NOT NULL,
        nic TEXT NOT NULL,
        delta_recv INTEGER NOT NULL,
        delta_sent INTEGER NOT NULL,
        raw_recv INTEGER NOT NULL,
        raw_sent INTEGER NOT NULL,
        counted INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS nic_state (
        nic TEXT PRIMARY KEY,
        bytes_recv INTEGER NOT NULL,
        bytes_sent INTEGER NOT NULL,
        boot_time INTEGER NOT NULL,
        updated TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""",
)

_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_samples_session_day ON nic_samples(session_id, day_key)",
    "CREATE INDEX IF NOT EXISTS idx_samples_session_hour ON nic_samples(session_id, hour_key)",
    "CREATE INDEX IF NOT EXISTS idx_samples_ts ON nic_samples(ts)",
    "CREATE INDEX IF NOT EXISTS idx_samples_nic_ts ON nic_samples(nic, ts)",
)


def get_conn(db_path: str = DB_PATH) -> sqlite3.Connection:
    """打开连接并返回 sqlite3.Row 行工厂，同时启用 WAL / 忙等待 / 外键。"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _migrate_v1_samples(conn: sqlite3.Connection) -> None:
    """按 (nic, ts) 读取旧 samples，把相邻净增量写入 nic_samples。"""
    rows = conn.execute(
        "SELECT ts, nic, bytes_recv, bytes_sent FROM samples ORDER BY nic, ts"
    ).fetchall()
    prev_by_nic: dict[str, tuple[int, int]] = {}
    for row in rows:
        nic = row["nic"]
        ts = row["ts"]
        recv = int(row["bytes_recv"])
        sent = int(row["bytes_sent"])
        prev = prev_by_nic.get(nic)
        prev_by_nic[nic] = (recv, sent)

        conn.execute(
            """INSERT OR IGNORE INTO nic_registry
               (nic_name, description, if_type, is_physical, category,
                include_in_total, user_override, last_seen)
               VALUES (?, '', 0, 0, 'other', 0, NULL, ?)""",
            (nic, ts),
        )

        if prev is None:
            continue
        d_recv = recv - prev[0]
        d_sent = sent - prev[1]
        if d_recv < 0 or d_sent < 0:  # 计数器重置：跳过该段增量
            continue
        conn.execute(
            """INSERT INTO nic_samples
               (session_id, ts, hour_key, day_key, nic, delta_recv, delta_sent,
                raw_recv, raw_sent, counted)
               VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (ts, ts[:13], ts[:10], nic, d_recv, d_sent, recv, sent),
        )


def init_db(db_path: str = DB_PATH) -> None:
    """创建 V2 表与索引；必要时备份并迁移 V1 数据。"""
    conn = get_conn(db_path)
    try:
        for sql in _CREATE_SQL:
            conn.execute(sql)
        for sql in _INDEX_SQL:
            conn.execute(sql)
        conn.commit()

        row = conn.execute(
            "SELECT value FROM app_settings WHERE key='schema_version'"
        ).fetchone()
        try:
            version = int(row[0]) if row is not None else 0
        except (TypeError, ValueError):
            version = 0

        if version < SCHEMA_VERSION:
            has_v1 = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='samples'"
                ).fetchone()
                is not None
            )
            if has_v1 and db_path == DB_PATH and not os.path.exists(DB_V1_BACKUP_PATH):
                # 仅对正式库做 V1 冷备份，临时测试库不触碰正式备份路径。
                dst = sqlite3.connect(DB_V1_BACKUP_PATH)
                try:
                    conn.backup(dst)
                finally:
                    dst.close()

            if has_v1:
                has_new = conn.execute("SELECT 1 FROM nic_samples LIMIT 1").fetchone()
                if has_new is None:
                    _migrate_v1_samples(conn)

            conn.execute(
                """INSERT INTO app_settings(key, value) VALUES('schema_version', ?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                (_SCHEMA_VERSION_STR,),
            )
            conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------------
# 设置项
# --------------------------------------------------------------------------
def get_setting(key: str, default: str = "", db_path: str = DB_PATH) -> str:
    conn = get_conn(db_path)
    try:
        try:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key=?", (key,)
            ).fetchone()
        except sqlite3.OperationalError:
            return default
        return str(row["value"]) if row is not None else default
    finally:
        conn.close()


def set_setting(key: str, value: str, db_path: str = DB_PATH) -> None:
    conn = get_conn(db_path)
    try:
        conn.execute(
            """INSERT INTO app_settings(key, value) VALUES(?, ?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            (key, str(value)),
        )
        conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------------
# 轮次管理
# --------------------------------------------------------------------------
def get_active_session(db_path: str = DB_PATH) -> dict[str, Any] | None:
    conn = get_conn(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM sessions WHERE status='active' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


def get_latest_session(db_path: str = DB_PATH) -> dict[str, Any] | None:
    conn = get_conn(db_path)
    try:
        row = conn.execute(
            """SELECT * FROM sessions
               ORDER BY (status='active') DESC, id DESC LIMIT 1"""
        ).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


def start_new_session(
    start_time: str | None = None, db_path: str = DB_PATH
) -> dict[str, Any]:
    ts = start_time or _now_str()
    conn = get_conn(db_path)
    try:
        conn.execute(
            """UPDATE sessions
               SET status='closed', end_time=COALESCE(end_time, ?)
               WHERE status='active'""",
            (ts,),
        )
        cur = conn.execute(
            """INSERT INTO sessions(start_time, end_time, status, mode)
               VALUES (?, NULL, 'active', 'smart_external')""",
            (ts,),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def close_active_session(
    end_time: str | None = None, db_path: str = DB_PATH
) -> dict[str, Any] | None:
    ts = end_time or _now_str()
    conn = get_conn(db_path)
    try:
        active = conn.execute(
            "SELECT * FROM sessions WHERE status='active' ORDER BY id DESC"
        ).fetchall()
        if not active:
            return None
        conn.execute(
            "UPDATE sessions SET status='closed', end_time=? WHERE status='active'",
            (ts,),
        )
        conn.commit()
        result = dict(active[0])
        result["status"] = "closed"
        result["end_time"] = ts
        return result
    finally:
        conn.close()


# --------------------------------------------------------------------------
# 网卡登记 / 口径覆盖
# --------------------------------------------------------------------------
def _upsert_nic_registry(
    conn: sqlite3.Connection, nics: list[dict[str, Any]]
) -> dict[str, int]:
    effective: dict[str, int] = {}
    for item in nics:
        name = str(item.get("nic_name", "") or "").strip()
        if not name:
            continue
        description = str(item.get("description", "") or "")
        if_type = int(item.get("if_type", 0) or 0)
        is_physical = int(item.get("is_physical", 0) or 0)
        category = str(item.get("category", "other") or "other")
        default_include = int(item.get("default_include", 0) or 0)
        last_seen = str(item.get("last_seen") or _now_str())

        existing = conn.execute(
            "SELECT user_override FROM nic_registry WHERE nic_name=?", (name,)
        ).fetchone()
        if existing is None:
            conn.execute(
                """INSERT INTO nic_registry
                   (nic_name, description, if_type, is_physical, category,
                    include_in_total, user_override, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, ?)""",
                (name, description, if_type, is_physical, category,
                 default_include, last_seen),
            )
            effect = default_include
        else:
            override = existing["user_override"]
            if override is not None:
                effect = int(override)
                conn.execute(
                    """UPDATE nic_registry
                       SET description=?, if_type=?, is_physical=?, category=?,
                           include_in_total=?, last_seen=?
                       WHERE nic_name=?""",
                    (description, if_type, is_physical, category,
                     effect, last_seen, name),
                )
            else:
                effect = default_include
                conn.execute(
                    """UPDATE nic_registry
                       SET description=?, if_type=?, is_physical=?, category=?,
                           include_in_total=?, user_override=NULL, last_seen=?
                       WHERE nic_name=?""",
                    (description, if_type, is_physical, category,
                     effect, last_seen, name),
                )
        effective[name] = int(effect)
    return effective


def upsert_nic_registry(
    nics: list[dict], db_path: str = DB_PATH
) -> dict[str, int]:
    conn = get_conn(db_path)
    try:
        result = _upsert_nic_registry(conn, nics)
        conn.commit()
        return result
    finally:
        conn.close()


def set_nic_override(
    nic_name: str, override: int | None, db_path: str = DB_PATH
) -> None:
    conn = get_conn(db_path)
    try:
        if override is None:
            conn.execute(
                """UPDATE nic_registry
                   SET user_override=NULL,
                       include_in_total=CASE WHEN category IN ('physical','usb_net','virtual_uplink')
                                             THEN 1 ELSE 0 END
                   WHERE nic_name=?""",
                (nic_name,),
            )
        else:
            value = int(override)
            conn.execute(
                "UPDATE nic_registry SET user_override=?, include_in_total=? WHERE nic_name=?",
                (value, value, nic_name),
            )
        conn.commit()
    finally:
        conn.close()


def reset_nic_overrides(db_path: str = DB_PATH) -> None:
    conn = get_conn(db_path)
    try:
        conn.execute(
            """UPDATE nic_registry
               SET user_override=NULL,
                   include_in_total=CASE WHEN category IN ('physical','usb_net','virtual_uplink')
                                         THEN 1 ELSE 0 END"""
        )
        conn.commit()
    finally:
        conn.close()


def get_all_nics_with_usage(
    session_id: int | None = None, db_path: str = DB_PATH
) -> list[dict[str, Any]]:
    conn = get_conn(db_path)
    try:
        if session_id is None:
            rows = conn.execute(
                """SELECT r.nic_name, r.description, r.if_type, r.is_physical,
                          r.category, r.include_in_total, r.user_override, r.last_seen,
                          0 AS recv_bytes, 0 AS sent_bytes, 0 AS total_bytes
                   FROM nic_registry r
                   ORDER BY r.include_in_total DESC, r.nic_name ASC"""
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT r.nic_name, r.description, r.if_type, r.is_physical,
                          r.category, r.include_in_total, r.user_override, r.last_seen,
                          COALESCE(u.recv_bytes, 0) AS recv_bytes,
                          COALESCE(u.sent_bytes, 0) AS sent_bytes,
                          COALESCE(u.recv_bytes, 0) + COALESCE(u.sent_bytes, 0) AS total_bytes
                   FROM nic_registry r
                   LEFT JOIN (
                       SELECT nic,
                              SUM(delta_recv) AS recv_bytes,
                              SUM(delta_sent) AS sent_bytes
                       FROM nic_samples WHERE session_id=? GROUP BY nic
                   ) u ON u.nic = r.nic_name
                   ORDER BY r.include_in_total DESC, total_bytes DESC, r.nic_name ASC""",
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


# --------------------------------------------------------------------------
# 采样写入
# --------------------------------------------------------------------------
def record_samples(
    session_id: int,
    ts: str,
    boot_time: int,
    nic_readings: list[dict],
    baseline_only: bool = False,
    db_path: str = DB_PATH,
) -> tuple[int, int]:
    """落盘一次采样，返回本次计入外网汇总的 (recv, sent) 净增量。"""
    conn = get_conn(db_path)
    try:
        valid_readings: list[dict[str, Any]] = []
        registry_items: list[dict[str, Any]] = []
        for reading in nic_readings:
            name = str(reading.get("nic_name", "") or "").strip()
            if not name:
                continue
            valid_readings.append(reading)
            registry_items.append(
                {
                    "nic_name": name,
                    "description": reading.get("description", "") or "",
                    "if_type": int(reading.get("if_type", 0) or 0),
                    "is_physical": int(reading.get("is_physical", 0) or 0),
                    "category": reading.get("category", "other") or "other",
                    "default_include": int(reading.get("default_include", 0) or 0),
                    "last_seen": reading.get("last_seen") or ts,
                }
            )
        _upsert_nic_registry(conn, registry_items)

        total_recv = 0
        total_sent = 0
        boot_time = int(boot_time)
        for reading in valid_readings:
            if not reading.get("is_up"):
                continue
            name = str(reading["nic_name"]).strip()
            raw_recv = int(reading.get("raw_recv", 0) or 0)
            raw_sent = int(reading.get("raw_sent", 0) or 0)

            prev = conn.execute(
                "SELECT bytes_recv, bytes_sent, boot_time FROM nic_state WHERE nic=?",
                (name,),
            ).fetchone()

            if baseline_only or prev is None:
                d_recv = d_sent = 0
            elif int(prev["boot_time"]) != boot_time:
                d_recv, d_sent = max(0, raw_recv), max(0, raw_sent)
            elif raw_recv < int(prev["bytes_recv"]) or raw_sent < int(prev["bytes_sent"]):
                d_recv = d_sent = 0
            else:
                d_recv = raw_recv - int(prev["bytes_recv"])
                d_sent = raw_sent - int(prev["bytes_sent"])

            conn.execute(
                """INSERT INTO nic_state(nic, bytes_recv, bytes_sent, boot_time, updated)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(nic) DO UPDATE SET
                       bytes_recv=excluded.bytes_recv,
                       bytes_sent=excluded.bytes_sent,
                       boot_time=excluded.boot_time,
                       updated=excluded.updated""",
                (name, raw_recv, raw_sent, boot_time, ts),
            )

            reg = conn.execute(
                "SELECT include_in_total FROM nic_registry WHERE nic_name=?", (name,)
            ).fetchone()
            counted = int(reg["include_in_total"]) if reg is not None else 0
            # 样本保存采样时的智能默认口径，不固化人工覆盖。
            # 汇总查询动态应用当前覆盖，恢复默认后各历史样本回到原自动口径。
            default_counted = int(reading.get("default_include", 0) or 0)

            conn.execute(
                """INSERT INTO nic_samples
                   (session_id, ts, hour_key, day_key, nic, delta_recv, delta_sent,
                    raw_recv, raw_sent, counted)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (session_id, ts, ts[:13], ts[:10], name,
                 d_recv, d_sent, raw_recv, raw_sent, default_counted),
            )

            if counted == 1:
                total_recv += d_recv
                total_sent += d_sent

        conn.commit()
        return total_recv, total_sent
    finally:
        conn.close()


# --------------------------------------------------------------------------
# 汇总查询（统一动态有效口径）
# --------------------------------------------------------------------------
_EFFECTIVE_WHERE = "COALESCE(r.user_override, s.counted) = 1"


def get_session_summary(
    session_id: int, db_path: str = DB_PATH
) -> dict[str, Any] | None:
    conn = get_conn(db_path)
    try:
        session = conn.execute(
            "SELECT * FROM sessions WHERE id=?", (session_id,)
        ).fetchone()
        if session is None:
            return None
        agg = conn.execute(
            f"""SELECT COALESCE(SUM(s.delta_recv), 0) AS recv_bytes,
                       COALESCE(SUM(s.delta_sent), 0) AS sent_bytes,
                       COUNT(*) AS sample_count,
                       MAX(s.ts) AS last_sample_ts
                FROM nic_samples s
                LEFT JOIN nic_registry r ON r.nic_name = s.nic
                WHERE s.session_id=? AND {_EFFECTIVE_WHERE}""",
            (session_id,),
        ).fetchone()
        recv = int(agg["recv_bytes"])
        sent = int(agg["sent_bytes"])
        return {
            "session_id": int(session["id"]),
            "start_time": session["start_time"],
            "end_time": session["end_time"],
            "status": session["status"],
            "recv_bytes": recv,
            "sent_bytes": sent,
            "total_bytes": recv + sent,
            "sample_count": int(agg["sample_count"]),
            "last_sample_ts": agg["last_sample_ts"],
        }
    finally:
        conn.close()


def get_session_daily_usage(
    session_id: int,
    days_limit: int | None = None,
    now_dt: datetime | None = None,
    db_path: str = DB_PATH,
) -> list[dict[str, Any]]:
    conn = get_conn(db_path)
    try:
        session = conn.execute(
            "SELECT * FROM sessions WHERE id=?", (session_id,)
        ).fetchone()
        if session is None:
            return []

        start_date = _parse_dt(session["start_time"]).date()
        if session["status"] == "closed" and session["end_time"]:
            end_date = _parse_dt(session["end_time"]).date()
        else:
            end_date = (now_dt or datetime.now()).date()
        if end_date < start_date:
            end_date = start_date

        rows = conn.execute(
            f"""SELECT s.day_key AS day_key,
                       COALESCE(SUM(s.delta_recv), 0) AS recv_bytes,
                       COALESCE(SUM(s.delta_sent), 0) AS sent_bytes
                FROM nic_samples s
                LEFT JOIN nic_registry r ON r.nic_name = s.nic
                WHERE s.session_id=? AND {_EFFECTIVE_WHERE}
                GROUP BY s.day_key""",
            (session_id,),
        ).fetchall()
        by_day = {
            str(row["day_key"]): (int(row["recv_bytes"]), int(row["sent_bytes"]))
            for row in rows
        }

        result: list[dict[str, Any]] = []
        cursor = start_date
        while cursor <= end_date:
            key = cursor.isoformat()
            recv, sent = by_day.get(key, (0, 0))
            result.append(
                {
                    "day": key,
                    "recv_bytes": recv,
                    "sent_bytes": sent,
                    "total_bytes": recv + sent,
                }
            )
            cursor += timedelta(days=1)

        if days_limit is not None:
            limit = int(days_limit)
            result = result[-limit:] if limit > 0 else []
        return result
    finally:
        conn.close()


def get_hourly_usage_for_session(
    session_id: int,
    now_dt: datetime | None = None,
    db_path: str = DB_PATH,
) -> dict[str, Any]:
    """按小时连续生成 [首小时, 上一完整小时) 的流量统计数据。"""
    conn = get_conn(db_path)
    try:
        session = conn.execute(
            "SELECT * FROM sessions WHERE id=?", (session_id,)
        ).fetchone()
        if session is None:
            return {
                "has_data": False,
                "start_time": "",
                "cutoff_time": "",
                "next_export_time": "",
                "rows": [],
                "total_recv": 0,
                "total_sent": 0,
            }

        start_time = str(session["start_time"])
        start_dt = _parse_dt(start_time)
        first_hour_dt = _hour_start(start_dt)
        if session["status"] == "closed" and session["end_time"]:
            ref_dt = _parse_dt(session["end_time"])
        else:
            ref_dt = now_dt or datetime.now()
        cutoff_dt = _hour_start(ref_dt)
        cutoff_str = cutoff_dt.strftime("%Y-%m-%d %H:%M:%S")

        if first_hour_dt >= cutoff_dt:
            return {
                "has_data": False,
                "start_time": start_time,
                "cutoff_time": cutoff_dt.strftime("%Y-%m-%d %H:00:00"),
                "next_export_time": (first_hour_dt + timedelta(hours=1)).strftime(
                    "%Y/%m/%d %H:00"
                ),
                "rows": [],
                "total_recv": 0,
                "total_sent": 0,
            }

        agg = conn.execute(
            f"""SELECT s.hour_key AS hour_key,
                       COALESCE(SUM(s.delta_recv), 0) AS recv_bytes,
                       COALESCE(SUM(s.delta_sent), 0) AS sent_bytes
                FROM nic_samples s
                LEFT JOIN nic_registry r ON r.nic_name = s.nic
                WHERE s.session_id=?
                  AND s.ts >= ? AND s.ts < ?
                  AND {_EFFECTIVE_WHERE}
                GROUP BY s.hour_key""",
            (session_id, start_time, cutoff_str),
        ).fetchall()
        by_hour = {
            str(row["hour_key"]): (int(row["recv_bytes"]), int(row["sent_bytes"]))
            for row in agg
        }

        partial_first = start_dt.minute > 0 or start_dt.second > 0
        rows: list[dict[str, Any]] = []
        h = first_hour_dt
        while h < cutoff_dt:
            hour_key = h.strftime("%Y-%m-%d %H")
            label = h.strftime("%Y/%m/%d %H:00")
            if not rows and partial_first:
                label = f"{label} (自{start_dt.strftime('%H:%M')}起)"
            recv, sent = by_hour.get(hour_key, (0, 0))
            rows.append(
                {
                    "hour_key": hour_key,
                    "label": label,
                    "recv_bytes": recv,
                    "sent_bytes": sent,
                    "total_bytes": recv + sent,
                }
            )
            h += timedelta(hours=1)

        total_recv = sum(r["recv_bytes"] for r in rows)
        total_sent = sum(r["sent_bytes"] for r in rows)
        return {
            "has_data": True,
            "start_time": start_time,
            "cutoff_time": cutoff_dt.strftime("%Y-%m-%d %H:00:00"),
            "first_hour_label": rows[0]["label"],
            "last_hour_label": rows[-1]["label"],
            "rows": rows,
            "total_recv": total_recv,
            "total_sent": total_sent,
        }
    finally:
        conn.close()


def get_session_hourly_chart_data(
    session_id: int,
    now_dt: datetime | None = None,
    db_path: str = DB_PATH,
) -> list[dict[str, Any]]:
    """返回本轮连续的每小时流量列表（含当前正在进行的小时，供左侧按小时滑动图表使用）。"""
    conn = get_conn(db_path)
    try:
        session = conn.execute(
            "SELECT * FROM sessions WHERE id=?", (session_id,)
        ).fetchone()
        if session is None:
            return []

        start_dt = _hour_start(_parse_dt(session["start_time"]))
        if session["status"] == "closed" and session["end_time"]:
            end_dt = _hour_start(_parse_dt(session["end_time"]))
        else:
            end_dt = _hour_start(now_dt or datetime.now())
        if end_dt < start_dt:
            end_dt = start_dt

        rows = conn.execute(
            f"""SELECT s.hour_key AS hour_key,
                       COALESCE(SUM(s.delta_recv), 0) AS recv_bytes,
                       COALESCE(SUM(s.delta_sent), 0) AS sent_bytes
                FROM nic_samples s
                LEFT JOIN nic_registry r ON r.nic_name = s.nic
                WHERE s.session_id=? AND {_EFFECTIVE_WHERE}
                GROUP BY s.hour_key""",
            (session_id,),
        ).fetchall()
        by_hour = {
            str(row["hour_key"]): (int(row["recv_bytes"]), int(row["sent_bytes"]))
            for row in rows
        }

        result: list[dict[str, Any]] = []
        cursor = start_dt
        while cursor <= end_dt:
            hour_key = cursor.strftime("%Y-%m-%d %H")
            recv, sent = by_hour.get(hour_key, (0, 0))
            result.append(
                {
                    "hour_key": hour_key,
                    "day": cursor.strftime("%Y-%m-%d"),
                    "label": cursor.strftime("%H:00"),
                    "full_label": cursor.strftime("%Y/%m/%d %H:00"),
                    "recv_bytes": recv,
                    "sent_bytes": sent,
                    "total_bytes": recv + sent,
                }
            )
            cursor += timedelta(hours=1)
        return result
    finally:
        conn.close()


def list_closed_sessions_with_totals(
    db_path: str = DB_PATH,
) -> list[dict[str, Any]]:
    """返回所有已关闭历史轮次的起止时间、时长与流量汇总（按最新倒序）。"""
    conn = get_conn(db_path)
    try:
        sessions = conn.execute(
            "SELECT * FROM sessions WHERE status='closed' ORDER BY id DESC"
        ).fetchall()
        if not sessions:
            return []

        agg_rows = conn.execute(
            f"""SELECT s.session_id AS session_id,
                       COALESCE(SUM(s.delta_recv), 0) AS recv_bytes,
                       COALESCE(SUM(s.delta_sent), 0) AS sent_bytes
                FROM nic_samples s
                LEFT JOIN nic_registry r ON r.nic_name = s.nic
                WHERE s.session_id IS NOT NULL AND {_EFFECTIVE_WHERE}
                GROUP BY s.session_id"""
        ).fetchall()
        totals = {
            int(row["session_id"]): (int(row["recv_bytes"]), int(row["sent_bytes"]))
            for row in agg_rows
        }

        result: list[dict[str, Any]] = []
        for s in sessions:
            sid = int(s["id"])
            recv, sent = totals.get(sid, (0, 0))
            try:
                st = _parse_dt(s["start_time"])
                et = _parse_dt(s["end_time"]) if s["end_time"] else st
                hours = max(0, int((et - st).total_seconds() // 3600))
            except (ValueError, TypeError):
                hours = 0
            result.append(
                {
                    "id": sid,
                    "start_time": s["start_time"],
                    "end_time": s["end_time"] or "",
                    "status": s["status"],
                    "duration_hours": hours,
                    "recv_bytes": recv,
                    "sent_bytes": sent,
                    "total_bytes": recv + sent,
                }
            )
        return result
    finally:
        conn.close()


def query_range_usage(
    start_dt_str: str,
    end_dt_str: str,
    session_id: int | None = None,
    db_path: str = DB_PATH,
) -> dict[str, Any]:
    """按整点左闭右开区间 [start, end) 查询；传入 session_id 时仅查该轮次。"""
    start_dt = _hour_start(_parse_dt(start_dt_str))
    end_dt = _hour_start(_parse_dt(end_dt_str))

    start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")
    end_str = end_dt.strftime("%Y-%m-%d %H:%M:%S")

    result: dict[str, Any] = {
        "start_str": start_str,
        "end_str": end_str,
        "start_display": start_dt.strftime("%Y/%m/%d %H:00"),
        "end_display": end_dt.strftime("%Y/%m/%d %H:00"),
        "session_id": session_id,
        "recv_bytes": 0,
        "sent_bytes": 0,
        "total_bytes": 0,
        "span_hours": 0,
        "active_hours": 0,
        "hourly_rows": [],
    }
    if end_dt <= start_dt:
        return result

    conn = get_conn(db_path)
    try:
        where_sql = f"s.ts >= ? AND s.ts < ? AND {_EFFECTIVE_WHERE}"
        params: list[Any] = [start_str, end_str]
        if session_id is not None:
            where_sql += " AND s.session_id = ?"
            params.append(int(session_id))

        agg = conn.execute(
            f"""SELECT s.hour_key AS hour_key,
                       COALESCE(SUM(s.delta_recv), 0) AS recv_bytes,
                       COALESCE(SUM(s.delta_sent), 0) AS sent_bytes,
                       COUNT(*) AS sample_count
                FROM nic_samples s
                LEFT JOIN nic_registry r ON r.nic_name = s.nic
                WHERE {where_sql}
                GROUP BY s.hour_key""",
            tuple(params),
        ).fetchall()
        by_hour = {
            str(row["hour_key"]): (
                int(row["recv_bytes"]),
                int(row["sent_bytes"]),
                int(row["sample_count"]),
            )
            for row in agg
        }

        rows: list[dict[str, Any]] = []
        h = start_dt
        while h < end_dt:
            hour_key = h.strftime("%Y-%m-%d %H")
            recv, sent, count = by_hour.get(hour_key, (0, 0, 0))
            rows.append(
                {
                    "hour_key": hour_key,
                    "label": h.strftime("%Y/%m/%d %H:00"),
                    "recv_bytes": recv,
                    "sent_bytes": sent,
                    "total_bytes": recv + sent,
                    "has_samples": 1 if count > 0 else 0,
                }
            )
            h += timedelta(hours=1)

        total_recv = sum(r["recv_bytes"] for r in rows)
        total_sent = sum(r["sent_bytes"] for r in rows)
        result.update(
            {
                "recv_bytes": total_recv,
                "sent_bytes": total_sent,
                "total_bytes": total_recv + total_sent,
                "span_hours": int((end_dt - start_dt).total_seconds() // 3600),
                "active_hours": sum(1 for r in rows if r["has_samples"]),
                "hourly_rows": rows,
            }
        )
        return result
    finally:
        conn.close()
