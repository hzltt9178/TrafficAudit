<div align="center">

# TrafficAudit

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](https://github.com/hzltt9178/TrafficAudit)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![UI](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![License](https://img.shields.io/badge/License-MIT-blue)](./LICENSE)

<p>
  <b>English</b> · <a href="./README_CN.md">简体中文</a> ·
  <a href="https://github.com/hzltt9178/TrafficAudit/releases">Releases</a> ·
  <a href="./CHANGELOG.md">Changelog</a> ·
  <a href="https://github.com/hzltt9178/TrafficAudit/issues">Issues</a>
</p>

<p>
  A local Windows 10/11 network traffic counter that sums real external adapters without double-counting proxy/VPN tunnels.<br />
  It samples once a minute in the background, stores everything in SQLite, and exports hourly 4-column Excel reports.
</p>

</div>

| Jump to | Maintenance & Help |
| :--- | :--- |
| [Features](#features) · [Quick Start](#quick-start) · [CLI Usage](#cli) | [Privacy & Local Data](#privacy) · [FAQ](#faq) |
| [Counting & Export Rules](#export-rules) · [Build EXE](#build) · [Project Structure](#structure) | [Changelog & License](#changelog-license) |

<a id="features"></a>
## Features

| | Feature | What it does |
| :---: | :--- | :--- |
| 📊 | **Deduplicated traffic counting** | Reads 64-bit byte counters from Windows `iphlpapi.dll` (`GetIfTable2`) across real external adapters (Wi-Fi, Ethernet, USB tethering/cellular). Excludes loopback, VM/local bridges, and virtual TUN/VPN adapters (Mihomo, Clash, WireGuard, OpenVPN, Tailscale, etc.) so traffic is not counted twice. If no physical/USB external adapter is up, `GetBestInterface` falls back to the default-route adapter. You can override per-adapter rules in the UI. |
| 🔘 | **One-switch daemon & autostart** | Turning on the top-right master switch starts a new session, launches a windowless background sampler (every 60 seconds by default), and adds a current-user Run entry (`HKCU\...\Run\TrafficAudit`, no admin/UAC prompt). Closing the dashboard keeps sampling running across reboots. Turning the switch off runs a final sample, records the end time, and removes autostart. |
| 🪟 | **Desktop floating widget** | Appears while background monitoring is active, showing total usage and elapsed hours. Drag it anywhere, snap it to screen edges, and its position is saved. It fades out (300 ms) when the dashboard opens, fades back in when closed or minimized, and clicking it brings up the single-instance dashboard. |
| 📈 | **Wide dashboard** | Refreshes every minute. The chart switches between **Hourly** (drag or mouse-wheel scroll beyond 24 hours) and **Daily** (`Last 7d` / `Last 30d` / `All`), and switches the Y-axis to `MB` when peak usage is under `1 GB`. The right-side query panel searches only the current session with presets (`今日` / `昨日` / `近24h` / `近7天` / `本轮至今`) or custom date + hour bounds. |
| 🗂️ | **Archived sessions** | Browse past closed sessions from the top **History** button and re-export their hourly Excel reports anytime. |
| 📄 | **4-column Excel export** | Writes `.xlsx` files with `时段（小时）`, `本机下载(GB)`, `本机上传(GB)`, `本机合计(GB)`, and an automatic `SUM` total row. |
| 🌓 | **Light / Dark theme** | Cycles between `Auto` (follows Windows), `Light`, and `Dark` with a 350 ms transition across the dashboard, native title bar, and floating widget. |

<a id="quick-start"></a>
## Quick Start

### Option 1: Standalone EXE (Recommended)

1. Download `TrafficAudit.exe` from [GitHub Releases](https://github.com/hzltt9178/TrafficAudit/releases).
2. Put it in its own folder and double-click to run (no Python needed).
3. Turn on the top-right master switch to start recording. You can then close the main window; background sampling and the floating widget keep running.

> [!NOTE]
> `traffic.db`, `daemon.log`, and `reports/` are created right next to `TrafficAudit.exe` (not in a temp folder). Keep the executable in a dedicated folder so backing up or removing data is straightforward.

### Option 2: Run from Source

Requires **Windows 10/11** and **Python 3.10+**.

```powershell
git clone https://github.com/hzltt9178/TrafficAudit.git
cd TrafficAudit
pip install -r requirements.txt
python main.py
```

<a id="cli"></a>
## CLI Usage

| Command | Action |
| :--- | :--- |
| `python main.py` | Launch or focus the single-instance control panel |
| `pythonw main.py --daemon` | Run the windowless background sampler (with the floating widget) |
| `pythonw main.py --daemon --interval 30` | Set sampling interval in seconds (default `60`, clamped to at least `10`) |
| `python main.py --status` | Print daemon PID, autostart state, and latest session summary |
| `python main.py --export-session` | Export the current or latest session's hourly Excel report |
| `python main.py --export-range "2026/12/09 12:00" "2026/12/11 16:00"` | Export a custom hourly range (scoped to the latest session if one exists) |

> Internal flags (`--panel-open`, `--no-float`, `--float`, `--hidden`) are used by the dashboard and daemon when spawning each other; you normally do not need them.

<a id="export-rules"></a>
## Counting & Export Rules

- **Sheet & columns**: Sheet name is `小时流量表` with 4 columns (`时段（小时）`, `本机下载(GB)`, `本机上传(GB)`, `本机合计(GB)`) plus a bottom `=SUM(...)` row.
- **Unit**: Binary gigabytes (`1 GB = 1024^3 bytes`), rounded to 3 decimal places.
- **Hour boundaries**:
  - Session exports include a partial starting hour (labeled with its actual start time) and stop at the last completed full hour.
  - If a session has not finished its first full hour yet, export refuses and prints the next time you can export.
- **Range exports**: Sliced into half-open full-hour buckets (`[start, end)`). End time must be later than start time.
- **Default file names**: Saved under `reports/` as `流量统计_本轮_<start>_至_<end>.xlsx` and `流量统计_区间_<start>_至_<end>.xlsx`.

<a id="build"></a>
## Build Standalone EXE

Install `PyInstaller` and run the build script:

```powershell
pip install -r requirements.txt "pyinstaller>=6.0.0"
python build_exe.py
```

`build_exe.py` generates a multi-size `app.ico` (`16/32/48/64/256`), builds a single `TrafficAudit.exe` while excluding unused heavy Qt modules (`QtWebEngine`, `QtPdf`, `Qt3D`, `QtMultimedia`, etc.), writes the binary to the repo root, and cleans up temporary build folders.

<a id="structure"></a>
## Project Structure

```text
TrafficAudit/
├── .github/workflows/release.yml   # GitHub Actions build & release workflow
├── ui/
│   ├── __init__.py
│   ├── chart_widget.py             # QPainter stacked bar chart (hourly/daily, scroll, MB/GB)
│   ├── float_window.py             # Frameless desktop floating widget
│   ├── history_dialog.py           # Archived sessions viewer & exporter
│   ├── main_window.py              # Wide control panel main window
│   ├── nic_dialog.py               # Adapter list & inclusion override dialog
│   ├── query_panel.py              # Hourly range query & export panel
│   ├── styles.py                   # QSS stylesheet generator
│   ├── theme.py                    # System theme watcher & transition engine
│   └── widgets.py                  # Shared widgets & export result dialog
├── autostart.py                    # HKCU Run registry manager & legacy task cleanup
├── build_exe.py                    # Icon generator & PyInstaller single-file packager
├── constants.py                    # Shared paths, IPC ports, and unit constants
├── daemon.py                       # Background sampler & localhost HTTP IPC server
├── db.py                           # SQLite storage, schema migration, and queries
├── exporter.py                     # 4-column hourly Excel (.xlsx) exporter
├── main.py                         # GUI / daemon / float / CLI entrypoint
├── net_collector.py                # GetIfTable2 adapter discovery & deduplication
├── requirements.txt                # Runtime Python dependencies
├── CHANGELOG.md                    # Release history (in Chinese)
└── LICENSE                         # MIT License
```

<a id="privacy"></a>
## Privacy & Local Data

- **No external network calls**: TrafficAudit does not contact remote servers, collect telemetry, check for updates, or upload data. `urllib.request` is only used to talk to localhost with system proxies bypassed.
- **Local IPC ports**: The daemon listens on `127.0.0.1:47821` and the floating widget on `127.0.0.1:47822`, both with `SO_EXCLUSIVEADDRUSE`.
- **Files created** (next to `TrafficAudit.exe` in packaged mode, or in the repo root when running from source):
  - `traffic.db` — SQLite traffic database
  - `traffic.db.v1.bak` — automatic backup created when migrating from the old schema
  - `daemon.log` — background sampler log
  - `reports/` — exported `.xlsx` reports

<a id="faq"></a>
## FAQ

<details>
<summary><b>Does closing the dashboard stop tracking?</b></summary>

No. As long as the top-right master switch is on, closing the window only closes the UI; the background daemon keeps sampling and the floating widget stays visible. Flip the master switch off to stop the daemon and close the current session.

</details>

<details>
<summary><b>Will Clash / Mihomo / VPN traffic be double-counted?</b></summary>

No by default. Only real external adapters (physical Wi-Fi, Ethernet, USB tethering/cellular) are included, while virtual TUN/VPN adapters are excluded. If you manually enable a tunnel adapter in the adapter dialog, watch out for double counting.

</details>

<details>
<summary><b>Why can't I export right after starting a session?</b></summary>

Session reports only include full completed hours. Until the first full hour passes, there is nothing to export, and the dialog tells you when export becomes available.

</details>

<details>
<summary><b>Does it inspect or upload my browsing activity?</b></summary>

No. It only reads per-adapter byte counters — not URLs, domains, or packet contents — and makes no outbound requests.

</details>

<details>
<summary><b>How do I turn off autostart and uninstall cleanly?</b></summary>

1. Open the dashboard and turn the top-right master switch off. This stops the daemon, removes `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\TrafficAudit`, and attempts to delete any legacy `TrafficAudit` scheduled task.
2. Delete the program folder (including `traffic.db`, `daemon.log`, and `reports/`) if you don't need old records — otherwise back up `traffic.db` and `reports/` first.

> Note: If a legacy scheduled task named `TrafficAudit` requires admin rights to remove, the app warns you when toggling off. Run `schtasks /delete /tn TrafficAudit /f` in an elevated terminal once.

</details>

<a id="changelog-license"></a>
## Changelog & License

- Changelog: [CHANGELOG.md](./CHANGELOG.md) (written in Chinese)
- License: [MIT License](./LICENSE)
