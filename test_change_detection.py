"""
变更检测功能测试 — 验证手动同步时 mtime 比对跳过未变更文件

不依赖真实 WebDAV 连接，使用 mock 客户端。
"""
import os
import sys
import json
import time
import shutil
import tempfile
from unittest.mock import MagicMock, patch
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer, QEventLoop

# 确保项目根目录在 sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sync_engine import SyncWorker, SyncRecord
from config_manager import ConfigManager, get_config_path


# ---- Fixtures ----

@pytest.fixture(scope="module")
def qapp():
    """整个模块共用一个 QApplication"""
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    yield app


@pytest.fixture
def temp_dir():
    """创建临时目录，测试结束后清理"""
    d = tempfile.mkdtemp(prefix="test_sync_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def config_backup():
    """备份并恢复 config.json"""
    cfg_path = get_config_path()
    backup = None
    if os.path.exists(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            backup = f.read()
    yield
    if backup is not None:
        with open(cfg_path, 'w', encoding='utf-8') as f:
            f.write(backup)
    else:
        ConfigManager()._config.clear()
        ConfigManager()._save()


def create_mock_webdav():
    """创建一个 mock WebDAV 客户端，upload_file 总是成功"""
    client = MagicMock()
    client.upload_file.return_value = True
    return client


def make_files(directory: str, files: dict):
    """在目录中创建文件 {relative_path: content}"""
    for rel_path, content in files.items():
        full = os.path.join(directory, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8') as f:
            f.write(content)


def get_mtime_map(directory: str, files: dict) -> dict:
    """获取文件的 mtime 快照 {rel_path: mtime}（路径已 normpath 统一格式）"""
    result = {}
    for rel_path in files:
        full = os.path.join(directory, rel_path)
        if os.path.exists(full):
            normalized = os.path.normpath(rel_path)
            result[normalized] = os.path.getmtime(full)
    return result


def wait_for_worker(worker: SyncWorker, timeout: int = 30):
    """等待 SyncWorker 完成并收集 record（在事件循环中运行）"""
    record = None
    loop = QEventLoop()

    def on_finished(result):
        nonlocal record
        record = result
        loop.quit()

    worker.finished_with_result.connect(on_finished)
    worker.start()
    loop.exec()  # 阻塞直到 worker 完成
    return record


# ---- Tests ----

class TestSyncWorkerChangeDetection:
    """测试 SyncWorker 的变更检测逻辑"""

    def test_all_unchanged_skipped(self, qapp, temp_dir, config_backup):
        """场景：所有文件 mtime 未变 → 全部跳过，file_count=0"""
        config = ConfigManager()
        config._config['sync_state'] = {}

        # 准备文件
        files = {
            'a.txt': 'hello',
            'b.txt': 'world',
            'sub/c.txt': 'nested',
        }
        make_files(temp_dir, files)

        # 记录初始 mtime（模拟上次同步后的状态）
        state = get_mtime_map(temp_dir, files)
        config._config['sync_state'][os.path.normpath(temp_dir)] = state
        config._save()

        # 创建 worker（手动同步，带 sync_state）
        worker = SyncWorker(
            webdav_client=create_mock_webdav(),
            watch_dirs=[{
                'local_path': temp_dir,
                'remote_path': '/test',
                'name': 'test',
                'enabled': True,
            }],
            action='manual',
            sync_state=config.get_sync_state(),
        )

        record = wait_for_worker(worker)

        assert record is not None, "worker 应返回 record"
        assert record.file_count == 0, f"未变更文件应跳过，实际上传了 {record.file_count} 个"
        assert record.unchanged_count == 3, f"应有3个跳过，实际 {record.unchanged_count}"
        assert record.status == 'success', "全部跳过应仍为 success"
        assert len(record.files_synced) == 0
        assert len(record.errors) == 0

    def test_partial_changed_uploaded(self, qapp, temp_dir, config_backup):
        """场景：部分文件变更 → 只上传变更的部分"""
        config = ConfigManager()
        config._config['sync_state'] = {}

        files = {
            'a.txt': 'hello',
            'b.txt': 'world',
            'c.txt': 'old',
        }
        make_files(temp_dir, files)

        # 记录初始 mtime
        state = get_mtime_map(temp_dir, files)
        config._config['sync_state'][os.path.normpath(temp_dir)] = state
        config._save()

        # 等一下确保 mtime 不同（文件系统精度通常 1s 足够，这里用 sleep 或 touch）
        time.sleep(0.1)
        # 修改 c.txt
        with open(os.path.join(temp_dir, 'c.txt'), 'w') as f:
            f.write('modified content')

        worker = SyncWorker(
            webdav_client=create_mock_webdav(),
            watch_dirs=[{
                'local_path': temp_dir,
                'remote_path': '/test',
                'name': 'test',
                'enabled': True,
            }],
            action='manual',
            sync_state=config.get_sync_state(),
        )

        record = wait_for_worker(worker)

        assert record is not None
        assert record.file_count == 1, f"只有1个文件变更，实际 {record.file_count}"
        assert record.unchanged_count == 2, f"应有2个跳过，实际 {record.unchanged_count}"
        assert 'c.txt' in record.files_synced

    def test_new_file_detected(self, qapp, temp_dir, config_backup):
        """场景：新增文件（不在快照中）→ 应被识别为变更并上传"""
        config = ConfigManager()
        config._config['sync_state'] = {}

        files = {'a.txt': 'hello'}
        make_files(temp_dir, files)

        state = get_mtime_map(temp_dir, files)
        config._config['sync_state'][os.path.normpath(temp_dir)] = state
        config._save()

        time.sleep(0.1)
        # 新建文件
        with open(os.path.join(temp_dir, 'new_file.txt'), 'w') as f:
            f.write('new content')

        worker = SyncWorker(
            webdav_client=create_mock_webdav(),
            watch_dirs=[{
                'local_path': temp_dir,
                'remote_path': '/test',
                'name': 'test',
                'enabled': True,
            }],
            action='manual',
            sync_state=config.get_sync_state(),
        )

        record = wait_for_worker(worker)

        assert record is not None
        assert record.file_count >= 1, f"新文件应被上传，实际 {record.file_count}"
        assert 'new_file.txt' in record.files_synced

    def test_updated_sync_state_persisted(self, qapp, temp_dir, config_backup):
        """场景：上传后 updated_sync_state 包含新 mtime"""
        config = ConfigManager()
        config._config['sync_state'] = {}

        files = {'a.txt': 'hello'}
        make_files(temp_dir, files)
        time.sleep(0.1)

        worker = SyncWorker(
            webdav_client=create_mock_webdav(),
            watch_dirs=[{
                'local_path': temp_dir,
                'remote_path': '/test',
                'name': 'test',
                'enabled': True,
            }],
            action='manual',
            sync_state={},  # 空快照 → 所有文件都是"新"的
        )

        record = wait_for_worker(worker)

        assert record is not None
        assert record.file_count == 1  # a.txt 被上传
        # updated_sync_state 应该包含 a.txt 的 mtime
        norm = os.path.normpath(temp_dir)
        assert norm in record.updated_sync_state, f"应包含目录 {norm}"
        assert 'a.txt' in record.updated_sync_state[norm], "应包含 a.txt 的 mtime"

    def test_no_sync_state_no_filter(self, qapp, temp_dir, config_backup):
        """场景：不传 sync_state（auto 同步）→ 不过滤，全部上传"""
        files = {'a.txt': 'hello', 'b.txt': 'world'}
        make_files(temp_dir, files)

        worker = SyncWorker(
            webdav_client=create_mock_webdav(),
            watch_dirs=[{
                'local_path': temp_dir,
                'remote_path': '/test',
                'name': 'test',
                'enabled': True,
            }],
            action='auto',  # auto 不传 sync_state
            sync_state=None,
        )

        record = wait_for_worker(worker)

        assert record is not None
        assert record.file_count == 2, f"auto 同步应全部上传，实际 {record.file_count}"
        assert record.unchanged_count == 0

    def test_sync_record_to_dict_has_unchanged(self, qapp, temp_dir, config_backup):
        """验证 to_dict() 包含 unchanged_count"""
        files = {'a.txt': 'hello'}
        make_files(temp_dir, files)

        worker = SyncWorker(
            webdav_client=create_mock_webdav(),
            watch_dirs=[{
                'local_path': temp_dir,
                'remote_path': '/test',
                'name': 'test',
                'enabled': True,
            }],
            action='manual',
            sync_state={},
        )

        record = wait_for_worker(worker)
        d = record.to_dict()

        assert 'unchanged_count' in d, "to_dict 应包含 unchanged_count"
        assert isinstance(d['unchanged_count'], int)


class TestConfigManagerSyncState:
    """测试 ConfigManager 的 sync_state 方法"""

    def test_get_sync_state_default(self, config_backup):
        config = ConfigManager()
        config._config.pop('sync_state', None)
        state = config.get_sync_state()
        assert isinstance(state, dict)
        assert state == {}

    def test_update_sync_state_batch(self, config_backup):
        config = ConfigManager()
        config._config['sync_state'] = {}
        config.update_sync_state_batch('/test/dir', {'a.txt': 123.456})
        config._save()

        state = config.get_sync_state()
        assert os.path.normpath('/test/dir') in state
        assert state[os.path.normpath('/test/dir')]['a.txt'] == 123.456

    def test_clear_sync_state(self, config_backup):
        config = ConfigManager()
        config._config['sync_state'] = {
            os.path.normpath('/d1'): {'f1.txt': 1.0},
            os.path.normpath('/d2'): {'f2.txt': 2.0},
        }
        config.clear_sync_state('/d1')
        state = config.get_sync_state()
        assert os.path.normpath('/d1') not in state
        assert os.path.normpath('/d2') in state

        config.clear_sync_state()
        assert config.get_sync_state() == {}


if __name__ == '__main__':
    pytest.main([__file__, '-v', '-s'])
