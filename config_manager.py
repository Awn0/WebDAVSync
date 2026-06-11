"""
配置管理模块 - 负责WebDAV连接配置和监控目录配置的持久化存储
支持多设备配置隔离：每台机器的监控目录独立存放
"""
import json
import os
import sys
import platform
from typing import Optional


def get_app_dir() -> str:
    """获取应用程序数据目录"""
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return base


def get_config_path() -> str:
    """获取配置文件路径"""
    return os.path.join(get_app_dir(), 'config.json')


def get_log_dir() -> str:
    """获取日志目录"""
    log_dir = os.path.join(get_app_dir(), 'logs')
    os.makedirs(log_dir, exist_ok=True)
    return log_dir


def get_device_id() -> str:
    """获取当前设备唯一标识（主机名）"""
    return platform.node() or f"device_{os.getpid()}"


DEFAULT_CONFIG = {
    "webdav": {
        "url": "",
        "username": "",
        "password": "",
        "remote_base_path": "/"
    },
    "watch_dirs": [],
    "devices": {},  # { device_id: { watch_dirs: [...] } }
    "schedule": {
        "enabled": True,
        "times": ["13:00", "19:00"]
    },
    "sync_on_change": True,
    "change_debounce_seconds": 300,  # 变更防抖周期（秒），默认5分钟
    "start_minimized": False,
    "auto_start": False,
    "last_download_dir": ""  # 云端浏览上次选择的下载路径
}


class ConfigManager:
    """配置管理器 - 单例模式，支持设备感知"""

    _instance: Optional['ConfigManager'] = None
    _config: dict = {}
    _save_callbacks: list = []
    _device_id: str = ""

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._device_id = get_device_id()
            cls._instance._load()
        return cls._instance

    # ============================================================
    # 加载 / 保存
    # ============================================================

    def _load(self):
        """从文件加载配置"""
        config_path = get_config_path()
        if os.path.exists(config_path):
            try:
                with open(config_path, 'r', encoding='utf-8') as f:
                    self._config = json.load(f)
                self._merge_defaults()
                # 从设备配置加载本机监控目录
                self._load_device_dirs()
                # 清理超过 3 年的热力图记录
                self._trim_old_heatmap_records()
            except (json.JSONDecodeError, IOError):
                self._config = DEFAULT_CONFIG.copy()
                self._save()
        else:
            self._config = DEFAULT_CONFIG.copy()
            self._save()

    def _merge_defaults(self):
        """合并默认配置中缺失的键"""
        for key, value in DEFAULT_CONFIG.items():
            if key not in self._config:
                self._config[key] = value
            elif isinstance(value, dict) and isinstance(self._config.get(key), dict):
                for sub_key, sub_value in value.items():
                    if sub_key not in self._config[key]:
                        self._config[key][sub_key] = sub_value

    def _save(self):
        """保存配置到文件（自动同步设备数据）"""
        self._sync_device_dirs()  # 先确保设备数据和活跃列表一致
        config_path = get_config_path()
        try:
            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(self._config, f, ensure_ascii=False, indent=2)
            self._notify_save()
        except IOError as e:
            print(f"保存配置失败: {e}")

    # ============================================================
    # 设备感知逻辑
    # ============================================================

    def _load_device_dirs(self):
        """从 devies[本机] 加载监控目录到活跃列表"""
        devices = self._config.get('devices', {})
        device_data = devices.get(self._device_id, {})
        if 'watch_dirs' in device_data:
            self._config['watch_dirs'] = device_data['watch_dirs']

    def _sync_device_dirs(self):
        """双向同步：活跃列表 ↔ devices[本机]，确保数据一致"""
        if 'devices' not in self._config:
            self._config['devices'] = {}
        # 写回：将活跃列表写入本机设备配置
        self._config['devices'][self._device_id] = {
            'watch_dirs': list(self._config.get('watch_dirs', [])),
        }

    def ensure_device_synced(self):
        """外部调用：确保本机配置已写入总配置"""
        self._sync_device_dirs()
        self._save()

    def has_significant_data(self) -> bool:
        """当前配置是否有实质数据需要备份（监控目录 / 其他设备数据 / 热力图记录 / 同步记录）"""
        if self._config.get('watch_dirs'):
            return True
        devices = self._config.get('devices', {})
        for dev_id, dev_data in devices.items():
            if dev_id != self._device_id and dev_data.get('watch_dirs'):
                return True
        if self._config.get('heatmap_records'):
            return True
        if self._config.get('last_sync_time'):
            return True
        if self._config.get('last_sync_file_count', 0) > 0:
            return True
        return False

    # ============================================================
    # 回调机制
    # ============================================================

    def _notify_save(self):
        for cb in self._save_callbacks:
            try:
                cb()
            except Exception:
                pass

    @classmethod
    def on_save(cls, callback):
        if callback not in cls._save_callbacks:
            cls._save_callbacks.append(callback)

    @classmethod
    def remove_on_save(cls, callback):
        if callback in cls._save_callbacks:
            cls._save_callbacks.remove(callback)

    def reload(self):
        self._load()

    # ============================================================
    # 导入 / 导出
    # ============================================================

    def export_json(self) -> str:
        """导出完整配置为 JSON（含所有设备数据）"""
        self._sync_device_dirs()
        return json.dumps(self._config, ensure_ascii=False, indent=2)

    def import_json(self, json_str: str) -> bool:
        """
        从 JSON 字符串导入配置
        保留密码，只从本机设备提取监控目录
        """
        try:
            imported = json.loads(json_str)
            current_pwd = self._config.get('webdav', {}).get('password', '')
            self._config = DEFAULT_CONFIG.copy()
            self._merge_imported(imported)
            if current_pwd:
                self._config.setdefault('webdav', {})['password'] = current_pwd
            # 加载本机设备监控目录
            self._load_device_dirs()
            self._save()
            return True
        except (json.JSONDecodeError, Exception):
            return False

    # 云端导入时排除的 key（这些由本地管理，不从云端覆盖）
    _IMPORT_EXCLUDED_KEYS = {'watch_dirs'}  # 监控目录按设备隔离，由 _load_device_dirs 处理

    def _merge_imported(self, imported: dict):
        # 合并所有顶层 key（排除本地管理的 key 和密码）
        for key, value in imported.items():
            if key in self._IMPORT_EXCLUDED_KEYS:
                continue
            if key == 'webdav':
                # webdav 特殊处理：不导入密码（保留本地密码）
                wd = imported['webdav']
                self._config['webdav']['url'] = wd.get('url', '')
                self._config['webdav']['username'] = wd.get('username', '')
                self._config['webdav']['remote_base_path'] = wd.get('remote_base_path', '/')
            elif key == 'devices':
                # devices 深拷贝（保留完整结构，后续 _load_device_dirs 提取本机数据）
                self._config['devices'] = json.loads(json.dumps(value))
            else:
                # 直接合并其余所有 key（包括 heatmap_records、schedule 等）
                self._config[key] = json.loads(json.dumps(value))

    # ============================================================
    # 通用 get/set
    # ============================================================

    def get(self, key: str, default=None):
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
                if value is None:
                    return default
            else:
                return default
        return value

    def set(self, key: str, value):
        keys = key.split('.')
        config = self._config
        for k in keys[:-1]:
            if k not in config:
                config[k] = {}
            config = config[k]
        config[keys[-1]] = value
        self._save()

    # ============================================================
    # WebDAV 配置
    # ============================================================

    def get_webdav_config(self) -> dict:
        return self._config.get('webdav', DEFAULT_CONFIG['webdav']).copy()

    def set_webdav_config(self, url: str, username: str, password: str, remote_base_path: str = '/'):
        self._config['webdav'] = {
            'url': url, 'username': username,
            'password': password, 'remote_base_path': remote_base_path
        }
        self._save()

    # ============================================================
    # 监控目录（读写活跃列表，save 时自动同步到 devices）
    # ============================================================

    def get_watch_dirs(self) -> list:
        return self._config.get('watch_dirs', [])

    def add_watch_dir(self, local_path: str, remote_path: str, name: str = "",
                       compress: bool = False, remark: str = ""):
        watch_dirs = self._config.get('watch_dirs', [])
        for d in watch_dirs:
            if d['local_path'] == local_path:
                d.update({'remote_path': remote_path, 'compress': compress, 'remark': remark})
                if name:
                    d['name'] = name
                self._save()
                return
        watch_dirs.append({
            'local_path': local_path, 'remote_path': remote_path,
            'name': name or os.path.basename(local_path),
            'enabled': True, 'compress': compress, 'remark': remark
        })
        self._config['watch_dirs'] = watch_dirs
        self._save()

    def remove_watch_dir(self, local_path: str):
        self._config['watch_dirs'] = [
            d for d in self._config.get('watch_dirs', [])
            if d['local_path'] != local_path
        ]
        self._save()

    def toggle_watch_dir(self, local_path: str, enabled: bool):
        for d in self._config.get('watch_dirs', []):
            if d['local_path'] == local_path:
                d['enabled'] = enabled
                break
        self._save()

    # ============================================================
    # 定时计划
    # ============================================================

    def get_schedule_times(self) -> list:
        return self._config.get('schedule', {}).get('times', ['13:00', '19:00'])

    def set_schedule_times(self, times: list):
        self._config.setdefault('schedule', {})['times'] = times
        self._save()

    def is_schedule_enabled(self) -> bool:
        return self._config.get('schedule', {}).get('enabled', False)

    def set_schedule_enabled(self, enabled: bool):
        self._config.setdefault('schedule', {})['enabled'] = enabled
        self._save()

    def get_change_debounce_seconds(self) -> int:
        """获取变更防抖周期（秒）"""
        return self._config.get('change_debounce_seconds', 300)

    def set_change_debounce_seconds(self, seconds: int):
        """设置变更防抖周期（秒）"""
        self._config['change_debounce_seconds'] = max(10, min(seconds, 3600))  # 10s ~ 1h
        self._save()

    def is_monitoring_enabled(self) -> bool:
        """是否启用文件监控（持久化开关状态）"""
        return self._config.get('monitoring_enabled', False)

    def set_monitoring_enabled(self, enabled: bool):
        """设置文件监控开关状态"""
        self._config['monitoring_enabled'] = enabled
        self._save()

    def add_heatmap_record(self, directory: str, time_str: str, count: int = 1, action: str = 'manual'):
        """添加热力图变更记录（保留3年）
        action: 'manual' | 'scheduled' | 'auto'"""
        records = self._config.setdefault('heatmap_records', [])
        records.append({'time': time_str, 'directory': directory, 'count': count, 'action': action})
        if len(records) % 10 == 0:
            self._save()
        # 裁剪超过3年的旧数据（>1000条时触发）
        if len(records) > 1000:
            self._trim_old_heatmap_records()

    def _trim_old_heatmap_records(self):
        """清理超过 3 年的热力图记录"""
        records = self._config.get('heatmap_records', [])
        if not records:
            return
        from datetime import datetime, timedelta
        cutoff = (datetime.now() - timedelta(days=1095)).strftime('%Y-%m-%d %H:%M:%S')
        filtered = [r for r in records if r.get('time', '') >= cutoff]
        if len(filtered) != len(records):
            self._config['heatmap_records'] = filtered

    def get_heatmap_records(self) -> list:
        return list(self._config.get('heatmap_records', []))

    def flush_heatmap(self):
        self._save()

    def set_last_sync_time(self, time_str: str):
        self._config['last_sync_time'] = time_str
        self._save()

    def get_last_sync_time(self) -> str:
        return self._config.get('last_sync_time', '')

    def get_last_sync_action(self) -> str:
        """获取上次同步类型 'manual'|'scheduled'|'auto'，无记录返回 ''"""
        return self._config.get('last_sync_action', '')

    def get_last_sync_file_count(self) -> int:
        """获取上次同步的文件数量，无记录返回 0"""
        return self._config.get('last_sync_file_count', 0)

    # ============================================================
    # 同步历史记录（持久化到 config.json）
    # ============================================================

    def add_sync_history_record(self, record_dict: dict):
        """添加一条同步历史记录（最多保留 100 条）"""
        history = self._config.setdefault('sync_history', [])
        history.insert(0, record_dict)
        if len(history) > 100:
            self._config['sync_history'] = history[:100]

    def get_sync_history(self) -> list:
        """获取同步历史记录列表"""
        return list(self._config.get('sync_history', []))

    # ============================================================
    # 待处理变更记录（文件监控防抖窗口内的变更，防止重启丢失）
    # ============================================================

    def save_pending_changes(self, changes: dict):
        """
        持久化文件变更追踪器的待处理记录
        changes: {normpath(watch_dir): {'action': str, 'files': [str]}}
        """
        self._config['pending_changes'] = {
            d: {'action': v['action'], 'files': sorted(v['files'])}
            for d, v in changes.items() if v.get('files')
        }
        # 不单独 _save()，由调用方负责

    def get_pending_changes(self) -> dict:
        """
        获取持久化的待处理变更记录
        返回: {normpath(watch_dir): {'action': str, 'files': set(str)}}
        """
        raw = self._config.get('pending_changes', {})
        result = {}
        for d, v in raw.items():
            result[d] = {
                'action': v.get('action', 'upload'),
                'files': set(v.get('files', []))
            }
        return result

    def clear_pending_changes(self):
        """清除待处理变更记录"""
        if 'pending_changes' in self._config:
            del self._config['pending_changes']

    # ============================================================
    # 同步状态（mtime 快照，用于判断文件是否变更）
    # ============================================================

    def get_sync_state(self) -> dict:
        """获取同步状态快照 {dir_path: {rel_path: mtime}}"""
        return self._config.setdefault('sync_state', {})

    def update_sync_state_batch(self, directory: str, file_states: dict):
        """批量更新目录的文件同步状态 {rel_path: mtime}（调用后需主动 _save()）"""
        state = self._config.setdefault('sync_state', {})
        dir_state = state.setdefault(os.path.normpath(directory), {})
        dir_state.update(file_states)

    def clear_sync_state(self, directory: str = None):
        """清除同步状态"""
        if directory:
            self._config.setdefault('sync_state', {}).pop(os.path.normpath(directory), None)
        else:
            self._config['sync_state'] = {}
        self._save()

    def get_last_download_dir(self) -> str:
        """获取云端浏览上次选择的下载路径"""
        return self._config.get('last_download_dir', '')

    def set_last_download_dir(self, path: str):
        """持久化云端浏览选择的下载路径"""
        self._config['last_download_dir'] = path
        self._save()

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def config(self) -> dict:
        return self._config.copy()
