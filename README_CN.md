<div align="center">

# TrafficAudit

**轻量、纯本地的 Windows 全网卡流量统计与按小时 Excel 导出工具。**

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows)](https://github.com/hzltt9178/TrafficAudit)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![UI](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

[English](./README.md) | **简体中文**

</div>

---

## 项目简介

**TrafficAudit** 是一款面向 Windows 10/11 的本地网络流量监控与统计工具，由「无窗口后台采样服务 + 桌面极简浮窗 + PySide6 宽屏控制面板 + SQLite 本地存储 + 按小时 Excel 报表导出」组成。

工具通过 Windows 原生 64 位网卡计数器智能去重，直连与代理/VPN 流量全覆盖且绝不重复翻倍；全部统计数据仅保存在你的本机目录，零遥测、零联网上传。

## 核心功能

- **全电脑真实外网流量统计（智能去重，不翻倍）**
  - 调用 Windows 原生 `iphlpapi.dll`（`GetIfTable2`）读取 64 位原始字节计数，自动汇总所有真实外网承载网卡（Wi-Fi、有线以太网、USB 共享网络/移动宽带等），切网无缝衔接。
  - 自动识别 Mihomo / Clash / WireGuard / OpenVPN / Tailscale 等虚拟 TUN/VPN 隧道网卡，避免把 1 GB 流量重复算成 2 GB；支持在「网卡详情」弹窗中查看全部网卡并自定义汇总口径。
- **一键总开关：后台常驻 + 开机自启**
  - 打开右上角总开关即开启新一轮统计并写入当前用户开机自启（`HKCU\...\Run`，无需管理员权限 / 无 UAC 弹窗）。
  - 直接关闭主窗口不会中断后台采样，电脑重启后自动续接本轮统计；关闭总开关时自动做末次采样落盘、记录结束时间并取消自启。
- **桌面极简悬浮窗**
  - 随后台采样同生共死：开启监控时 300 ms 平滑渐显，展示状态绿点、本轮总用量与已统计小时数。
  - 打开主面板时自动渐隐避让，关闭/最小化主面板后自动渐显回归；支持左键拖动、屏幕边缘轻柔吸附与位置记忆，左键单击直接唤起单实例主面板。
- **宽屏一屏免滚动控制面板（每分钟自动刷新）**
  - **核心指标卡**：统计时间、已经统计（整小时更新）、流量总用量、一键数据导出。
  - **左侧流量明细图**：支持「按小时」与「按天（近 7 天 / 近 30 天 / 全部）」切换；按小时超 24 小时后支持鼠标左右拖拽与滚轮平滑滑动；小流量时纵轴自动切换 `MB` 刻度。
  - **右侧区间查询**：严格仅查本轮数据，支持快捷区间（`今日` / `昨日` / `近24h` / `近7天` / `本轮至今`）与自定义日期+整点小时查询，并支持一键导出区间 Excel。
  - **历史轮次归档**：顶部轻入口随时回看并补导以往已关闭轮次的统计表。
- **精简 4 列按小时 Excel 统计表（`.xlsx`）**
  - 工作表名为 `小时流量表`，仅保留 `时段（小时）`、`本机下载(GB)`、`本机上传(GB)`、`本机合计(GB)` 四列及底部自动 `SUM` 合计行。
  - 本轮导出默认包含非整点起步的首小时（注明实际起算时间），末尾严格截断至上一个完整经历的小时。
  - 默认文件命名为 `流量统计_本轮_*.xlsx` 与 `流量统计_区间_*.xlsx`，采用二进制换算口径（`1 GB = 1024^3 字节`）。
- **白天 / 黑夜平滑渐变主题**
  - 默认自动跟随 Windows 系统深浅色切换，也可在顶部手动切换「跟随 / 白天 / 黑夜」，主面板、标题栏与浮窗均采用 350 ms 平滑渐变过渡。

## 快速开始

### 方式一：直接下载单文件 EXE（推荐）

1. 前往 [GitHub Releases](https://github.com/hzltt9178/TrafficAudit/releases) 下载最新版本的 `TrafficAudit.exe`。
2. 放入独立目录后直接双击打开控制面板（无需安装 Python 环境，可右键发送到桌面快捷方式）。
3. 拨开右上角总开关开始统计，之后关闭主窗口即可，桌面浮窗会陪伴显示并在后台持续记录。

> 数据库 `traffic.db`、日志 `daemon.log` 与导出目录 `reports/` 会自动保存在 `TrafficAudit.exe` 同级目录。

### 方式二：从源码运行

环境要求：**Windows 10/11**、**Python 3.10+**。

```bash
git clone https://github.com/hzltt9178/TrafficAudit.git
cd TrafficAudit
pip install -r requirements.txt
python main.py
```

## 命令行用法

```bash
# 启动或置顶唤起控制面板（严格单实例）
python main.py

# 启动无窗口后台常驻采样服务（含伴随浮窗）
pythonw main.py --daemon

# 查看后台运行状态、开机自启状态与最近轮次摘要
python main.py --status

# 导出当前/最近轮次的按小时流量统计表
python main.py --export-session

# 导出自定义整点区间的按小时流量统计表
python main.py --export-range "2026/12/09 12:00" "2026/12/11 16:00"
```

## 从源码打包单文件 EXE

安装 `PyInstaller` 后直接运行内置构建脚本（自动绘制多分辨率 `app.ico` 并排除未使用的重型 Qt 模块，产物约 50 MB）：

```bash
pip install -r requirements.txt pyinstaller>=6.0.0
python build_exe.py
```

构建成功后会在项目根目录生成 `TrafficAudit.exe`，临时目录会自动清理。

## 目录结构

```text
TrafficAudit/
├── .github/workflows/release.yml   # GitHub Actions 自动构建与 Release 发布流程
├── ui/
│   ├── chart_widget.py             # 自绘堆叠柱状图（按天/按小时 + 左右滑动 + MB/GB 自适应）
│   ├── float_window.py             # 桌面无边框迷你悬浮窗
│   ├── history_dialog.py           # 历史轮次归档与补导弹窗
│   ├── main_window.py              # 宽屏一屏控制面板主窗口
│   ├── nic_dialog.py               # 网卡详情与外网汇总口径管理弹窗
│   ├── query_panel.py              # 自定义按小时区间查询与导出面板
│   ├── styles.py                   # 动态 QSS 样式生成器
│   ├── theme.py                    # 系统昼夜主题监听与平滑渐变引擎
│   └── widgets.py                  # 通用控件与导出结果弹窗
├── autostart.py                    # Windows HKCU 注册表开机自启管理
├── build_exe.py                    # 应用图标生成与 PyInstaller 单文件构建脚本
├── constants.py                    # 共享路径、本地 IPC 端口与单位常量
├── daemon.py                       # 后台常驻采样进程与本地 HTTP/JSON IPC 服务
├── db.py                           # SQLite 数据存储、表迁移与聚合查询
├── exporter.py                     # 4 列按小时 Excel (.xlsx) 统计表导出模块
├── main.py                         # GUI / 后台 / 浮窗 / 命令行统一入口
├── net_collector.py                # Windows GetIfTable2 全网卡发现与去重采集
├── requirements.txt                # 运行期 Python 依赖清单
├── CHANGELOG.md                    # 版本更新日志
└── LICENSE                         # MIT 开源协议
```

## 隐私与本地数据说明

- **100% 纯本地运行**：本工具不连接任何远程服务器，不包含任何数据上报或遥测功能。
- 所有流量记录仅存储在本地 `traffic.db`（SQLite），运行日志保存在 `daemon.log`，导出的 Excel 保存在 `reports/`。
- 主面板、后台服务与浮窗之间的通信仅绑定本机回环地址 `127.0.0.1`（启用 `SO_EXCLUSIVEADDRUSE`）。

## 更新日志

完整迭代记录请查看 [CHANGELOG.md](./CHANGELOG.md)。

## 开源协议

本项目基于 [MIT License](./LICENSE) 开源。
