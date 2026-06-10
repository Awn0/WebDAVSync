# AGENTS.md — WebDAV Sync

## Project overview
Windows 桌面应用（PyQt6 + qfluentwidgets），监控本地目录 → 自动上传到 WebDAV（坚果云）。
入口：`main.py`，打包后 `dist/WebDAVSync.exe`。

## Commands
```bash
pytest D:\Desktop\WebDAVSync\test_full.py -v                    # 功能测试
pytest D:\Desktop\WebDAVSync\test_extreme.py -v                 # 极端测试（单独跑！）
taskkill /f /im WebDAVSync.exe
pyinstaller --clean --noconfirm D:\Desktop\WebDAVSync\WebDAVSync.spec  # 打包
```
⚠ `test_full.py` + `test_extreme.py` 不能一起跑 — 各自创建 QApplication 冲突 → `QConfig has been deleted`。
⚠ 测试依赖 `config.json`（同目录），其内容为占位凭据，测试可写入覆盖。

## Architecture
```
main.py            # 入口，图标生成，主题
gui/main_window.py # MainWindow(FluentWindow)，4页面 + 所有信号
gui/styles.py      # Colors / QSS
gui/progress.py    # SmoothProgressBar
gui/heatmap.py     # CalendarHeatmap + HeatmapDetailDialog + HeatmapStatsCard
gui/time_picker.py # TimeSchedulePicker（≤3展开，>3滚动）
gui/cloud_browser.py # CloudBrowserDialog
webdav_client.py   # WebDAV 客户端（最关键，见下方）
sync_engine.py     # SyncWorker(QThread) + SyncEngine + 压缩上传 + 防抖定时器
file_monitor.py    # ChangeTracker + SyncEventHandler + DirectoryMonitor（watchdog）
config_manager.py  # JSON 单例，设备感知，热力图持久化
```

## 坚果云 — 核心兼容规则

**webdav3 的 `check()` 在坚果云上永远失败**（PROPFIND 返回 403）。`client.mkdir()`、`client.upload_sync()`、`client.list()` 内部都调用 `check()`。

唯一正确做法：**所有操作都用 `client.execute_request()`**：
```python
# 创建目录
client.execute_request(action='mkdir', path='/path')

# 上传文件
from webdav3.urn import Urn
urn = Urn('/path/file.txt')
with open(f, 'rb') as fh:
    client.execute_request(action='upload', path=urn.quote(), data=fh)

# 列出目录（PROPFIND，带 Depth:1）
response = client.execute_request(action='list', path=path)
# 手动解析 response.content (XML) 提取 href 列表

# 下载文件
response = client.execute_request(action='download', path=path)
content = response.content
```

认证机制：`session.auth = None`，每次 `execute_request()` 手动传 `auth=(login, password)`。**绝不能**裸调 `client.session.request()` → 401。

## 速率限制（坚果云免费版 600次/30分钟）
- 基础间隔 `_min_request_interval = 0.5s`
- 429 触发 `_on_rate_limited()` → 指数退让 `0.5→1→2→4→8s`
- 成功后 `_on_request_success()` 逐步恢复

## Import 陷阱
```python
from PyQt6.QtGui import QPolygon   # QtGui 不是 QtCore！
from PyQt6.QtGui import QPen       # 需要显式导入
from PyQt6.QtCore import QPoint    # QtCore
from PyQt6.QtCore import QTime     # 时间选择器需要
```
**绝对不要**在 `if/else` 分支内 `from X import Y` → `UnboundLocalError`。

**`QTreeWidgetItem`** 必须从 `PyQt6.QtWidgets` 导入，`qfluentwidgets` 只有 `TreeWidget`（没有 `TreeWidgetItem`）→ 误导入导致 `ImportError` 闪退。

## qfluentwidgets 陷阱
- **`HeaderCardWidget`** 的 `.view` 内部已有 `QHBoxLayout`，不能直接 setLayout。必须用 `create_card_content()` 先创建容器 widget 再布局（`gui/main_window.py:48-56`）。
- **`FluentWindow`** 默认自带导航栏 + 堆叠页面。添加页面用 `addSubInterface()`，不要手动管理 QStackedWidget。

## ConfigManager 设备感知
```
config.json:
  watch_dirs: [...]            ← 活跃列表（内存）
  devices:
    "hostname-A":
      watch_dirs: [...]        ← 设备A持久化
    "hostname-B":
      watch_dirs: [...]        ← 设备B持久化
```
- 启动：`_load_device_dirs()` → `watch_dirs ← devices[本机].watch_dirs`
- 保存：`_save()` → `_sync_device_dirs()` → `devices[本机] ← watch_dirs`
- 导入：`import_json()` → 重置为 DEFAULT_CONFIG → `_merge_imported()`（合并除 `watch_dirs` 外的所有 key，含 `heatmap_records`）→ `_load_device_dirs()`
- `has_significant_data()`：watch_dirs 非空 / 其他设备有数据 / heatmap_records 非空 → True，否则跳过自动云同步

**⚠ ConfigManager 字段陷阱**：
- `get_watch_dirs()` 返回 `self._config['watch_dirs']`，**不是** `self._watch_dirs`（两个不同的字段！）
- `_config` 是类级别的全局字典，`_watch_dirs` 是实例属性
- 设置监控目录时，必须用 `config._config['watch_dirs'] = [...]` 或 `config.add_watch_dir()`
- 直接设 `config._watch_dirs = [...]` **不会生效**（get_watch_dirs 读的是 _config）

## 同步引擎关键
- 定时同步与文件监控**完全独立**：关闭监控不影响 `_check_schedule()` 执行，仅受"启用定时同步"开关控制
- `EXCLUDED_DIRS` = {node_modules, .git, __pycache__, venv, ...} — `_count_files` 和 `_sync_directory` 过滤必须一致
- `_quick_scan()` 添加目录前检测大目录（>500文件或 node_modules 等）
- `_sync_compressed()`：拷贝(0-100%)→压缩(0-100%)→上传(0-100%)，每阶段重置进度条
- 压缩模式：创建临时目录→拷贝文件+config.json→zip→上传→清理
- 连续错误≥10个 → 暂停10秒后继续
- **`sync_changed_files()` 路径匹配**：必须 `os.path.normpath(local_path)` 后再与 changes key 比较（tracker 存的是 normpath 版本），否则路径格式不一致导致匹配失败
- **`last_sync_time` 在 `_on_sync_finished` 中更新**（直接设置 `config._config['last_sync_time']`，不经过 `set_last_sync_time()` 避免额外 `_save()`）
- **`last_sync_action` 同位置持久化**（`config._config['last_sync_action'] = record.action`），`get_last_sync_action()` 读取，在状态卡片"最后同步"显示为 `HH:MM:SS (手动)`，tooltip 追加 `[手动]`
- **所有同步类型（含 auto）完成后都调 `flush_heatmap()`**，确保 `last_sync_time` 等变更同步到云端；热力图记录仅限 `manual` + `scheduled`
- **日志消息带 action 标签**：`sync_started` 发 `[手动/定时/自动] 开始同步...`，`_on_sync_completed` 发 `[手动/定时/自动] 同步完成: ...`
- **状态卡片"最后同步"显示类型**：`14:30:25 (手动)` / `19:00:00 (定时)`，tooltip 格式 `YYYY-MM-DD HH:MM:SS [手动]`

## 手动同步 — mtime 变更检测

手动/定时同步时，利用 mtime 快照跳过未变更文件，避免重复上传。

**数据流**：
```
sync_now(action='manual')
  → config.get_sync_state() 加载 {dir: {rel_path: mtime}} 快照
  → SyncWorker(sync_state=...) 创建
  → _sync_directory(local_path, dir_sync_state)
      → 对每个文件：os.path.getmtime() 与快照比对
      → 相同 → skipped_count++、continue（跳过上传）
      → 不同/新文件 → 上传 → 更新 _updated_sync_state
  → finished_with_result(record)
      → record.unchanged_count、record.updated_sync_state
  → _on_sync_finished()
      → config.update_sync_state_batch() 持久化新快照
  → _on_sync_completed()
      → file_count==0 && unchanged_count>0 → InfoBar.info("无需更新")
```

**存储**：`config.json` 的 `sync_state: {normpath(dir): {normpath(rel): mtime}}`。

**路径一致**：快照 key 和 `_sync_directory` 中 `os.path.relpath()` 都经过 `os.path.normpath()`，Windows 反斜杠统一。

**压缩模式**：`_sync_compressed()` 扫描目录内所有文件的 mtime，全部未变则跳过整个压缩上传。

**auto 同步不受影响**：`sync_state=None` 时不做变更检测，全量上传。

## 文件变更自动同步

**核心链路**：
```
watchdog 检测文件变更（watchdog 线程）
  → SyncEventHandler.on_modified/on_created/on_deleted
  → ChangeTracker.record_change() 记录变更
  → on_change_callback → SyncEngine._on_file_change()
  → self._file_changed.emit()（pyqtSignal 跨线程桥接）
  → _reset_debounce_timer()（主线程槽）
  → QTimer 防抖（默认 300 秒，可配置）
  → _on_debounce_timeout()
  → sync_changed_files()
  → sync_now(action='auto')
  → SyncWorker 执行上传
```

**⚠ 跨线程陷阱（关键）**：
- watchdog 的 `Observer` 在自己的线程中运行
- `_on_file_change` 回调在 **watchdog 线程**中被调用
- **QTimer 只能在主线程操作**，跨线程调用 `QTimer.start()` 是未定义行为
- **正确做法**：用 `pyqtSignal` 桥接 → 主线程槽函数操作 QTimer
```python
_file_changed = pyqtSignal()  # 类级别信号

# __init__ 中连接
self._file_changed.connect(self._reset_debounce_timer)

# watchdog 线程中发射信号（线程安全）
def _on_file_change(self, ...):
    self._file_changed.emit()

# 主线程槽
@pyqtSlot()
def _reset_debounce_timer(self):
    interval = self.config.get_change_debounce_seconds()
    self._change_debounce_timer.setInterval(interval * 1000)
    self._change_debounce_timer.start()
```

**防抖周期配置**：
- `config.change_debounce_seconds`（默认 300 秒 = 5 分钟）
- UI 控件：SyncPage 的 `debounce_combo`（ComboBox，8档：30秒~1小时）
- 动态读取：每次 `_reset_debounce_timer` 从 config 读取最新值

**sync_changed_files 陷阱**：
- 仅在 `sync_now()` 返回 `True` 时才清除 `ChangeTracker`
- 如果 `sync_now()` 返回 `False`（同步正在进行中），保留变更记录等待下次触发
- **⚠ 必须传入 `changed_dirs` 和 `changed_files`**：`sync_changed_files()` 过滤了变更目录，但原代码调用 `sync_now(action='auto')` 时没有传入 → `sync_now` 内部重新取全部 `watch_dirs` → **自动同步变成了全量同步**。修复：`sync_now` 增加 `watch_dirs` + `changed_files` 参数，`SyncWorker.run()` 在有 `changed_files` 时调用 `_sync_specific_files()` 只上传变更文件

## 配置保存 → 云同步 级联链
`_on_sync_finished()` → `config.add_heatmap_record()` → `config.flush_heatmap()` → `config._save()` → `_notify_save()` → `SyncEngine._schedule_cloud_sync()` → 3s 防抖 → `_sync_config_to_cloud()`
- `_syncing_config` 标志位防止递归触发
- **⚠ 防抖定时器** `_cloud_sync_timer`（3s）：每次 `_save()` 触发 `_schedule_cloud_sync()` 重置定时器，3s 无新保存后才真正上传 → 避免同步完成时连续两次 `_save()` 导致双重 HTTP 请求 + UI 卡死
- **手动「备份到云端」按钮**直接调用 `_sync_config_to_cloud()`，不经过防抖
- **⚠ 测试陷阱**：`config.set_xxx()` 会触发 `_save()` → `_schedule_cloud_sync()` → 3s 后 HTTP 请求（假凭据时阻塞 60s）。测试中直接设 `config._config['key'] = value` 可避免触发
- **`last_sync_time` 直接设置 `_config`**，不再通过 `set_last_sync_time()`（避免额外的 `_save()` 调用）

## 热力图
- 数据持久化在 `config["heatmap_records"]`，每次同步完成后写入，启动时加载
- **⚠ 每条同步创建一条汇总记录**（`count = record.file_count`），而非每文件一条（修复前各记录 count=1，重启后无法区分单次同步和多次）
- `_on_sync_finished()` 调用 `add_heatmap_record(directory, time, file_count, record.action)` 正确传递 action 类型
- `ChangeRecord` 包含 `action` 字段标记同步类型：`'manual'` / `'scheduled'` / `'auto'`
- 云端导入/导出均保留 `heatmap_records`（`_merge_imported` 合并除 `watch_dirs` 外的所有 key）
- `navigate(1)` = 左箭头 = 往更早翻页，`navigate(-1)` = 右箭头 = 回最近
- `_apply_records()` 每次先清空 `cell.changes` 和 `cell.total_count` 再填充
- 点击单元格 → `HeatmapDetailDialog`（树形展示目录→时间+上传类型）
- 详情弹窗时间条目格式：`⏰ HH:MM:SS  📋手动上传` / `⏰定时上传` / `🔄自动上传`
- 悬停 tooltip 也在时间后标注 `[手动]` / `[定时]` / `[自动]`
- **时间显示 tooltip 约定**：任何显示缩写时间的地方（热力图悬停 `HH:MM:SS`、详情弹窗 `⏰ HH:MM:SS`、状态卡片"最后同步" `HH:MM:SS`、历史表格时间列），都必须加 `setToolTip()` 显示完整 `YYYY-MM-DD HH:MM:SS`
- **两条数据路径**：
  1. 持久化：`_on_sync_finished()` → `config.add_heatmap_record()` → 存 JSON → 重启后 `load_records()` 还原（仅 `manual` + `scheduled`）
  2. 实时：`_on_sync_completed()` → `update_heatmap(changes)` → `add_changes_batch()`（仅 `manual` + `scheduled`，含 `action` 字段）
- **auto 同步不写入热力图**，仅记录到同步历史表和运行日志
- **file_count=0 时也创建记录**（手动/定时同步无变更时），热力图单元格呈灰色但记录存在

## 时间选择器
- **"启用定时同步"开关已移入此卡片**（不再在"同步操作"卡片中），关闭后时间选择面板变暗（`QGraphicsOpacityEffect(0.35)` + `setEnabled(False)`）
- `is_schedule_enabled()` 默认 `False`（新用户定时同步默认关闭，避免监控未开时意外触发）
- `MAX_VISIBLE = 3`，≤3直接展开，>3出现滚动条
- 用 `_rebuild_ui()` 在两模式间切换，维护 `_pickers` + `_cards` 双列表
- 删除按钮用索引 `idx_capture` 避免 lambda 闭包引用问题
- 开关状态切换 → `_on_schedule_toggle()` → `config.set_schedule_enabled()` + `_update_schedule_picker_state()`

## 云端浏览
- **`CloudBrowserDialog`** 用 `execute_request('list')` 获取目录（非 `client.list()`）
- **目录检测**：`_parse_propfind_response()` 同时检查 `href.endswith('/')` 和 `<resourcetype><collection/>`（坚果云目录 href 不一定以 `/` 结尾！）
- **`is_remote_dir()` 只有一个版本**（第371行）— 仅检查 `path.endswith('/')`，**绝不**调 `client.is_dir()`（内部调 `check()` → 坚果云403）
- **`download_file()`** 用 `execute_request('download', ...)` 直接 GET — `client.download_sync()` 内部调 `is_dir()` → `check()` → 失败
- **`_load_dir()`** 在 `rstrip('/')` **之前**先保存 `is_dir` 标志，避免丢失目录信息
- **`itemExpanded` 信号只在 `_load_root()` 连接一次**（先 disconnect 再 connect），不在 `_load_dir()` 中重复连接
- **URL 编码**：显示名用 `unquote()` 解码中文（坚果云返回 `%e6%88%91...`），远程路径保持 URL 编码
- **独立客户端**：`_open_cloud_browser()` 创建 `WebDAVClient(remote_base_path='/')` 从服务器根目录浏览，不受用户配置的 `remote_base_path` 限制
- **`QTreeWidgetItem` 不在 qfluentwidgets 中！** 必须从 `PyQt6.QtWidgets` 导入。从 qfluentwidgets 导入会导致 `ImportError` → 闪退

## 配置云同步
- 自动：每次 `_save()` → 回调 → `_schedule_cloud_sync()`（防抖 3s）→ `_sync_config_to_cloud()`（`has_significant_data()` 防止空覆盖）
- 手动：「备份到云端」按钮、“从云端导入”按钮
- 导入不覆盖当前密码，且保留 `heatmap_records`、`change_debounce_seconds` 等字段
- 配置文件存储在云端 `/WebDAVSyncSettings/config.json`

## 同步历史持久化
- `ConfigManager.add_sync_history_record()` 将 `record.to_dict()` 写入 `config.json` 的 `sync_history` 数组（最多 100 条）
- `_on_sync_finished()` 中对所有同步类型（含 auto）都调用 `add_sync_history_record()`
- 启动时 `SyncStatusPage.__init__()` 调用 `config.get_sync_history()` 并倒序填充历史表格
- 持久化与 `flush_heatmap()` 共用一次 `_save()`

## GUI 运行日志持久化
- `LogPage.append_log()` 每 10 条日志自动保存到 `gui_log_persist.txt`（应用目录下）
- 启动时 `LogPage._load_persisted_log()` 恢复最近 2000 行日志（纯文本，尝试检测级别着色）
- 清空日志时同步清空持久化文件
- `MainWindow._quit_app()` 退出时主动保存日志

## 文件监控 quirks
- **`DirectoryMonitor.remove_watch()`** 不支持动态 unschedule → 停止并重建整个 `Observer` 实例（`file_monitor.py:186-199`）
- **`get_icon_path()`** 在 `gui/main_window.py` 中用双 `dirname`（因为 gui/ 子目录），不同于根目录 `main.py` 的单 `dirname`
- **`ChangeTracker` 防抖** 2s，同一文件短时间内多次变更只记录一次（与 QTimer 防抖独立）
- **监控状态持久化**：`config.monitoring_enabled` 保存开关状态，启动时自动恢复（`_auto_start_monitoring`）
- **待处理变更持久化**：每次防抖定时器启动时，`_save_pending_changes()` 将 ChangeTracker 的变更写入 `config._config['pending_changes']`；启动时 `_restore_pending_changes()` 恢复并重启防抖定时器；同步成功后 `clear_pending_changes()` 清除

## 测试文件
- `test_jianguoyun.py` 含真实凭据，**勿公开提交**
- `test_full.py` 列索引随表格结构变更调整（当前8列：名称|本地路径|远程路径|模式|备注|编辑|状态|操作）
- `test_extreme.py` 使用全局 `_app` 单例，所有测试函数共享同一个 QApplication 窗口
- `test_auto_sync_e2e.py` — 端到端测试：文件变更→自动上传到坚果云（需真实凭据）
- `test_compress_e2e.py` — 端到端测试：压缩上传 + 可配置变更周期（需真实凭据）
- `test_change_detection.py` — 单元测试：mtime 变更检测（mock WebDAV，无需凭据）

## webdav3 `check()` 替代方案总结

| 操作 | ❌ 原 API（失败） | ✅ 替代（execute_request） |
|------|------------------|--------------------------|
| 创建目录 | `client.mkdir()` | `execute_request('mkdir', path)` |
| 上传文件 | `client.upload_sync()` | `execute_request('upload', urn.quote(), data=fh)` |
| 列出目录 | `client.list()` | `execute_request('list', path)` + XML 解析 |
| 下载文件 | `client.download_sync()` | `execute_request('download', path)` |
| 检查存在 | `client.check()` | 直接 MKCOL 或 PROPFIND，捕获异常判断 |

## test_connection 的 remote_base_path 处理
设置远程基础路径后，`_get_client()` 会把 `webdav_root` 设成该值 → `client.list()` 列的是子目录而非根目录。
**正确顺序**：
1. 先清空 `webdav_root`，`client.list()` 测根目录连通性
2. 根通 → 在不设 root 的客户端上 `_ensure_remote_dir(saved_root)` 创建目标目录
3. 恢复 `webdav_root` → 后续操作自动拼接路径

## 关联技能
- `webdav-sync-tool` — 本项目的开发技巧合集（坚果云兼容、PyQt6 陷阱、配置同步）
- `webdav-development` — WebDAV 协议全栈开发（已含 execute_request 模式）
- `pyqt6-ui-development-rules` — PyQt6 最佳实践（已含 Import 陷阱 + Lambda 闭包 + 跨线程信号桥接）
