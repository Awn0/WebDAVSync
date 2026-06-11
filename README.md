# WebDAV Sync

<div align="center">

**Windows 桌面文件同步工具 — 监控本地目录，自动上传到 WebDAV 云盘（坚果云）**

[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/PyQt6-6.0+-green.svg)](https://pypi.org/project/PyQt6/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

</div>

---

## 功能概览

| 模块 | 功能 |
|------|------|
| 🔄 **文件同步** | 手动/定时/自动同步，所有类型共享 mtime 变更检测，跳过未变更文件 |
| 📂 **目录监控** | 多目录同时监控，右键复制配置路径（本地/远程/名称/备注） |
| 📦 **压缩上传** | 可选 zip 压缩后上传，分段显示进度（拷贝→压缩→上传） |
| ⚡ **增量上传** | 手动同步基于 mtime 快照跳过未变更；auto 同步仅上传 watchdog 检测到的变更文件 |
| 📊 **同步热力图** | GitHub 风格日历热力图，展示每日同步活跃度 |
| 📋 **同步历史** | 完整历史记录含时间、目录、类型、文件数、耗时；上次同步文件数持久化 |
| 🌐 **云端浏览** | 远程 WebDAV 目录浏览，支持下载到持久化目录（退出保留） |
| ☁️ **配置云同步** | 启动拉取 → 手动备份 → 退出上传；不再每次配置变更自动同步 |
| 🕐 **定时同步** | 可配置多个时间点（≤3 展开，>3 滚动），开关独立控制 |
| 🔒 **安全** | 凭据仅本地存储（`config.json` gitignored），不含 OAuth 等敏感流程 |

## 技术栈

| 类别 | 技术 |
|------|------|
| **语言** | Python 3.10+ |
| **GUI** | PyQt6 + [qfluentwidgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets)（Fluent Design 风格） |
| **文件监控** | [watchdog](https://github.com/gorakhargosh/watchdog) — 跨平台文件系统事件 |
| **WebDAV** | [webdav3](https://github.com/designerror/webdav-client-python-3) — 手动绕过坚果云限制 |
| **定时任务** | Qt QTimer（无额外依赖） |
| **打包** | PyInstaller → 单文件 .exe |

## 项目结构

```
├── main.py              # 入口，图标生成，主题初始化
├── sync_engine.py       # SyncWorker(QThread) + SyncEngine + 压缩上传
├── webdav_client.py     # WebDAV 客户端（execute_request 适配坚果云）
├── file_monitor.py      # ChangeTracker + SyncEventHandler + DirectoryMonitor
├── config_manager.py    # JSON 配置单例，设备感知，热力图持久化
├── gui/
│   ├── main_window.py   # MainWindow(FluentWindow)，4 页面 + UI 信号
│   ├── heatmap.py       # CalendarHeatmap + HeatmapDetailDialog
│   ├── time_picker.py   # TimeSchedulePicker（≤3 展开，>3 滚动）
│   ├── cloud_browser.py # CloudBrowserDialog（远程目录浏览）
│   ├── progress.py      # SmoothProgressBar（扫描/上传阶段切换）
│   └── styles.py        # Colors / QSS 主题样式
└── test_*.py            # 功能测试 / 极端测试 / E2E / 变更检测单元测试
```

## 快速开始

### 1. 安装依赖

```bash
pip install pyqt6 qfluentwidgets webdav3 watchdog lxml requests python-dateutil
```

### 2. 配置 WebDAV

启动应用后，在「WebDAV 设置」页面填写：

| 字段 | 示例 |
|------|------|
| 服务器地址 | `https://dav.jianguoyun.com/dav/` |
| 用户名 | `your_email@example.com` |
| 密码 | 坚果云「应用密码」（非登录密码） |
| 远程基础路径 | `/` 或自定义子目录 |

点击「测试连接」验证连通性。

### 3. 添加监控目录

在「监控目录」页面添加需要同步的本地目录，设置远程路径和同步模式（普通/压缩）。

### 4. 开始同步

- **手动同步**：点击「立即同步」— 自动跳过未变更文件
- **定时同步**：在「定时同步」页面配置时间点
- **自动同步**：启用文件监控，300 秒（可调）无新变更后自动上传

### 5. 运行测试

```bash
# 功能测试（无需凭据）
pytest test_full.py -v

# 变更检测单元测试（mock，无需凭据）
pytest test_change_detection.py -v

# 极端测试（单独运行！）
pytest test_extreme.py -v
```

### 6. 打包

```bash
pyinstaller --clean --noconfirm WebDAVSync.spec
```

## 坚果云兼容说明

坚果云 WebDAV 接口有以下限制，本项目已全部适配：

- `PROPFIND` 返回 403 → 所有操作使用 `execute_request()` 替代标准 API
- 目录 href 不一定以 `/` 结尾 → 同时检查 XML `<collection/>` 标签
- 中文文件名 URL 编码返回 → 显示时自动 `unquote()` 解码
- 免费版速率限制 600 次/30 分钟 → 自适应指数退让（0.5~8s）

## 配置说明

`config.json`（本地，gitignored）结构：

```json
{
  "webdav": { "url": "", "username": "", "password": "", "remote_base_path": "/" },
  "watch_dirs": [
    { "local_path": "D:/docs", "remote_path": "/backup/docs", "name": "文档", "enabled": true, "compress": false }
  ],
  "sync_state": { "D:\\docs": { "file.txt": 1623456789.123 } },
  "last_sync_time": "2026-06-11 14:30:25",
  "last_sync_action": "manual",
  "heatmap_records": [...],
  "devices": { "hostname": { "watch_dirs": [...] } },
  "schedule": { "enabled": false, "times": ["09:00", "18:00"] }
}
```

## License

MIT

## 更新日志

### v1.2.2 (2026-06-11)
- **全类型 mtime 共享**：auto/手动/定时同步共享 mtime 快照，任一同步后均可跳过未变更文件
- **压缩同步 mtime 修复**：压缩目录首次同步后正确持久化 mtime，后续不再重复上传
- **通知优化**：同步完成/无需更新通知显示具体目录名
- **右键复制**：监控目录表格右键菜单支持复制本地路径/远程路径/名称/备注
- **下载路径持久化**：云端浏览上次选择的下载目录跨会话保留

### v1.2.1 (2026-06-11)
- 下载路径持久化 / 压缩同步计数修正 / 状态卡片「上次同步文件」
- 启动拉取配置 + 退出上传配置，不再每次 `_save()` 自动云同步

### v1.2.0 (2026-06-07)
- 手动同步 mtime 变更检测 / 热力图详情 action 标签 / UI Tooltip 时间完整显示

### v1.1.0 (2026-06)
- auto 增量同步（watchdog + debounce） / 配置云同步导入导出 / 热力图 action 过滤

### v1.0.0 (2026-05)
- 初始版本：WebDAV 文件同步桌面应用
