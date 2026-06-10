"""
文件系统监控模块 - 使用watchdog监控目录变更
"""
import os
import time
import logging
from typing import Callable, Optional, Set
from watchdog.observers import Observer
from watchdog.events import (
    FileSystemEventHandler, FileSystemEvent,
    FileCreatedEvent, FileModifiedEvent, FileDeletedEvent,
    DirCreatedEvent, DirDeletedEvent, DirModifiedEvent
)

logger = logging.getLogger('WebDAVSync')


class ChangeTracker:
    """变更追踪器 - 记录文件变更"""

    def __init__(self):
        self._changes: dict = {}  # {local_path: {'action': 'upload'|'delete', 'files': set()}}
        self._debounce_time = 2.0  # 防抖时间（秒）
        self._last_event_time: dict = {}

    def record_change(self, watch_dir: str, filepath: str, action: str):
        """记录变更"""
        now = time.time()
        # 防抖：同一文件短时间内多次变更只记录一次
        if filepath in self._last_event_time:
            if now - self._last_event_time[filepath] < self._debounce_time:
                return
        self._last_event_time[filepath] = now

        if watch_dir not in self._changes:
            self._changes[watch_dir] = {'action': action, 'files': set()}

        self._changes[watch_dir]['files'].add(filepath)
        # 如果有删除操作，更新action
        if action == 'delete':
            self._changes[watch_dir]['action'] = action

    def get_changes(self, watch_dir: str) -> Set[str]:
        """获取某个监控目录的变更文件列表"""
        if watch_dir in self._changes:
            return self._changes[watch_dir]['files'].copy()
        return set()

    def get_all_changes(self) -> dict:
        """获取所有变更"""
        return {k: {'action': v['action'], 'files': v['files'].copy()} for k, v in self._changes.items()}

    def clear(self, watch_dir: Optional[str] = None):
        """清除变更记录"""
        if watch_dir:
            self._changes.pop(watch_dir, None)
        else:
            self._changes.clear()
        self._last_event_time.clear()


class SyncEventHandler(FileSystemEventHandler):
    """文件系统事件处理器"""

    def __init__(self, watch_dir: str, tracker: ChangeTracker,
                 on_change_callback: Optional[Callable] = None):
        super().__init__()
        self.watch_dir = os.path.normpath(watch_dir)
        self.tracker = tracker
        self.on_change_callback = on_change_callback
        self._ignore_patterns = [
            '.git', '.svn', '__pycache__', '.DS_Store',
            'Thumbs.db', 'desktop.ini', '.tmp', '.temp'
        ]

    def _should_ignore(self, path: str) -> bool:
        """检查是否应忽略该路径"""
        basename = os.path.basename(path)
        for pattern in self._ignore_patterns:
            if pattern in basename:
                return True
        return False

    def _get_relative_path(self, path: str) -> str:
        """获取相对路径"""
        return os.path.relpath(path, self.watch_dir)

    def on_created(self, event: FileSystemEvent):
        if event.is_directory:
            return
        if self._should_ignore(event.src_path):
            return
        rel_path = self._get_relative_path(event.src_path)
        logger.debug(f"文件创建: {rel_path}")
        self.tracker.record_change(self.watch_dir, rel_path, 'upload')
        if self.on_change_callback:
            self.on_change_callback(self.watch_dir, rel_path, 'created')

    def on_modified(self, event: FileSystemEvent):
        if event.is_directory:
            return
        if self._should_ignore(event.src_path):
            return
        rel_path = self._get_relative_path(event.src_path)
        logger.debug(f"文件修改: {rel_path}")
        self.tracker.record_change(self.watch_dir, rel_path, 'upload')
        if self.on_change_callback:
            self.on_change_callback(self.watch_dir, rel_path, 'modified')

    def on_deleted(self, event: FileSystemEvent):
        if event.is_directory:
            return
        if self._should_ignore(event.src_path):
            return
        rel_path = self._get_relative_path(event.src_path)
        logger.debug(f"文件删除: {rel_path}")
        self.tracker.record_change(self.watch_dir, rel_path, 'delete')
        if self.on_change_callback:
            self.on_change_callback(self.watch_dir, rel_path, 'deleted')


class DirectoryMonitor:
    """目录监控管理器"""

    def __init__(self):
        self._observer: Optional[Observer] = None
        self._tracker = ChangeTracker()
        self._watched_dirs: dict = {}  # {local_path: handler}
        self._on_change_callback: Optional[Callable] = None
        self._running = False

    @property
    def tracker(self) -> ChangeTracker:
        return self._tracker

    @property
    def is_running(self) -> bool:
        return self._running

    def set_change_callback(self, callback: Callable):
        """设置变更回调函数 callback(watch_dir, rel_path, action)"""
        self._on_change_callback = callback

    def start(self):
        """启动监控"""
        if self._running:
            return
        self._observer = Observer()
        self._observer.start()
        self._running = True
        logger.info("文件监控已启动")

    def stop(self):
        """停止监控"""
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None
        self._running = False
        self._watched_dirs.clear()
        logger.info("文件监控已停止")

    def add_watch(self, local_path: str) -> bool:
        """添加监控目录"""
        if not os.path.isdir(local_path):
            logger.error(f"监控目录不存在: {local_path}")
            return False

        if local_path in self._watched_dirs:
            logger.warning(f"目录已在监控中: {local_path}")
            return True

        if not self._running:
            self.start()

        handler = SyncEventHandler(
            watch_dir=local_path,
            tracker=self._tracker,
            on_change_callback=self._on_change_callback
        )
        self._observer.schedule(handler, local_path, recursive=True)
        self._watched_dirs[local_path] = handler
        logger.info(f"添加监控目录: {local_path}")
        return True

    def remove_watch(self, local_path: str):
        """移除监控目录"""
        if local_path in self._watched_dirs:
            del self._watched_dirs[local_path]
            # 注意：watchdog的Observer不支持动态unschedule，需要重启
            if self._observer:
                self._observer.stop()
                self._observer.join(timeout=5)
                # 重新创建observer并添加剩余目录
                self._observer = Observer()
                self._observer.start()
                for path, handler in self._watched_dirs.items():
                    self._observer.schedule(handler, path, recursive=True)
            logger.info(f"移除监控目录: {local_path}")

    def get_watched_dirs(self) -> list:
        """获取当前监控的目录列表"""
        return list(self._watched_dirs.keys())
