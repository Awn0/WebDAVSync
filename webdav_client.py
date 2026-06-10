"""
WebDAV客户端封装模块 - 提供WebDAV连接、上传、下载、目录列表等功能
"""
import os
import time
import hashlib
import logging
import re
from typing import Optional, List, Dict
from webdav3.client import Client
from webdav3.exceptions import (
    WebDavException, RemoteResourceNotFound,
    ConnectionException as WebDavConnectionError
)

logger = logging.getLogger('WebDAVSync')


# ============================================================
# 错误码映射表 - 集中管理所有错误提示
# ============================================================
ERROR_HINTS = {
    # ---- 连接类错误 ----
    'connection_refused': {
        'keywords': ['Connection refused', 'ConnectionRefusedError', 'ECONNREFUSED'],
        'title': '连接被拒绝',
        'message': '服务器拒绝了连接请求',
        'hint': '请检查：\n1. 服务器地址是否正确\n2. 服务器是否正在运行\n3. 防火墙是否阻止了连接'
    },
    'connection_timeout': {
        'keywords': ['timed out', 'TimeoutError', 'timeout', 'Connection timed out'],
        'title': '连接超时',
        'message': '连接服务器超时',
        'hint': '请检查：\n1. 网络连接是否正常\n2. 服务器地址是否可达\n3. 是否需要代理/VPN'
    },
    'dns_error': {
        'keywords': ['Name or service not known', 'getaddrinfo failed', 'nodename nor servname'],
        'title': '域名解析失败',
        'message': '无法解析服务器域名',
        'hint': '请检查：\n1. 服务器地址拼写是否正确\n2. DNS是否正常\n3. 网络连接是否正常'
    },
    'ssl_error': {
        'keywords': ['SSL', 'CERTIFICATE', 'ssl', 'certificate'],
        'title': 'SSL证书错误',
        'message': 'SSL/TLS证书验证失败',
        'hint': '请检查：\n1. 服务器地址是否使用 https://\n2. 系统时间是否正确\n3. 证书是否过期'
    },
    'no_internet': {
        'keywords': ['Network is unreachable', 'ENETUNREACH', 'No route to host'],
        'title': '无网络连接',
        'message': '无法访问网络',
        'hint': '请检查：\n1. 网络连接是否正常\n2. WiFi/网线是否连接\n3. 是否需要代理'
    },

    # ---- 认证类错误 ----
    'auth_failed': {
        'keywords': ['401', 'Unauthorized', 'Authentication failed'],
        'title': '认证失败',
        'message': '用户名或密码错误',
        'hint': '请检查：\n1. 用户名是否正确（通常是邮箱）\n2. 密码是否正确\n3. 坚果云请使用「安全设置」中的「应用密码」'
    },
    'auth_expired': {
        'keywords': ['token expired', 'TokenExpired', 'access denied'],
        'title': '认证已过期',
        'message': '登录凭证已过期',
        'hint': '请检查：\n1. 密码是否已更改\n2. 应用密码是否已失效\n3. 重新输入密码试试'
    },

    # ---- 路径类错误 ----
    'not_found': {
        'keywords': ['404', 'Not Found', 'not found'],
        'title': '路径不存在',
        'message': '远程路径不存在',
        'hint': '请检查：\n1. 远程路径拼写是否正确\n2. 路径是否以 / 开头\n3. 坚果云用户路径通常在 /dav/ 下'
    },
    'path_invalid': {
        'keywords': ['400', 'Bad Request', 'Invalid path'],
        'title': '路径格式错误',
        'message': '远程路径格式不正确',
        'hint': '请检查：\n1. 路径中是否包含非法字符\n2. 路径是否过长\n3. 路径格式是否符合WebDAV规范'
    },

    # ---- 服务器限流类错误 ----
    'rate_limited': {
        'keywords': ['429', 'Too Many Requests', 'Rate limit'],
        'title': '请求过于频繁',
        'message': '服务器限流',
        'hint': '请求次数超过了服务器限制\n建议：\n1. 等待几分钟后重试\n2. 减少同步频率\n3. 减少同步文件数量'
    },
    'blocked_temporarily': {
        'keywords': ['BlockedTemporarily', 'blocked temporarily'],
        'title': '账号被临时封禁',
        'message': '因请求过于频繁，账号被临时封禁',
        'hint': '坚果云安全保护机制触发\n建议：\n1. 等待 5-30 分钟后重试\n2. 避免同步超大目录（如 node_modules）\n3. 减少同步频率'
    },
    'server_busy': {
        'keywords': ['503', 'Service Unavailable', 'service unavailable'],
        'title': '服务器繁忙',
        'message': '服务器暂时无法处理请求',
        'hint': '可能原因：\n1. 服务器负载过高\n2. 正在维护中\n3. 请求过于频繁\n建议稍后重试'
    },
    'server_error': {
        'keywords': ['500', 'Internal Server Error', '502', 'Bad Gateway'],
        'title': '服务器内部错误',
        'message': '服务器发生内部错误',
        'hint': '这是服务器端的问题\n建议：\n1. 稍后重试\n2. 联系服务商确认服务状态'
    },

    # ---- 存储空间类错误 ----
    'storage_full': {
        'keywords': ['InsufficientSpace', 'insufficient space', 'quota', '413', 'storage'],
        'title': '存储空间不足',
        'message': '云端存储空间已满',
        'hint': '请检查：\n1. 坚果云剩余存储空间\n2. 清理不需要的文件\n3. 升级存储套餐'
    },
    'storage_full_507': {
        'keywords': ['507', 'Insufficient Storage'],
        'title': '存储空间不足(507)',
        'message': 'WebDAV 服务器存储空间不足',
        'hint': '请检查：\n1. 云端剩余空间\n2. 清理不需要的文件'
    },
    'file_too_large': {
        'keywords': ['too large', 'exceeds', 'File too large', '413'],
        'title': '文件过大',
        'message': '单个文件超过服务器限制',
        'hint': '坚果云免费版单文件限制：\n1. 上传：500MB\n2. 请拆分大文件或升级套餐'
    },

    # ---- 文件权限类错误 ----
    'forbidden': {
        'keywords': ['403', 'Forbidden', 'Permission denied'],
        'title': '权限不足',
        'message': '没有权限访问该路径',
        'hint': '请检查：\n1. 账号是否有读写权限\n2. 远程路径是否被锁定\n3. 联系管理员确认权限'
    },
    'locked': {
        'keywords': ['423', 'Locked', 'ResourceLocked'],
        'title': '资源已锁定(423)',
        'message': '远程资源已被锁定，无法操作',
        'hint': '请检查：\n1. 文件是否被其他进程锁定\n2. 先执行 UNLOCK 再操作\n3. 坚果云不支持 Lock/Unlock 方法'
    },
    'precondition_failed': {
        'keywords': ['412', 'Precondition Failed'],
        'title': '前置条件失败(412)',
        'message': 'ETag 或前置条件不匹配',
        'hint': '文件可能已被其他人修改，请重新获取最新版本后再试'
    },
    'conflict': {
        'keywords': ['409', 'Conflict', 'conflict'],
        'title': '资源冲突',
        'message': '远程目录不存在或资源冲突',
        'hint': '通常是因为远程父目录不存在\n程序会自动创建，一般可以忽略'
    },

    # ---- 本地文件类错误 ----
    'file_not_found': {
        'keywords': ['No such file', 'FileNotFoundError', 'cannot find'],
        'title': '文件不存在',
        'message': '本地文件不存在或已被删除',
        'hint': '请检查：\n1. 文件是否已被移动或删除\n2. 路径是否正确\n3. 刷新目录列表重试'
    },
    'permission_denied': {
        'keywords': ['Permission denied', 'Access denied', 'EACCES'],
        'title': '本地权限不足',
        'message': '无法读取本地文件',
        'hint': '请检查：\n1. 文件是否被其他程序占用\n2. 是否有读取权限\n3. 尝试以管理员身份运行'
    },
}


def classify_error(error_msg: str) -> dict:
    """
    根据错误信息分类，返回对应的错误提示
    返回: {'title': str, 'message': str, 'hint': str} 或 None
    """
    error_lower = error_msg.lower()
    
    # 按优先级匹配（限流类 > 认证类 > 连接类 > 其他）
    priority_order = [
        'blocked_temporarily', 'rate_limited', 'server_busy', 'server_error',
        'storage_full', 'storage_full_507', 'file_too_large',
        'auth_failed', 'auth_expired',
        'locked', 'precondition_failed',
        'forbidden', 'conflict',
        'not_found', 'path_invalid',
        'connection_refused', 'connection_timeout', 'dns_error', 'ssl_error', 'no_internet',
        'file_not_found', 'permission_denied',
    ]
    
    for error_type in priority_order:
        info = ERROR_HINTS[error_type]
        for keyword in info['keywords']:
            if keyword.lower() in error_lower:
                return info
    
    return None


def format_error(error_msg: str) -> str:
    """
    格式化错误信息为用户友好的提示
    """
    classified = classify_error(error_msg)
    if classified:
        return f"{classified['title']}：{classified['message']}\n{classified['hint']}"
    return f"连接失败：{error_msg}"


class WebDAVClient:
    """WebDAV客户端封装"""

    def __init__(self, url: str = "", username: str = "", password: str = "",
                 remote_base_path: str = "/"):
        self.url = url
        self.username = username
        self.password = password
        self.remote_base_path = remote_base_path.rstrip('/')
        self._client: Optional[Client] = None
        # 请求频率控制（坚果云限制：免费版≤600次/30分钟，付费版≤1500次/30分钟）
        self._last_request_time = 0
        self._min_request_interval = 0.5  # 最小请求间隔（秒），约 120次/分钟
        self._consecutive_429 = 0  # 连续限流计数，用于动态调整间隔

    def configure(self, url: str, username: str, password: str,
                  remote_base_path: str = "/"):
        """配置WebDAV连接参数"""
        self.url = url
        self.username = username
        self.password = password
        self.remote_base_path = remote_base_path.rstrip('/')
        self._client = None  # 重置客户端

    @staticmethod
    def validate_config(url: str, username: str, password: str) -> Optional[str]:
        """
        验证配置参数，返回错误信息或 None
        """
        if not url:
            return "请输入服务器地址"
        
        # 检查 URL 格式
        if not url.startswith(('http://', 'https://')):
            return "服务器地址必须以 http:// 或 https:// 开头"
        
        # 检查是否有明显的格式错误
        url_pattern = re.compile(
            r'^https?://'
            r'[a-zA-Z0-9]([a-zA-Z0-9\-]*[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9\-]*[a-zA-Z0-9])?)*'
            r'(:\d+)?'
            r'(/[^\s]*)?$'
        )
        if not url_pattern.match(url):
            return "服务器地址格式不正确，请检查是否有多余的空格或特殊字符"
        
        if not username:
            return "请输入用户名"
        
        if not password:
            return "请输入密码"
        
        return None

    def _rate_limit(self):
        """请求频率限制（自适应）"""
        now = time.time()
        elapsed = now - self._last_request_time
        if elapsed < self._min_request_interval:
            time.sleep(self._min_request_interval - elapsed)
        self._last_request_time = time.time()

    def _on_rate_limited(self):
        """遇到限流时动态增加等待间隔"""
        self._consecutive_429 += 1
        # 指数退让：0.5 → 1 → 2 → 4 → 8 秒
        self._min_request_interval = min(0.5 * (2 ** self._consecutive_429), 8.0)
        logger.warning(f"触发坚果云限流，请求间隔调整为 {self._min_request_interval:.1f}秒")

    def _on_request_success(self):
        """请求成功，逐渐恢复正常间隔"""
        if self._consecutive_429 > 0:
            self._consecutive_429 = max(0, self._consecutive_429 - 1)
            self._min_request_interval = max(0.5, 0.5 * (2 ** self._consecutive_429))

    def _get_client(self) -> Client:
        """获取或创建WebDAV客户端实例"""
        if self._client is None:
            if not self.url:
                raise ValueError("WebDAV URL 未配置")
            options = {
                'webdav_hostname': self.url,
                'webdav_login': self.username,
                'webdav_password': self.password,
                'webdav_timeout': 60,
            }
            if self.remote_base_path and self.remote_base_path not in ('/', ''):
                options['webdav_root'] = self.remote_base_path
            self._client = Client(options)
        return self._client

    def test_connection(self) -> tuple:
        """
        测试WebDAV连接
        返回: (success: bool, message: str)
        """
        # 先验证配置
        validation_error = self.validate_config(self.url, self.username, self.password)
        if validation_error:
            return False, validation_error

        try:
            # 先不设 webdav_root，测试根目录连通性
            saved_root = self.remote_base_path
            self.remote_base_path = '/'
            self._client = None  # 强制重建客户端（不带 webdav_root）
            
            client = self._get_client()
            client.list()  # 测试根目录
            
            # 根目录连通 → 在不带 webdav_root 的客户端上创建目标目录
            # （注意：不能在设了 webdav_root 之后再创建，否则路径会重复 /backup/backup）
            if saved_root and saved_root not in ('/', ''):
                self._ensure_remote_dir(saved_root)
            
            # 恢复 webdav_root 配置
            self.remote_base_path = saved_root
            self._client = None
            
            return True, "连接成功！"
        except WebDavConnectionError as e:
            return False, format_error(str(e))
        except ValueError as e:
            return False, str(e)
        except Exception as e:
            return False, format_error(str(e))

    def list_remote(self, remote_path: str = "/") -> List[str]:
        """列出远程目录内容（绕过 webdav3 的 check，直接 PROPFIND）"""
        try:
            client = self._get_client()
            full_path = self._join_path(remote_path)
            # 直接用 execute_request 做 PROPFIND，绕过 cherck 的坚果云兼容问题
            response = client.execute_request(action='list', path=full_path)
            # 解析 XML 响应提取 href
            items = self._parse_propfind_response(response.content)
            return items
        except Exception as e:
            logger.error(f"列出远程目录失败 [{remote_path}]: {e}")
            return []

    @staticmethod
    def _parse_propfind_response(xml_bytes: bytes) -> List[str]:
        """解析 PROPFIND XML 响应，提取文件名列表（目录名带 / 后缀）"""
        import xml.etree.ElementTree as ET
        items = []
        try:
            root = ET.fromstring(xml_bytes)
            ns = {'d': 'DAV:'}
            for response in root.findall('.//d:response', ns):
                href = response.find('d:href', ns)
                if href is not None and href.text:
                    name = href.text.rstrip('/')
                    if name and name != '.':
                        parts = name.strip('/').split('/')
                        if parts and parts[-1]:
                            # 检查是否为目录：href 以 / 结尾 OR resourcetype 包含 collection
                            is_dir = href.text.endswith('/')
                            if not is_dir:
                                propstat = response.find('d:propstat', ns)
                                if propstat is None:
                                    propstat = response
                                prop = propstat.find('d:prop', ns)
                                if prop is not None:
                                    res_type = prop.find('d:resourcetype', ns)
                                    if res_type is not None:
                                        is_dir = res_type.find('d:collection', ns) is not None
                            items.append(parts[-1] + ('/' if is_dir else ''))
        except ET.ParseError:
            pass
        return items

    def is_remote_dir(self, remote_path: str) -> bool:
        """检查远程路径是否为目录"""
        # list_remote 返回的目录名带 /，因此简单判断即可
        return remote_path.endswith('/')

    def upload_file(self, local_path: str, remote_path: str, retry_count: int = 3) -> bool:
        """上传单个文件（带重试机制）"""
        for attempt in range(retry_count):
            try:
                self._rate_limit()
                client = self._get_client()
                full_remote = self._join_path(remote_path)
                remote_dir = '/'.join(full_remote.split('/')[:-1])
                self._ensure_remote_dir(remote_dir)
                
                # 使用 execute_request 直接 PUT，绕过 webdav3 的 parent check
                from webdav3.urn import Urn
                urn = Urn(full_remote)
                with open(local_path, 'rb') as f:
                    client.execute_request(
                        action='upload',
                        path=urn.quote(),
                        data=f
                    )
                logger.info(f"上传成功: {local_path} -> {remote_path}")
                return True
            except Exception as e:
                error_msg = str(e)
                classified = classify_error(error_msg)
                
                # 存储空间不足 / 文件过大 / 锁定 - 不重试
                if classified and classified['title'] in (
                    '存储空间不足', '存储空间不足(507)', '文件过大',
                    '资源已锁定(423)', '前置条件失败(412)'
                ):
                    logger.error(f"上传失败 [{local_path}]: {classified['title']} - {classified['hint']}")
                    return False
                
                # 权限不足 - 不重试
                if classified and classified['title'] in ('权限不足', '本地权限不足'):
                    logger.error(f"上传失败 [{local_path}]: {classified['title']} - {classified['hint']}")
                    return False
                
                # 503/限流 - 等待后重试
                if '503' in error_msg and attempt < retry_count - 1:
                    wait_time = (attempt + 1) * 2
                    if classified:
                        logger.warning(f"{classified['title']}，{wait_time}秒后重试: {os.path.basename(local_path)}")
                    else:
                        logger.warning(f"服务器繁忙(503)，{wait_time}秒后重试: {os.path.basename(local_path)}")
                    time.sleep(wait_time)
                    continue

                # 429 限流 - 自适应调整间隔后重试
                if '429' in error_msg and attempt < retry_count - 1:
                    self._on_rate_limited()
                    logger.warning(f"触发限流(429)，间隔已调整，{attempt+1}s后重试: {os.path.basename(local_path)}")
                    time.sleep(attempt + 1)
                    continue
                
                # 409 冲突 - 通常是目录不存在，自动创建后重试一次
                if '409' in error_msg and attempt == 0:
                    logger.debug(f"资源冲突(409)，尝试创建目录后重试: {remote_path}")
                    time.sleep(0.5)
                    continue
                
                # 其他错误 - 记录并返回
                if classified:
                    logger.error(f"上传失败 [{local_path}]: {classified['title']} - {classified['message']}")
                else:
                    logger.error(f"上传失败 [{local_path}]: {e}")
                return False
        return False

    def download_file(self, remote_path: str, local_path: str) -> bool:
        """下载单个文件（绕过 webdav3 的 check，直接 GET）"""
        try:
            self._rate_limit()
            client = self._get_client()
            full_remote = self._join_path(remote_path)
            os.makedirs(os.path.dirname(local_path) or '.', exist_ok=True)
            # 使用 execute_request 直接 GET，绕过 download_sync 内部的 check/is_dir
            from webdav3.urn import Urn
            urn = Urn(full_remote)
            response = client.execute_request(
                action='download',
                path=urn.quote()
            )
            with open(local_path, 'wb') as f:
                f.write(response.content)
            logger.info(f"下载成功: {remote_path} -> {local_path}")
            return True
        except Exception as e:
            classified = classify_error(str(e))
            if classified:
                logger.error(f"下载失败 [{remote_path}]: {classified['title']} - {classified['message']}")
            else:
                logger.error(f"下载失败 [{remote_path}]: {e}")
            return False

    def delete_remote(self, remote_path: str) -> bool:
        """删除远程文件/目录"""
        try:
            self._rate_limit()
            client = self._get_client()
            full_remote = self._join_path(remote_path)
            client.clean(full_remote)
            logger.info(f"删除成功: {remote_path}")
            return True
        except Exception as e:
            classified = classify_error(str(e))
            if classified:
                logger.error(f"删除失败 [{remote_path}]: {classified['title']} - {classified['message']}")
            else:
                logger.error(f"删除失败 [{remote_path}]: {e}")
            return False

    def remote_exists(self, remote_path: str) -> bool:
        """检查远程文件/目录是否存在"""
        try:
            self._rate_limit()
            client = self._get_client()
            full_remote = self._join_path(remote_path)
            return client.check(full_remote)
        except Exception:
            return False

    def _ensure_remote_dir(self, remote_dir: str):
        """确保远程目录存在，递归创建每一层"""
        if not remote_dir or remote_dir == '/':
            return
        
        parts = remote_dir.strip('/').split('/')
        client = self._get_client()
        current_path = ''
        
        for part in parts:
            if not part:
                continue
            current_path = f"{current_path}/{part}"
            
            try:
                self._rate_limit()
                # 使用 execute_request 确保认证正确传递
                response = client.execute_request(
                    action='mkdir',
                    path=current_path
                )
                if response.status_code in (200, 201):
                    logger.debug(f"创建远程目录: {current_path}")
                elif response.status_code in (405, 409):
                    logger.debug(f"远程目录已存在: {current_path}")
            except Exception as e:
                # 405 = 目录已存在（某些服务器），409 = 已存在，忽略
                if '405' in str(e) or '409' in str(e):
                    logger.debug(f"远程目录已存在: {current_path}")
                elif 'RemoteParentNotFound' in str(e):
                    logger.warning(f"创建远程目录失败 [{current_path}]: 父目录不存在")
                else:
                    logger.warning(f"创建远程目录失败 [{current_path}]: {e}")

    def _join_path(self, remote_path: str) -> str:
        """拼接远程路径"""
        if remote_path.startswith('/'):
            return remote_path
        return f"{self.remote_base_path}/{remote_path}"

    @staticmethod
    def file_md5(filepath: str, chunk_size: int = 8192) -> str:
        """计算文件MD5"""
        md5 = hashlib.md5()
        try:
            with open(filepath, 'rb') as f:
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    md5.update(chunk)
            return md5.hexdigest()
        except IOError:
            return ""

    # ============================================================
    # 配置云同步
    # ============================================================
    CLOUD_CONFIG_DIR = '/WebDAVSyncSettings'
    CLOUD_CONFIG_PATH = '/WebDAVSyncSettings/config.json'

    def upload_config_json(self, json_str: str) -> bool:
        """
        上传配置 JSON 到云端 /WebDAVSyncSettings/config.json
        自动创建目录（绕过 webdav3 的 check）
        """
        try:
            client = self._get_client()
            self._ensure_remote_dir(self.CLOUD_CONFIG_DIR)
            
            from webdav3.urn import Urn
            urn = Urn(self.CLOUD_CONFIG_PATH)
            # 直接用 execute_request（避免 upload_sync 内部的 check）
            client.execute_request(
                action='upload',
                path=urn.quote(),
                data=json_str.encode('utf-8')
            )
            logger.info(f"配置已备份到云端: {self.CLOUD_CONFIG_PATH}")
            return True
        except Exception as e:
            logger.warning(f"备份配置到云端失败: {e}")
            return False

    def download_config_json(self) -> Optional[str]:
        """
        从云端 /WebDAVSyncSettings/config.json 下载配置
        返回 JSON 字符串或 None
        """
        try:
            client = self._get_client()
            from webdav3.urn import Urn
            urn = Urn(self.CLOUD_CONFIG_PATH)
            response = client.execute_request(
                action='download',
                path=urn.quote()
            )
            return response.content.decode('utf-8')
        except Exception as e:
            logger.warning(f"从云端下载配置失败: {e}")
            return None
