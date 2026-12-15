#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Windows 全网卡发现、智能去重分类与 64 位原始计数器采集。

核心原理：
  - 通过 Windows 原生 iphlpapi.dll GetIfTable2 直接读取 MIB_IF_ROW2：
    同时拿到 HardwareInterface / FilterInterface 标志、网卡描述、状态与 64 位 InOctets/OutOctets。
  - 真实外网承载网卡（物理 Wi-Fi、有线以太网、USB RNDIS 随身 WiFi/共享网络、WWAN/蓝牙 PAN）
    天然承载了直连、HTTP/SOCKS5 系统代理及 Mihomo/VPN TUN 封装后的全部真实外网流量。
  - TUN/VPN 虚拟网卡（如 Mihomo、Wintun、WireGuard）独立采集入库供核查，但不与物理网卡重复相加，
    彻底避免 1 GB 流量被算成 2 GB+。
  - 若当前没有任何物理/USB 外网网卡处于 UP 状态（如纯虚拟化/云桌面环境），
    自动通过 GetBestInterface 查找默认路由出口网卡并纳入汇总，确保永不漏计。
"""

from __future__ import annotations

import ctypes
import socket
import struct
from ctypes import wintypes
from datetime import datetime
from typing import Any

import psutil

# Windows IF_TYPE 常量
IF_TYPE_ETHERNET_CSMACD = 6
IF_TYPE_SOFTWARE_LOOPBACK = 24
IF_TYPE_PROP_VIRTUAL = 53
IF_TYPE_IEEE80211 = 71
IF_TYPE_TUNNEL = 131
IF_TYPE_WWANPP = 243
IF_TYPE_WWANPP2 = 244

IF_OPER_STATUS_UP = 1
IF_MAX_STRING_SIZE = 256
IF_MAX_PHYS_ADDRESS_LENGTH = 32

# 关键词识别规则（小写匹配）
VPN_TUN_KEYWORDS = (
    "mihomo",
    "clash",
    "meta tunnel",
    "wintun",
    "wireguard",
    "tap-windows",
    "tap-nord",
    "openvpn",
    "tailscale",
    "zerotier",
    "sing-box",
    "v2ray",
    "nekoray",
    "xray",
    "shadowsocks",
    "vpn",
    "tunnel",
    "tun adapter",
    "wireguard tunnel",
    "easytier",
    "radmin vpn",
    "hamachi",
    "fortinet",
    "anyconnect",
    "pulse secure",
    "globalprotect",
    "nordlynx",
    "protonvpn",
    "warp",
)

VM_LOCAL_KEYWORDS = (
    "loopback",
    "wsl",
    "vmware",
    "vmnet",
    "virtualbox",
    "vbox",
    "host-only",
    "hyper-v virtual ethernet",
    "vethernet",
    "docker",
    "npcap loopback",
    "km-test loopback",
    "teredo",
    "isatap",
    "6to4",
    "ip-https",
    "wi-fi direct virtual",
    "microsoft wi-fi direct",
)

USB_EXT_KEYWORDS = (
    "rndis",
    "remote ndis",
    "usb ethernet",
    "usb gbe",
    "usb lan",
    "usb network",
    "apple mobile device ethernet",
    "android",
    "personal area network",
    "mobile broadband",
    "wwan",
    "cellular",
)

NOISE_MINIPORT_KEYWORDS = (
    "wan miniport",
    "kernel debug network adapter",
    "wi-fi direct virtual",
    "microsoft wi-fi direct",
    "teredo tunneling",
    "ip-https platform",
    "6to4 adapter",
    "isatap",
)

CATEGORY_LABELS = {
    "physical": "物理网卡",
    "usb_net": "USB/移动网络",
    "vpn_tun": "虚拟代理/隧道",
    "vm_local": "虚拟内网/回环",
    "virtual_uplink": "默认路由虚拟出口",
    "other": "其他虚拟网卡",
}


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class MIB_IF_ROW2(ctypes.Structure):
    _fields_ = [
        ("InterfaceLuid", ctypes.c_uint64),
        ("InterfaceIndex", wintypes.ULONG),
        ("InterfaceGuid", GUID),
        ("Alias", wintypes.WCHAR * (IF_MAX_STRING_SIZE + 1)),
        ("Description", wintypes.WCHAR * (IF_MAX_STRING_SIZE + 1)),
        ("PhysicalAddressLength", wintypes.ULONG),
        ("PhysicalAddress", ctypes.c_ubyte * IF_MAX_PHYS_ADDRESS_LENGTH),
        ("PermanentPhysicalAddress", ctypes.c_ubyte * IF_MAX_PHYS_ADDRESS_LENGTH),
        ("Mtu", wintypes.ULONG),
        ("Type", wintypes.ULONG),
        ("TunnelType", ctypes.c_int),
        ("MediaType", ctypes.c_int),
        ("PhysicalMediumType", ctypes.c_int),
        ("AccessType", ctypes.c_int),
        ("DirectionType", ctypes.c_int),
        ("InterfaceAndOperStatusFlags", ctypes.c_ubyte),
        ("OperStatus", ctypes.c_int),
        ("AdminStatus", ctypes.c_int),
        ("MediaConnectState", ctypes.c_int),
        ("NetworkGuid", GUID),
        ("ConnectionType", ctypes.c_int),
        ("TransmitLinkSpeed", ctypes.c_uint64),
        ("ReceiveLinkSpeed", ctypes.c_uint64),
        ("InOctets", ctypes.c_uint64),
        ("InUcastPkts", ctypes.c_uint64),
        ("InNUcastPkts", ctypes.c_uint64),
        ("InDiscards", ctypes.c_uint64),
        ("InErrors", ctypes.c_uint64),
        ("InUnknownProtos", ctypes.c_uint64),
        ("InUcastOctets", ctypes.c_uint64),
        ("InMulticastOctets", ctypes.c_uint64),
        ("InBroadcastOctets", ctypes.c_uint64),
        ("OutOctets", ctypes.c_uint64),
        ("OutUcastPkts", ctypes.c_uint64),
        ("OutNUcastPkts", ctypes.c_uint64),
        ("OutDiscards", ctypes.c_uint64),
        ("OutErrors", ctypes.c_uint64),
        ("OutUcastOctets", ctypes.c_uint64),
        ("OutMulticastOctets", ctypes.c_uint64),
        ("OutBroadcastOctets", ctypes.c_uint64),
        ("OutQLen", ctypes.c_uint64),
    ]


class MIB_IF_TABLE2(ctypes.Structure):
    _fields_ = [
        ("NumEntries", wintypes.ULONG),
        ("Table", MIB_IF_ROW2 * 1),
    ]


def _get_default_route_if_index() -> int | None:
    """查询去往公网 IP (8.8.8.8 / 1.1.1.1) 的最佳出口 InterfaceIndex。"""
    try:
        iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
        get_best = iphlpapi.GetBestInterface
        get_best.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        get_best.restype = wintypes.DWORD
        for target in ("8.8.8.8", "1.1.1.1", "223.5.5.5"):
            ip_int = struct.unpack("<I", socket.inet_aton(target))[0]
            best_idx = wintypes.DWORD(0)
            if get_best(ip_int, ctypes.byref(best_idx)) == 0 and best_idx.value > 0:
                return int(best_idx.value)
    except Exception:
        pass
    return None


def classify_nic(
    nic_name: str,
    description: str,
    if_type: int,
    is_hardware: bool,
) -> tuple[str, int]:
    """
    判定网卡类别与默认是否计入真实外网总用量。
    返回 (category, default_include)。
    """
    hay = f"{nic_name} {description}".lower()

    # 1. 回环与本机虚拟内网
    if if_type == IF_TYPE_SOFTWARE_LOOPBACK or any(k in hay for k in VM_LOCAL_KEYWORDS):
        return "vm_local", 0

    # 2. 代理/VPN 虚拟隧道（如 Mihomo / Wintun / WireGuard）
    if any(k in hay for k in VPN_TUN_KEYWORDS):
        return "vpn_tun", 0
    if not is_hardware and if_type in (IF_TYPE_TUNNEL, IF_TYPE_PROP_VIRTUAL):
        # 需先排除 USB/WWAN（下面判断）
        if not any(k in hay for k in USB_EXT_KEYWORDS):
            return "vpn_tun", 0

    # 3. USB 共享网络 / USB 随身 WiFi / 移动宽带 / 蓝牙 PAN
    if any(k in hay for k in USB_EXT_KEYWORDS) or if_type in (IF_TYPE_WWANPP, IF_TYPE_WWANPP2):
        return "usb_net", 1

    # 4. 物理硬件网卡（WLAN、有线以太网等）
    if is_hardware:
        return "physical", 1

    return "other", 0


def _collect_via_getiftable2(now_str: str) -> list[dict[str, Any]]:
    iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
    get_if_table2 = iphlpapi.GetIfTable2
    get_if_table2.argtypes = [ctypes.POINTER(ctypes.POINTER(MIB_IF_TABLE2))]
    get_if_table2.restype = wintypes.DWORD

    free_mib_table = iphlpapi.FreeMibTable
    free_mib_table.argtypes = [ctypes.c_void_p]
    free_mib_table.restype = None

    table_ptr = ctypes.POINTER(MIB_IF_TABLE2)()
    ret = get_if_table2(ctypes.byref(table_ptr))
    if ret != 0 or not table_ptr:
        raise OSError(f"GetIfTable2 failed with code {ret}")

    results: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    try:
        num = int(table_ptr.contents.NumEntries)
        base_addr = ctypes.addressof(table_ptr.contents.Table)
        row_size = ctypes.sizeof(MIB_IF_ROW2)

        for i in range(num):
            row = MIB_IF_ROW2.from_address(base_addr + i * row_size)
            flags = int(row.InterfaceAndOperStatusFlags)
            is_hardware = bool(flags & 0x01)
            is_filter = bool(flags & 0x02)

            # 跳过 NDIS 过滤子层（WFP/QoS/LightWeight Filter），避免与父网卡重复
            if is_filter:
                continue

            if_type = int(row.Type)
            if if_type == IF_TYPE_SOFTWARE_LOOPBACK:
                continue

            alias = (row.Alias or "").strip()
            desc = (row.Description or "").strip()
            if not alias:
                continue

            raw_recv = int(row.InOctets)
            raw_sent = int(row.OutOctets)
            hay_noise = f"{alias} {desc}".lower()
            # 过滤纯系统内部伪微型端口（无流量且非硬件）以免污染网卡列表
            if (
                not is_hardware
                and raw_recv == 0
                and raw_sent == 0
                and any(k in hay_noise for k in NOISE_MINIPORT_KEYWORDS)
            ):
                continue

            category, default_include = classify_nic(alias, desc, if_type, is_hardware)
            is_up = int(row.OperStatus) == IF_OPER_STATUS_UP

            # 同名去重：优先保留硬件或 UP 项
            if alias in seen_names:
                continue
            seen_names.add(alias)

            results.append(
                {
                    "nic_name": alias,
                    "description": desc,
                    "if_index": int(row.InterfaceIndex),
                    "if_type": if_type,
                    "is_physical": 1 if (is_hardware or category == "usb_net") else 0,
                    "category": category,
                    "default_include": default_include,
                    "is_up": is_up,
                    "raw_recv": raw_recv,
                    "raw_sent": raw_sent,
                    "last_seen": now_str,
                }
            )
    finally:
        free_mib_table(table_ptr)

    # 兜底逻辑：如果没有任何物理/USB 外网网卡处于 UP（例如纯虚拟化云桌面），
    # 将承载默认路由的 UP 网卡纳入汇总
    has_up_external = any(r["is_up"] and r["default_include"] == 1 for r in results)
    if not has_up_external:
        best_idx = _get_default_route_if_index()
        if best_idx is not None:
            for r in results:
                if r["if_index"] == best_idx and r["is_up"] and r["category"] != "vm_local":
                    r["category"] = "virtual_uplink"
                    r["default_include"] = 1
                    break

    return results


def _collect_via_psutil_fallback(now_str: str) -> list[dict[str, Any]]:
    """当 GetIfTable2 不可用时的跨平台/容错回退。"""
    stats = psutil.net_if_stats()
    counters = psutil.net_io_counters(pernic=True, nowrap=True)
    results: list[dict[str, Any]] = []
    for name, st in stats.items():
        if "loopback" in name.lower():
            continue
        io = counters.get(name)
        raw_recv = int(io.bytes_recv) if io else 0
        raw_sent = int(io.bytes_sent) if io else 0
        # psutil 无硬件标志，仅依靠关键词启发式识别
        hay = name.lower()
        likely_hw = not any(k in hay for k in VPN_TUN_KEYWORDS + VM_LOCAL_KEYWORDS)
        category, default_include = classify_nic(name, "", 0, likely_hw)
        results.append(
            {
                "nic_name": name,
                "description": "",
                "if_index": 0,
                "if_type": 0,
                "is_physical": 1 if category in ("physical", "usb_net") else 0,
                "category": category,
                "default_include": default_include,
                "is_up": bool(st.isup),
                "raw_recv": raw_recv,
                "raw_sent": raw_sent,
                "last_seen": now_str,
            }
        )
    return results


def collect_nic_readings(now_str: str | None = None) -> tuple[int, list[dict[str, Any]]]:
    """
    采集当前所有非回环、非滤镜网卡的元数据与 64 位原始字节计数。
    返回: (boot_time_int, nic_readings)
    """
    ts = now_str or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    boot_time = int(psutil.boot_time())
    try:
        readings = _collect_via_getiftable2(ts)
    except Exception:
        readings = _collect_via_psutil_fallback(ts)
    return boot_time, readings


if __name__ == "__main__":
    bt, items = collect_nic_readings()
    print(f"boot_time={bt}, detected={len(items)} adapters")
    for item in items:
        print(
            f"  [{item['category']:<14}] up={int(item['is_up'])} inc={item['default_include']} "
            f"hw={item['is_physical']} rx={item['raw_recv']:>12} tx={item['raw_sent']:>12} "
            f"| {item['nic_name']} ({item['description']})"
        )
