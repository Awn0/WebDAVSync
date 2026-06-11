"""
同步引擎模块 - 协调WebDAV客户端和文件监控，执行同步操作
"""
import os
import time
import logging
import shutil
import tempfile
import zipfile
from datetime import datetime
from typing import Optional, List, Dict, Callable
from PyQt6.QtCore import QObject, pyqtSignal, QThread, QTimer, pyqtSlot

from webdav_client import WebDAVClient
from file_monitor import DirectoryMonitor
from config_manager import ConfigManager

logger = logging.getLogger('WebDAVSync')


class SyncRecord:
    """同步记录"""

    def __init__(self, local_path: str, remote_path: str, action: str,
                 status: str = "pending", file_count: int = 0, dir_name: str = ""):
        self.local_path = local_path
        self.remote_path = remote_path
        self.dir_name = dir_name  # 目录名称（用于热力图显示）
        self.action = action  # 'auto' | 'manual' | 'scheduled'
        self.status = status  # 'pending' | 'running' | 'success' | 'failed'
        self.file_count = file_count
        self.start_time = datetime.now()
        self.end_time: Optional[datetime] = None
        self.files_synced: List[str] = []
        self.errors: List[str] = []
        self.unchanged_count: int = 0  # 未变更跳过的文件数
        self.updated_sync_state: dict = {}  # {dir_path: {rel_path: mtime}} 内存传递

    @property
    def duration(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return 0

    def to_dict(self) -> dict:
        return {
            'local_path': self.local_path,
            'remote_path': self.remote_path,
            'dir_name': self.dir_name,
            'action': self.action,
            'status': self.status,
            'file_count': self.file_count,
            'unchanged_count': self.unchanged_count,
            'start_time': self.start_time.strftime('%Y-%m-%d %H:%M:%S'),
            'end_time': self.end_time.strftime('%Y-%m-%d %H:%M:%S') if self.end_time else '',
            'duration': f"{self.duration:.1f}s",
            'files_synced': self.files_synced[:20],  # 最多记录20个文件
            'errors': self.errors[:10]
        }


class SyncWorker(QThread):
    """同步工作线程 - 在后台执行同步操作"""
    progress = pyqtSignal(str)  # 进度消息
    progress_percent = pyqtSignal(int, str)  # 进度百分比和当前文件名
    scanning_dir = pyqtSignal(str, int)  # 正在扫描目录 (目录名, 已扫描文件数)
    scanning_finished = pyqtSignal(str, int)  # 扫描完成 (目录名, 总文件数)
    sync_phase = pyqtSignal(str)  # 当前同步阶段 (拷贝/压缩/上传)
    finished_with_result = pyqtSignal(object)  # SyncRecord
    error = pyqtSignal(str)

    def __init__(self, webdav_client: WebDAVClient, watch_dirs: list,
                 action: str = 'manual', sync_state: dict = None,
                 changed_files: dict = None, parent=None):
        super().__init__(parent)
        self.webdav_client = webdav_client
        self.watch_dirs = watch_dirs
        self.action = action
        self.sync_state = sync_state or {}  # {dir_path: {rel_path: mtime}}
        self._updated_sync_state: dict = {}  # 本次同步更新的 mtime 快照
        # changed_files: {normpath(dir): set(rel_paths)} — auto 同步时只上传这些文件
        self.changed_files = changed_files or {}

    def run(self):
        """执行同步"""
        for dir_config in self.watch_dirs:
            local_path = dir_config.get('local_path', '')
            remote_path = dir_config.get('remote_path', '/')
            name = dir_config.get('name', os.path.basename(local_path))
            norm_local = os.path.normpath(local_path)

            if not dir_config.get('enabled', True):
                self.progress.emit(f"跳过已禁用的目录: {name}")
                continue

            if not os.path.isdir(local_path):
                self.error.emit(f"本地目录不存在: {local_path}")
                continue

            record = SyncRecord(local_path, remote_path, self.action, dir_name=name)
            record.status = 'running'
            self.progress.emit(f"开始同步: {name}")

            # 获取该目录的历史同步状态（所有同步类型都做变更检测）
            dir_sync_state = self.sync_state.get(norm_local, {}) if self.sync_state else {}

            # auto 同步：如果有指定变更文件列表，只上传这些文件（不受 compress 限制）
            specific_files = self.changed_files.get(norm_local)

            try:
                if specific_files and self.action == 'auto':
                    # auto 模式 → 只上传变更的文件
                    synced, errors = self._sync_specific_files(
                        local_path, remote_path, record, specific_files
                    )
                elif dir_config.get('compress', False):
                    synced, errors = self._sync_compressed(
                        local_path, remote_path, record, name, dir_sync_state
                    )
                else:
                    synced, errors = self._sync_directory(
                        local_path, remote_path, record, dir_sync_state
                    )
                record.file_count = len(synced)
                record.files_synced = synced
                record.errors = errors
                record.status = 'success' if not errors else 'partial'
                record.end_time = datetime.now()

                # 将本目录更新的 mtime 快照合并到 record
                if self._updated_sync_state.get(os.path.normpath(local_path)):
                    record.updated_sync_state = {
                        os.path.normpath(local_path):
                            self._updated_sync_state[os.path.normpath(local_path)]
                    }

                # 构建完成消息
                parts = [f"{len(synced)}个文件"]
                if record.unchanged_count > 0:
                    parts.append(f"{record.unchanged_count}个未变更")
                if errors:
                    parts.append(f"{len(errors)}个错误")
                parts.append(f"耗时{record.duration:.1f}秒")
                self.progress.emit(f"同步完成: {name} ({', '.join(parts)})")
            except Exception as e:
                record.status = 'failed'
                record.errors = [str(e)]
                record.end_time = datetime.now()
                self.error.emit(f"同步失败 [{name}]: {e}")

            self.finished_with_result.emit(record)

    # 常见需要排除的目录和文件类型
    EXCLUDED_DIRS = {
        'node_modules', '.git', '__pycache__', '.svn', '.hg',
        'venv', '.venv', 'env', '.env', '.tox', '.eggs',
        'build', 'dist', '.mypy_cache', '.pytest_cache',
        '.ruff_cache', '.idea', '.vscode', '.DS_Store',
    }
    EXCLUDED_FILE_EXTENSIONS = {
        '.tmp', '.temp', '.log', '.lock', '.pyc', '.pyo',
    }

    def _count_files(self, local_path: str, dir_name: str = "") -> int:
        """统计目录下的文件总数（带扫描进度信号）"""
        total = 0
        for root, dirs, files in os.walk(local_path):
            # 过滤隐藏目录和常见排除目录
            dirs[:] = [
                d for d in dirs 
                if not d.startswith('.') and d not in self.EXCLUDED_DIRS
            ]
            for filename in files:
                # 跳过隐藏文件和临时文件
                if filename.startswith('.') or \
                   os.path.splitext(filename)[1].lower() in self.EXCLUDED_FILE_EXTENSIONS:
                    continue
                total += 1

        # 发射扫描完成信号
        self.scanning_finished.emit(dir_name or os.path.basename(local_path), total)
        return total

    def _sync_directory(self, local_path: str, remote_path: str,
                        record: SyncRecord, dir_sync_state: dict = None) -> tuple:
        """同步单个目录（优化版：批量处理+错误控制+变更检测）"""
        synced_files = []
        errors = []
        skipped_count = 0

        # 初始化本目录的更新快照
        norm_local = os.path.normpath(local_path)
        if norm_local not in self._updated_sync_state:
            self._updated_sync_state[norm_local] = {}

        # 是否启用变更检测（仅手动/定时同步时传入 sync_state）
        check_changes = dir_sync_state is not None

        # 先统计总文件数（扫描阶段）
        dir_name = record.dir_name or os.path.basename(local_path)
        self.progress.emit(f"正在扫描目录: {dir_name}")
        self.scanning_dir.emit(dir_name, 0)
        total_files = self._count_files(local_path, dir_name)
        current_file = 0
        
        # 错误计数器（连续错误过多时暂停）
        consecutive_errors = 0
        max_consecutive_errors = 10  # 连续10个错误后暂停

        for root, dirs, files in os.walk(local_path):
            # 过滤隐藏目录和常见排除目录（与 _count_files 保持一致）
            dirs[:] = [
                d for d in dirs 
                if not d.startswith('.') and d not in self.EXCLUDED_DIRS
            ]

            for filename in files:
                # 跳过隐藏文件和临时文件
                if filename.startswith('.') or \
                   os.path.splitext(filename)[1].lower() in self.EXCLUDED_FILE_EXTENSIONS:
                    continue

                current_file += 1
                local_file = os.path.join(root, filename)
                rel_path = os.path.relpath(local_file, local_path)

                # 变更检测：比较 mtime，未变更则跳过
                if check_changes:
                    try:
                        current_mtime = os.path.getmtime(local_file)
                    except OSError:
                        current_mtime = 0
                    # 文件已在快照中且 mtime 未变 → 跳过
                    if rel_path in dir_sync_state and dir_sync_state[rel_path] == current_mtime:
                        skipped_count += 1
                        # 将已知的 mtime 带入更新快照（保持连续性）
                        self._updated_sync_state[norm_local][rel_path] = current_mtime
                        continue

                remote_file = f"{remote_path.rstrip('/')}/{rel_path}".replace('\\', '/')

                # 发射进度信号
                self.progress.emit(f"[{current_file}/{total_files}] 上传: {rel_path}")
                self.progress_percent.emit(
                    int(current_file / total_files * 100) if total_files > 0 else 0,
                    rel_path
                )

                try:
                    if self.webdav_client.upload_file(local_file, remote_file, retry_count=3):
                        synced_files.append(rel_path)
                        self.progress.emit(f"✓ 上传成功: {rel_path}")
                        consecutive_errors = 0  # 重置连续错误计数
                        # 更新该文件的 mtime 快照
                        if check_changes:
                            self._updated_sync_state[norm_local][rel_path] = \
                                os.path.getmtime(local_file)
                    else:
                        errors.append(f"上传失败: {rel_path}")
                        consecutive_errors += 1
                        
                        # 连续错误过多，暂停+提示
                        if consecutive_errors >= max_consecutive_errors:
                            remaining = len(files) - current_file
                            self.progress.emit(
                                f"⚠️ 连续{consecutive_errors}个文件上传失败，"
                                f"可能是网络问题或触发了服务器限流\n"
                                f"⏸️ 暂停10秒后继续 (剩余约{remaining}个文件)"
                            )
                            time.sleep(10)
                            consecutive_errors = 0
                except Exception as e:
                    errors.append(f"上传异常 [{rel_path}]: {e}")
                    consecutive_errors += 1

        record.unchanged_count = skipped_count
        return synced_files, errors

    def _sync_specific_files(self, local_path: str, remote_path: str,
                             record: SyncRecord, specific_files: set) -> tuple:
        """
        只上传指定的变更文件（auto 同步专用）
        specific_files: set of relative paths
        """
        synced_files = []
        errors = []
        norm_local = os.path.normpath(local_path)
        if norm_local not in self._updated_sync_state:
            self._updated_sync_state[norm_local] = {}

        total = len(specific_files)
        self.progress.emit(f"检测到 {total} 个文件变更，开始上传...")

        for i, rel_path in enumerate(sorted(specific_files)):
            local_file = os.path.join(local_path, rel_path)

            # 文件可能已被删除
            if not os.path.isfile(local_file):
                self.progress.emit(f"⏭️ 已删除，跳过: {rel_path}")
                continue

            remote_file = f"{remote_path.rstrip('/')}/{rel_path}".replace('\\', '/')

            self.progress.emit(f"[{i+1}/{total}] 上传: {rel_path}")
            self.progress_percent.emit(
                int((i + 1) / max(total, 1) * 100), rel_path
            )

            try:
                if self.webdav_client.upload_file(local_file, remote_file, retry_count=3):
                    synced_files.append(rel_path)
                    self.progress.emit(f"✓ 上传成功: {rel_path}")
                    # 更新 mtime 快照
                    self._updated_sync_state[norm_local][rel_path] = \
                        os.path.getmtime(local_file)
                else:
                    errors.append(f"上传失败: {rel_path}")
            except Exception as e:
                errors.append(f"上传异常 [{rel_path}]: {e}")

        return synced_files, errors

    def _sync_compressed(self, local_path: str, remote_path: str,
                         record: SyncRecord, dir_name: str,
                         dir_sync_state: dict = None) -> tuple:
        """
        压缩目录为 zip → 上传 → 清理中间文件
        进度：0-30% 拷贝 → 30-50% 压缩 → 50-100% 上传
        支持变更检测：若目录内所有文件 mtime 未变，跳过压缩上传
        """
        synced_files = []
        errors = []
        skipped_count = 0

        # 变更检测：检查目录中所有文件的 mtime
        check_changes = dir_sync_state is not None
        norm_local = os.path.normpath(local_path)
        if norm_local not in self._updated_sync_state:
            self._updated_sync_state[norm_local] = {}

        if check_changes:
            all_unchanged = True
            for item in os.listdir(local_path):
                src = os.path.join(local_path, item)
                if os.path.isfile(src):
                    rel = os.path.relpath(src, local_path)
                    mtime = os.path.getmtime(src)
                    # 无论是否匹配，都更新 mtime 快照
                    self._updated_sync_state[norm_local][rel] = mtime
                    if rel in dir_sync_state and dir_sync_state[rel] == mtime:
                        skipped_count += 1
                    else:
                        all_unchanged = False
                elif os.path.isdir(src) and not item.startswith('.'):
                    for root, dirs, files in os.walk(src):
                        dirs[:] = [d for d in dirs if not d.startswith('.')]
                        for f in files:
                            sp = os.path.join(root, f)
                            rel = os.path.relpath(sp, local_path)
                            mtime = os.path.getmtime(sp)
                            # 无论是否匹配，都更新 mtime 快照
                            self._updated_sync_state[norm_local][rel] = mtime
                            if rel in dir_sync_state and dir_sync_state[rel] == mtime:
                                skipped_count += 1
                            else:
                                all_unchanged = False

            if all_unchanged and skipped_count > 0:
                record.unchanged_count = skipped_count
                self.progress.emit(f"⏭️ {dir_name}: 所有文件未变更，跳过压缩上传")
                return synced_files, errors

        try:
            # === 阶段1：拷贝 (0-100% = 拷贝进度) ===
            self.sync_phase.emit("拷贝")
            self.progress.emit(f"正在压缩目录: {dir_name}")
            self.progress_percent.emit(0, f"准备: {dir_name}")

            tmp_dir = tempfile.mkdtemp(prefix='webdavsync_')
            pack_dir = os.path.join(tmp_dir, dir_name)
            os.makedirs(pack_dir, exist_ok=True)

            # 收集所有需要拷贝的文件
            copy_tasks = []
            for item in os.listdir(local_path):
                src = os.path.join(local_path, item)
                if os.path.isfile(src):
                    copy_tasks.append(('file', src, os.path.join(pack_dir, item)))
                elif os.path.isdir(src) and not item.startswith('.'):
                    for root, dirs, files in os.walk(src):
                        dirs[:] = [d for d in dirs if not d.startswith('.')]
                        for f in files:
                            sp = os.path.join(root, f)
                            dp = os.path.join(pack_dir, os.path.relpath(sp, src))
                            copy_tasks.append(('file', sp, dp))

            # 拷贝 config.json
            from config_manager import get_config_path
            config_path = get_config_path()
            if os.path.exists(config_path):
                copy_tasks.append(('file', config_path, os.path.join(pack_dir, 'config.json')))

            total_copies = len(copy_tasks)
            for i, (_, src, dst) in enumerate(copy_tasks):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
                pct = int(i / max(total_copies, 1) * 100)
                self.progress_percent.emit(pct, f"拷贝: {os.path.basename(src)}")

            # === 阶段2：压缩 (0-100% = 压缩进度) ===
            self.sync_phase.emit("压缩")
            zip_name = f"{dir_name}.zip"
            zip_path = os.path.join(tmp_dir, zip_name)
            self.progress_percent.emit(30, f"压缩中: {zip_name}")

            # 统计压缩文件数
            all_files = []
            for root, dirs, files in os.walk(pack_dir):
                for f in files:
                    all_files.append(os.path.join(root, f))

            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for i, file_path in enumerate(all_files):
                    arcname = os.path.relpath(file_path, pack_dir)
                    zf.write(file_path, arcname)
                    pct = int(i / max(len(all_files), 1) * 100)
                    self.progress_percent.emit(pct, f"压缩: {os.path.basename(file_path)}")

            zip_size = os.path.getsize(zip_path)
            self.progress.emit(f"压缩完成: {zip_name} ({zip_size / 1024:.0f} KB)")

            # === 阶段3：上传 (0-100% = 上传进度) ===
            self.sync_phase.emit("上传")
            remote_zip = f"{remote_path.rstrip('/')}/{zip_name}"
            self.progress_percent.emit(50, f"上传: {zip_name}")
            self.progress.emit(f"开始上传: {zip_name}")

            success = self.webdav_client.upload_file(zip_path, remote_zip, retry_count=3)
            if success:
                synced_files.append(zip_name)
                self.progress_percent.emit(100, zip_name)
                self.progress.emit(f"上传完成: {zip_name}")
            else:
                errors.append(f"上传失败: {zip_name}")

            # === 清理 ===
            shutil.rmtree(tmp_dir, ignore_errors=True)
            self.progress.emit(f"已完成: {dir_name} (压缩模式)")

        except Exception as e:
            errors.append(f"压缩同步失败: {str(e)}")
            self.progress.emit(f"压缩同步出错: {e}")
            try:
                if 'tmp_dir' in dir():
                    shutil.rmtree(tmp_dir, ignore_errors=True)
            except Exception:
                pass

        return synced_files, errors


class SyncEngine(QObject):
    """同步引擎 - 协调各模块完成同步任务"""

    sync_started = pyqtSignal(str)  # 同步开始消息
    sync_progress = pyqtSignal(str)  # 同步进度消息
    sync_progress_percent = pyqtSignal(int, str)  # 进度百分比和当前文件名
    sync_scanning = pyqtSignal(str, int)  # 正在扫描目录 (目录名, 已扫描文件数)
    sync_scanning_finished = pyqtSignal(str, int)  # 扫描完成 (目录名, 总文件数)
    sync_phase = pyqtSignal(str)  # 同步阶段 (拷贝/压缩/上传)
    sync_completed = pyqtSignal(object)  # 同步完成 (SyncRecord)
    sync_error = pyqtSignal(str)  # 同步错误
    config_imported = pyqtSignal(bool, str)  # 从云端导入配置结果
    _file_changed = pyqtSignal()  # 内部信号：文件变更（跨线程桥接）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = ConfigManager()
        self.webdav_client = WebDAVClient()
        self.monitor = DirectoryMonitor()
        self._sync_history: List[dict] = []
        self._current_worker: Optional[SyncWorker] = None
        self._last_sync_time: Optional[datetime] = None
        self._syncing_config = False  # 防止递归触发

        # 防抖定时器：文件变更后延迟触发同步（避免批量修改时频繁上传）
        # 间隔从配置动态读取，默认 300 秒（5 分钟）
        self._change_debounce_timer = QTimer(self)
        self._change_debounce_timer.setSingleShot(True)
        self._change_debounce_timer.timeout.connect(self._on_debounce_timeout)

        # 云端同步防抖定时器：避免每次 _save() 都立即触发 HTTP 请求阻塞 UI
        self._cloud_sync_timer = QTimer(self)
        self._cloud_sync_timer.setSingleShot(True)
        self._cloud_sync_timer.setInterval(3000)  # 3 秒防抖
        self._cloud_sync_timer.timeout.connect(self._sync_config_to_cloud)

        # 跨线程桥接：watchdog 线程 → 主线程（QTimer 只能在主线程操作）
        self._file_changed.connect(self._reset_debounce_timer)

        # 初始化WebDAV配置
        self._load_webdav_config()

        # 设置监控回调
        self.monitor.set_change_callback(self._on_file_change)

        # 启动时恢复待处理变更（防止防抖窗口内重启丢失）
        QTimer.singleShot(2000, self._restore_pending_changes)

    def _load_webdav_config(self):
        """从配置加载WebDAV参数"""
        webdav_cfg = self.config.get_webdav_config()
        if webdav_cfg.get('url'):
            self.webdav_client.configure(
                url=webdav_cfg['url'],
                username=webdav_cfg['username'],
                password=webdav_cfg['password'],
                remote_base_path=webdav_cfg.get('remote_base_path', '/')
            )

    def reload_webdav_config(self):
        """重新加载WebDAV配置"""
        self._load_webdav_config()

    def _on_file_change(self, watch_dir: str, rel_path: str, action: str):
        """文件变更回调（watchdog 线程） — 发射信号到主线程重置防抖定时器"""
        if self.config.get('sync_on_change', True):
            logger.info(f"检测到文件变更: {watch_dir}/{rel_path} ({action})")
            # 通过信号桥接到主线程（QTimer 只能在主线程操作）
            self._file_changed.emit()

    @pyqtSlot()
    def _reset_debounce_timer(self):
        """主线程槽 — 重置防抖定时器（动态读取配置的变更周期）"""
        interval_sec = self.config.get_change_debounce_seconds()
        self._change_debounce_timer.setInterval(interval_sec * 1000)
        self._change_debounce_timer.start()
        # 持久化待处理变更记录（防止防抖窗口内重启丢失）
        self._save_pending_changes()

    def _on_debounce_timeout(self):
        """防抖定时器超时 — 触发变更文件同步"""
        logger.info("防抖定时器到期，开始同步变更文件...")
        self.sync_changed_files()

    def _save_pending_changes(self):
        """持久化 ChangeTracker 的待处理变更到 config.json"""
        try:
            changes = self.monitor.tracker.get_all_changes()
            if changes:
                # 转换 set 为 list（JSON 序列化）
                serializable = {
                    d: {'action': v['action'], 'files': sorted(v['files'])}
                    for d, v in changes.items() if v.get('files')
                }
                if serializable:
                    self.config._config['pending_changes'] = serializable
        except Exception as e:
            logger.debug(f"保存待处理变更失败: {e}")

    def _restore_pending_changes(self):
        """启动时从 config.json 恢复待处理变更到 ChangeTracker"""
        try:
            pending = self.config.get_pending_changes()
            if pending:
                logger.info(f"恢复待处理变更: {sum(len(v['files']) for v in pending.values())} 个文件")
                for watch_dir, info in pending.items():
                    for filepath in info['files']:
                        self.monitor.tracker._changes.setdefault(watch_dir, {
                            'action': info.get('action', 'upload'), 'files': set()
                        })
                        self.monitor.tracker._changes[watch_dir]['files'].add(filepath)
                        self.monitor.tracker._changes[watch_dir]['action'] = info.get('action', 'upload')
                # 有遗留变更 → 启动防抖定时器
                self._file_changed.emit()
        except Exception as e:
            logger.debug(f"恢复待处理变更失败: {e}")

    def start_monitoring(self):
        """启动目录监控"""
        watch_dirs = self.config.get_watch_dirs()
        for dir_config in watch_dirs:
            if dir_config.get('enabled', True):
                local_path = dir_config['local_path']
                if os.path.isdir(local_path):
                    self.monitor.add_watch(local_path)
                    self.sync_progress.emit(f"已监控: {dir_config.get('name', local_path)}")

    def stop_monitoring(self):
        """停止目录监控"""
        self.monitor.stop()

    def sync_now(self, action: str = 'manual', watch_dirs: list = None,
                 changed_files: dict = None) -> bool:
        """立即执行同步
        watch_dirs: 要同步的目录列表（默认从配置读取全部）
        changed_files: {normpath(dir): set(rel_paths)} auto 模式下只上传这些文件
        """
        if self._current_worker and self._current_worker.isRunning():
            self.sync_error.emit("🔄 同步正在进行中，请等待当前同步完成")
            return False

        if watch_dirs is None:
            watch_dirs = self.config.get_watch_dirs()
        if not watch_dirs:
            self.sync_error.emit(
                "📂 没有配置监控目录\n\n"
                "请先在「监控目录」页面添加要同步的本地目录"
            )
            return False

        # 检查是否有启用的目录
        enabled_dirs = [d for d in watch_dirs if d.get('enabled', True)]
        if not enabled_dirs:
            self.sync_error.emit(
                "⏸️ 所有监控目录都已禁用\n\n"
                "请在「监控目录」页面启用至少一个目录"
            )
            return False

        # 检查启用的目录在磁盘上是否存在
        missing_dirs = [d for d in enabled_dirs if not os.path.isdir(d.get('local_path', ''))]
        if missing_dirs:
            names = "、".join([d.get('name', d['local_path']) for d in missing_dirs])
            self.sync_error.emit(
                f"❌ 以下目录不存在或无法访问：{names}\n\n"
                f"可能原因：\n"
                f"1. 外接硬盘/U盘未连接\n"
                f"2. 目录已被移动或删除\n"
                f"3. 网络路径（NAS）未挂载\n\n"
                f"请检查后重试"
            )
            return False

        webdav_cfg = self.config.get_webdav_config()
        if not webdav_cfg.get('url'):
            self.sync_error.emit(
                "⚙️ WebDAV 未配置\n\n"
                "请先在「WebDAV设置」页面填写服务器信息并测试连接"
            )
            return False
        if not webdav_cfg.get('username'):
            self.sync_error.emit(
                "⚙️ 用户名未填写\n\n"
                "请在「WebDAV设置」页面填写用户名"
            )
            return False
        if not webdav_cfg.get('password'):
            self.sync_error.emit(
                "⚙️ 密码未填写\n\n"
                "请在「WebDAV设置」页面填写密码\n"
                "坚果云用户请使用「应用密码」而非登录密码"
            )
            return False

        action_labels = {'manual': '手动', 'scheduled': '定时', 'auto': '自动'}
        action_label = action_labels.get(action, action)
        self.sync_started.emit(f"[{action_label}] 开始同步...")
        self._last_sync_time = datetime.now()

        # 启动本次同步的本地累加器（不写入 config，无变更时不覆盖上次有效值）
        self._session_file_count = 0

        # 加载 mtime 快照用于变更检测（所有同步类型）
        sync_state = self.config.get_sync_state()

        self._current_worker = SyncWorker(
            webdav_client=self.webdav_client,
            watch_dirs=watch_dirs,
            action=action,
            sync_state=sync_state,
            changed_files=changed_files
        )
        self._current_worker.progress.connect(self.sync_progress.emit)
        self._current_worker.progress_percent.connect(self.sync_progress_percent.emit)
        self._current_worker.scanning_dir.connect(self.sync_scanning.emit)
        self._current_worker.scanning_finished.connect(self.sync_scanning_finished.emit)
        self._current_worker.sync_phase.connect(self.sync_phase.emit)
        self._current_worker.finished_with_result.connect(self._on_sync_finished)
        self._current_worker.error.connect(self.sync_error.emit)
        self._current_worker.start()
        return True

    def sync_changed_files(self):
        """同步变更的文件"""
        changes = self.monitor.tracker.get_all_changes()
        if not changes:
            self.sync_progress.emit("没有检测到文件变更")
            return

        all_watch_dirs = self.config.get_watch_dirs()
        # 只同步有变更的目录，并提取具体变更的文件列表
        changed_dirs = []
        changed_files = {}  # {normpath(dir): set(rel_paths)}
        for dir_config in all_watch_dirs:
            local_path = os.path.normpath(dir_config['local_path'])
            # changes 的 key 经过 os.path.normpath 处理，需要统一比较
            if local_path in changes:
                changed_dirs.append(dir_config)
                changed_files[local_path] = changes[local_path]['files']

        if changed_dirs:
            success = self.sync_now(action='auto', watch_dirs=changed_dirs,
                                    changed_files=changed_files)
            if success:
                # 仅在同步成功启动后清除变更记录
                self.monitor.tracker.clear()
                self.config.clear_pending_changes()
            else:
                # 同步未启动（例如正在同步中），保留变更记录等待下次触发
                logger.info("同步未启动（可能正在进行中），变更记录已保留")

    def _on_sync_finished(self, record: SyncRecord):
        """同步完成回调"""
        self._sync_history.append(record.to_dict())
        if len(self._sync_history) > 100:
            self._sync_history = self._sync_history[-100:]

        # 持久化同步历史记录（所有类型）
        self.config.add_sync_history_record(record.to_dict())

        # 持久化最后同步时间（直接设置 _config，避免额外触发 _save / 云端同步）
        if record.end_time:
            self.config._config['last_sync_time'] = \
                record.end_time.strftime('%Y-%m-%d %H:%M:%S')
            self.config._config['last_sync_action'] = record.action
            # 累加到会话计数器，只有 >0 时才更新持久化值（避免无变更时覆盖上次有效计数）
            self._session_file_count += record.file_count
            if self._session_file_count > 0:
                self.config._config['last_sync_file_count'] = self._session_file_count

        # 持久化热力图记录（手动 + 定时同步）
        # 每次同步创建一条汇总记录，而非每个文件一条
        if record.action in ('manual', 'scheduled'):
            self.config.add_heatmap_record(
                record.dir_name or os.path.basename(record.local_path),
                record.start_time.strftime('%Y-%m-%d %H:%M:%S'),
                record.file_count,
                record.action
            )

        # 持久化 mtime 快照（手动/定时同步后更新，供下次变更检测使用）
        if record.updated_sync_state:
            for dir_path, file_states in record.updated_sync_state.items():
                self.config.update_sync_state_batch(dir_path, file_states)

        # 一次性保存所有变更（last_sync_time + heatmap + sync_state + sync_history）
        # flush_heatmap 触发 _save() → 写 config.json + 触发云端同步
        self.config.flush_heatmap()
        self.sync_completed.emit(record)

    def test_connection(self) -> tuple:
        """测试WebDAV连接"""
        self._load_webdav_config()
        return self.webdav_client.test_connection()

    def get_sync_history(self) -> List[dict]:
        """获取同步历史"""
        return self._sync_history.copy()

    def get_last_sync_time(self) -> Optional[datetime]:
        """获取最后同步时间"""
        return self._last_sync_time

    def is_syncing(self) -> bool:
        """是否正在同步"""
        return self._current_worker is not None and self._current_worker.isRunning()

    # ============================================================
    # 配置云端同步
    # ============================================================

    def _schedule_cloud_sync(self):
        """防抖延迟云端同步 — 每次 _save() 触发此方法，3秒无新保存后真正上传"""
        if not self._syncing_config:
            self._cloud_sync_timer.start()

    def _sync_config_to_cloud(self, force: bool = False) -> bool:
        """备份配置到云端。force=True 跳过门控（手动/退出时使用）"""
        if self._syncing_config:
            return False
        webdav_cfg = self.config.get_webdav_config()
        if not webdav_cfg.get('url'):
            return False

        if not force and not self.config.has_significant_data():
            return False

        try:
            self._syncing_config = True
            self.config.ensure_device_synced()
            json_str = self.config.export_json()
            ok = self.webdav_client.upload_config_json(json_str)
            if not ok:
                logger.warning("配置云端备份失败（upload_config_json 返回 False）")
            return ok
        except Exception as e:
            logger.warning(f"配置云端备份异常: {e}")
            return False
        finally:
            self._syncing_config = False

    def sync_config_to_cloud(self) -> bool:
        """公开接口：手动上传配置到云端（退出/手动备份时调用，跳过门控）"""
        return self._sync_config_to_cloud(force=True)

    def pull_config_from_cloud(self) -> bool:
        """启动时从云端静默拉取配置（不弹 InfoBar，静默失败）"""
        webdav_cfg = self.config.get_webdav_config()
        if not webdav_cfg.get('url'):
            return False

        self._load_webdav_config()
        json_str = self.webdav_client.download_config_json()
        if json_str is None:
            logger.debug("启动拉取：云端无配置备份，跳过")
            return False

        self._syncing_config = True
        try:
            ok = self.config.import_json(json_str)
            if ok:
                self._load_webdav_config()
                logger.info("启动拉取：已从云端同步配置")
            return ok
        finally:
            self._syncing_config = False

    def import_config_from_cloud(self):
        """从云端下载并导入配置"""
        webdav_cfg = self.config.get_webdav_config()
        if not webdav_cfg.get('url'):
            self.config_imported.emit(False, "WebDAV 未配置，请先设置连接信息")
            return False

        self._load_webdav_config()  # 确保客户端配置最新
        json_str = self.webdav_client.download_config_json()
        if json_str is None:
            self.config_imported.emit(False, "云端没有找到备份的配置文件")
            return False

        self._syncing_config = True  # 禁止导入过程中的云同步
        try:
            if self.config.import_json(json_str):
                self._load_webdav_config()  # 重新加载 WebDAV 配置
                self.config_imported.emit(True, "配置已从云端导入")
                return True
            else:
                self.config_imported.emit(False, "配置格式错误，导入失败")
                return False
        finally:
            self._syncing_config = False
