<div align="center">

# TrafficAudit

**A lightweight, local-first Windows network traffic monitor & hourly Excel statistics tool.**

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows)](https://github.com/hzltt9178/TrafficAudit)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![UI](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

**English** | [简体中文](./README_CN.md)

</div>

---

## Overview

**TrafficAudit** tracks real external network usage on Windows without double-counting virtual proxy/VPN tunnels. It combines a silent background sampling daemon, a minimalist desktop floating widget, a single-screen wide dashboard, and clean hourly Excel report exports — with all data stored strictly on your local machine.

## Key Features

- **Smart Deduplicated Traffic Counting**: Uses native Windows `iphlpapi.dll` (`GetIfTable2`) 64-bit counters to aggregate real external adapters (Wi-Fi, Ethernet, USB tethering/mobile adapters) while excluding virtual TUN/VPN adapters (e.g., Mihomo, Clash, WireGuard, OpenVPN, Tailscale) so traffic is never double-counted. Users can also inspect and override per-adapter inclusion rules in the UI.
- **One-Toggle Background Daemon & Autostart**: Flipping the master switch starts a new tracking session, launches the headless background sampler (sampling every 60 seconds), and registers current-user Windows autostart (`HKCU\...\Run`, no UAC prompt required). Closing the dashboard window keeps background tracking running seamlessly across reboots.
- **Minimalist Desktop Floating Widget**: Appears with a smooth fade-in whenever background monitoring is active, displays total usage and elapsed hours, supports drag-and-edge-snapping with position persistence, fades away automatically when the main dashboard opens, and brings up the single-instance dashboard on a single click.
- **Wide Single-Screen Control Panel**:
  - Auto-refreshes every minute with zero scrolling required.
  - **Traffic Breakdown Chart**: Switch between **Hourly** (with smooth mouse drag & wheel scrolling beyond 24 hours) and **Daily** (`Last 7d` / `Last 30d` / `All`) views; automatically switches Y-axis between `MB` and `GB`.
  - **Custom Hourly Range Query**: Strictly scoped to the active/latest session (`Today`, `Yesterday`, `Last 24h`, `Last 7d`, `Session to Date`, or custom date + hour bounds) with one-click Excel export.
  - **Archived Sessions**: Browse and export past closed sessions anytime.
- **Clean 4-Column Hourly Excel Export (`.xlsx`)**:
  - Exports `时段（小时）`, `本机下载(GB)`, `本机上传(GB)`, `本机合计(GB)` plus an auto-calculated `SUM` total row on the `小时流量表` sheet.
  - Truncates the current session to the last completed full hour (marking partial start times on the first hour).
  - Uses binary gigabytes (`1 GB = 1024^3 bytes`).
- **Smooth Light / Dark Theme Engine**: Automatically follows Windows system light/dark mode with a 350 ms cross-fade transition (including native Windows title bar theming), or manually cycles between `Auto / Light / Dark`.

## Quick Start

### Option 1: Download Standalone Executable (Recommended)

1. Download the latest `TrafficAudit.exe` from [GitHub Releases](https://github.com/hzltt9178/TrafficAudit/releases).
2. Place `TrafficAudit.exe` in any dedicated folder and double-click to launch (no Python installation required).
3. Flip the top-right master switch to start background monitoring; you may then close the main panel and let the desktop floating widget stay with you.

> Data files (`traffic.db`, `daemon.log`, and `reports/`) are automatically created in the same folder as `TrafficAudit.exe`.

### Option 2: Run from Source

Requires **Windows 10/11** and **Python 3.10+**:

```bash
git clone https://github.com/hzltt9178/TrafficAudit.git
cd TrafficAudit
pip install -r requirements.txt
python main.py
```

## CLI Usage

```bash
# Launch or bring to front the single-instance control panel
python main.py

# Run the headless background sampler (with companion floating widget)
pythonw main.py --daemon

# Check current daemon, autostart, and latest session status
python main.py --status

# Export the current/latest session hourly Excel report
python main.py --export-session

# Export a custom hourly range Excel report
python main.py --export-range "2026/12/09 12:00" "2026/12/11 16:00"
```

## Building the Standalone EXE

Install `PyInstaller` and run the included build script (which also generates the multi-resolution `app.ico` and strips unused Qt modules to keep the single-file binary around ~50 MB):

```bash
pip install -r requirements.txt pyinstaller>=6.0.0
python build_exe.py
```

The compiled executable will be written to `./TrafficAudit.exe`.

## Project Structure

```text
TrafficAudit/
├── .github/workflows/release.yml   # Automated Windows EXE build & release workflow
├── ui/
│   ├── chart_widget.py             # Custom QPainter stacked bar chart (hourly/daily + scroll)
│   ├── float_window.py             # Frameless translucent desktop floating widget
│   ├── history_dialog.py           # Archived sessions viewer & exporter
│   ├── main_window.py              # Single-screen wide control panel
│   ├── nic_dialog.py               # Network adapter inspector & inclusion overrides
│   ├── query_panel.py              # Custom hourly range query & export panel
│   ├── styles.py                   # Dynamic QSS stylesheet generator
│   ├── theme.py                    # System theme watcher & smooth cross-fade engine
│   └── widgets.py                  # Shared UI widgets & export result dialog
├── autostart.py                    # Windows HKCU Run registry autostart manager
├── build_exe.py                    # Icon generator & PyInstaller single-file packager
├── constants.py                    # Shared paths, IPC ports, and unit constants
├── daemon.py                       # Headless sampling daemon & localhost HTTP IPC server
├── db.py                           # SQLite storage, schema migration, and aggregation queries
├── exporter.py                     # 4-column hourly Excel (.xlsx) workbook generator
├── main.py                         # Unified GUI / daemon / float / CLI entrypoint
├── net_collector.py                # Windows GetIfTable2 adapter discovery & deduplication
├── requirements.txt                # Runtime Python dependencies
├── CHANGELOG.md                    # Release history
└── LICENSE                         # MIT License
```

## Privacy & Local Storage

- **100% Local**: TrafficAudit does not connect to any remote server, does not collect telemetry, and does not send any network traffic.
- All statistics are stored locally in `traffic.db` (SQLite), runtime logs in `daemon.log`, and exported spreadsheets in `reports/`.
- Local IPC between the dashboard, daemon, and floating widget binds strictly to `127.0.0.1` (`SO_EXCLUSIVEADDRUSE`).

## Changelog

See [CHANGELOG.md](./CHANGELOG.md) for the full release history.

## License

This project is licensed under the [MIT License](./LICENSE).
