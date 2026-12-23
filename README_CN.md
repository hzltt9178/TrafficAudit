<div align="center">

# TrafficAudit

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](https://github.com/hzltt9178/TrafficAudit)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![UI](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![License](https://img.shields.io/badge/License-MIT-blue)](./LICENSE)

<p>
  <a href="./README.md">English</a> · <b>简体中文</b> ·
  <a href="https://github.com/hzltt9178/TrafficAudit/releases">下载 Releases</a> ·
  <a href="./CHANGELOG.md">更新日志</a> ·
  <a href="https://github.com/hzltt9178/TrafficAudit/issues">反馈 Issues</a>
</p>

<p>
  跑在 Windows 10/11 本机的流量统计工具：自动汇总真实外网网卡、避开代理/VPN 虚拟网卡重复计数。<br />
  后台每分钟采样一次，数据全存本机 SQLite，支持一键导出按小时的 4 列 Excel 统计表。
</p>

</div>

| 快速跳转 | 维护与排查 |
| :--- | :--- |
| [功能一览](#features) · [快速开始](#quick-start) · [命令行用法](#cli) | [隐私与本地数据](#privacy) · [常见问题](#faq) |
| [统计与导出规则](#export-rules) · [自己打包 EXE](#build) · [目录结构](#structure) | [更新日志与许可](#changelog-license) |

<a id="features"></a>
## 功能一览

| | 功能 | 说明 |
| :---: | :--- | :--- |
| 📊 | **按真实外网网卡统计** | 调用 Windows `iphlpapi.dll`（`GetIfTable2`）读取 64 位字节计数，汇总 Wi-Fi、有线网卡、USB 共享/移动宽带等实际出口；排除回环、虚拟内网和 Mihomo / Clash / WireGuard / OpenVPN / Tailscale 等隧道网卡，避免把 1 GB 算成 2 GB。若没有物理/USB 外网网卡处于连接状态，会通过 `GetBestInterface` 自动补上默认路由出口。支持在「网卡详情」里手动调整纳入哪些网卡。 |
| 🔘 | **一键后台常驻与自启** | 打开右上角总开关，就开启一轮新统计、启动无窗口后台采样（默认每 60 秒一次），并写入当前用户注册表开机自启（`HKCU\...\Run\TrafficAudit`，不需要管理员权限，无 UAC 弹窗）。关掉主窗口不会中断采样，重启电脑后会继续记本轮；关闭总开关时会做一次末次采样、记录结束时间并取消自启。 |
| 🪟 | **桌面小浮窗** | 后台运行时自动出现，显示本轮总用量和已统计小时数；支持左键拖动、靠边吸附并记住位置。打开主面板时以 300 ms 渐隐避让，关闭/最小化主面板后再渐显回来；左键单击浮窗可直接唤起主面板（单实例）。 |
| 📈 | **宽屏控制面板** | 每分钟自动刷新。左侧流量图支持「按小时」（超过 24 小时可左右拖拽或滚轮滚动）和「按天」（近 7 天 / 近 30 天 / 全部），总用量小于 1 GB 时纵轴自动切到 `MB`。右侧区间查询只查本轮数据，预设 `今日` / `昨日` / `近24h` / `近7天` / `本轮至今` 或自选日期+整点小时。 |
| 🗂️ | **历史轮次归档** | 顶部「历史轮次」弹窗可随时查看以往已关闭的轮次，并补导对应的 Excel 统计表。 |
| 📄 | **4 列 Excel 统计表** | 导出 `.xlsx` 文件，含 `时段（小时）`、`本机下载(GB)`、`本机上传(GB)`、`本机合计(GB)` 四列和底部自动 `SUM` 合计行。 |
| 🌓 | **昼夜主题** | 顶部按钮在 `◐ 跟随` / `☀ 白天` / `☾ 黑夜` 之间切换（默认跟随 Windows 系统），主面板、标题栏和浮窗都会做 350 ms 过渡动画。 |

<a id="quick-start"></a>
## 快速开始

### 方式一：直接下载 EXE（推荐）

1. 到 [GitHub Releases](https://github.com/hzltt9178/TrafficAudit/releases) 下载 `TrafficAudit.exe`。
2. 放进一个单独的文件夹，双击打开即可（不需要装 Python）。
3. 打开右上角总开关开始记录。之后直接关掉主窗口就行，后台会继续采样，桌面上会留一个小浮窗。

> [!NOTE]
> `traffic.db`、`daemon.log` 和 `reports/` 都会自动生成在 `TrafficAudit.exe` 所在的同一个文件夹里，不会写到临时目录。建议不要直接丢在桌面或下载目录根目录，方便以后备份或清理。

### 方式二：从源码运行

环境要求：**Windows 10/11**、**Python 3.10+**。

```powershell
git clone https://github.com/hzltt9178/TrafficAudit.git
cd TrafficAudit
pip install -r requirements.txt
python main.py
```

<a id="cli"></a>
## 命令行用法

| 命令 | 作用 |
| :--- | :--- |
| `python main.py` | 启动或置顶唤起控制面板（已有实例运行时只激活现有窗口） |
| `pythonw main.py --daemon` | 启动无窗口后台采样服务（默认同时拉起桌面浮窗） |
| `pythonw main.py --daemon --interval 30` | 自定义采样间隔秒数（默认 `60`，程序内最小限制为 `10`） |
| `python main.py --status` | 查看后台 PID、开机自启状态和最近一轮的用量摘要 |
| `python main.py --export-session` | 导出当前或最近一轮的按小时 Excel 统计表 |
| `python main.py --export-range "2026/12/09 12:00" "2026/12/11 16:00"` | 导出指定整点区间的 Excel 统计表（存在最近轮次时仅查该轮次） |

> 内部辅助参数 `--panel-open`、`--no-float`、`--float`、`--hidden` 供主面板和后台进程互相拉起时使用，平时不需要手动传。

<a id="export-rules"></a>
## 统计与导出规则

- **工作表与列**：表名为 `小时流量表`，固定 4 列：`时段（小时）`、`本机下载(GB)`、`本机上传(GB)`、`本机合计(GB)`，最后一行用 `=SUM(...)` 自动求和。
- **换算单位**：按二进制换算，`1 GB = 1024^3 字节`（保留 3 位小数）。
- **整点截断**：
  - 本轮导出会包含非整点起步的首小时（在时段文本里标注实际起算时间），末尾截断到上一个已经走完的整点小时。
  - 如果刚开始记录、还没满一个完整小时，导出会直接提示下次可导出的时间（例如 `请在 ... 之后导出`）。
- **区间导出**：按左闭右开整点小时切片，结束时间必须晚于开始时间。
- **默认文件名**：保存到 `reports/` 下，格式为 `流量统计_本轮_<起>_至_<止>.xlsx` 和 `流量统计_区间_<起>_至_<止>.xlsx`。

<a id="build"></a>
## 自己打包 EXE

安装 `PyInstaller` 后运行仓库里的构建脚本即可：

```powershell
pip install -r requirements.txt "pyinstaller>=6.0.0"
python build_exe.py
```

脚本会先生成包含 `16/32/48/64/256` 尺寸的 `app.ico`，再用 PyInstaller 打包为单个 `TrafficAudit.exe`（自动排除未用到的 `QtWebEngine`、`QtPdf`、`Qt3D`、`QtMultimedia` 等重型模块），产物输出到项目根目录并自动清理临时构建目录。

<a id="structure"></a>
## 目录结构

```text
TrafficAudit/
├── .github/workflows/release.yml   # GitHub Actions 自动构建与 Release 发布
├── ui/
│   ├── __init__.py
│   ├── chart_widget.py             # QPainter 堆叠柱状图（按小时/按天、滑动、MB/GB 切换）
│   ├── float_window.py             # 桌面无边框小浮窗
│   ├── history_dialog.py           # 历史轮次查看与补导
│   ├── main_window.py              # 宽屏控制面板主窗口
│   ├── nic_dialog.py               # 网卡列表与手动纳入开关
│   ├── query_panel.py              # 右侧按小时区间查询与导出
│   ├── styles.py                   # QSS 样式生成
│   ├── theme.py                    # 昼夜主题监听与过渡动画
│   └── widgets.py                  # 公共控件与导出结果弹窗
├── autostart.py                    # HKCU Run 注册表开机自启与旧计划任务清理
├── build_exe.py                    # 图标生成与 PyInstaller 单文件打包
├── constants.py                    # 共享路径、本地端口与单位常量
├── daemon.py                       # 后台采样进程与本机 HTTP IPC 服务
├── db.py                           # SQLite 存储、表结构迁移与聚合查询
├── exporter.py                     # 4 列按小时 Excel 导出
├── main.py                         # GUI / 后台 / 浮窗 / CLI 入口
├── net_collector.py                # GetIfTable2 网卡发现与去重采集
├── requirements.txt                # 运行期 Python 依赖
├── CHANGELOG.md                    # 更新日志
└── LICENSE                         # MIT 许可证
```

<a id="privacy"></a>
## 隐私与本地数据

- **无外部联网**：程序不连接任何远程服务器，没有遥测、自动更新或数据上传。代码里的 `urllib.request` 仅用于绕过系统代理后访问本机回环地址。
- **本机通信端口**：后台服务监听 `127.0.0.1:47821`，桌面浮窗监听 `127.0.0.1:47822`，均启用 `SO_EXCLUSIVEADDRUSE` 防止端口复用。
- **本地文件位置**（EXE 模式下在 `TrafficAudit.exe` 同级目录，源码模式下在项目根目录）：
  - `traffic.db`：SQLite 流量数据库
  - `traffic.db.v1.bak`：从旧版数据结构自动迁移时生成的备份
  - `daemon.log`：后台运行与采样日志
  - `reports/`：导出的 `.xlsx` 统计表

<a id="faq"></a>
## 常见问题

<details>
<summary><b>关掉主窗口后，还会继续统计吗？</b></summary>

会。只要右上角总开关处于打开状态，关掉主窗口只是退出界面，后台采样服务会继续跑，桌面浮窗也会留着。只有把总开关拨到关闭，才会停掉后台采样并结束本轮统计。

</details>

<details>
<summary><b>开了 Clash / Mihomo / VPN，流量会被算两遍吗？</b></summary>

默认不会。程序默认只统计真实外网承载网卡（物理 Wi-Fi、有线、USB 共享等），并排除掉 TUN/VPN 虚拟隧道网卡。如果你在「网卡详情」里手动把虚拟隧道网卡也勾进汇总，那就需要自己留意重复计数。

</details>

<details>
<summary><b>刚开始统计，为什么点导出提示不能导出？</b></summary>

本轮 Excel 按完整小时输出，末尾截断到上一个已经走完的整点。刚启动还没跨过整点时没有完整小时数据，弹窗会提示具体在哪个时间点之后可以导出。

</details>

<details>
<summary><b>会联网上传我的上网记录吗？</b></summary>

不会。它只读取网卡的收发字节总量（不看具体网站、域名或数据包内容），也不会往外网发请求。本地 HTTP IPC 只绑在 `127.0.0.1`。

</details>

<details>
<summary><b>怎么取消开机自启并彻底清理？</b></summary>

1. 先打开主面板，把右上角总开关拨到关闭（会停掉后台、删掉 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\TrafficAudit`，并尝试清理旧版遗留的同名 Windows 计划任务 `TrafficAudit`）。
2. 如果不需要保留历史数据，直接删掉程序所在文件夹（包含 `traffic.db`、`daemon.log`、`reports/`）；如果以后还想查历史账单，请提前备份 `traffic.db` 和 `reports/`。

> 注：如果机器上曾手动创建过需要管理员权限的旧版计划任务 `TrafficAudit`，程序关闭开关时会给出清理失败提示，此时用管理员终端执行一次 `schtasks /delete /tn TrafficAudit /f` 即可。

</details>

<a id="changelog-license"></a>
## 更新日志与许可

- 更新日志：[CHANGELOG.md](./CHANGELOG.md)
- 开源协议：[MIT License](./LICENSE)
