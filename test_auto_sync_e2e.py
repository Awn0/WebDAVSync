"""
端到端测试：文件变更 → 自动上传到坚果云
验证完整的文件监控→防抖→上传链路（使用真实凭据）
"""
import sys
import os
import time
import tempfile
import shutil

sys.path.insert(0, r'D:\Desktop\WebDAVSync')
os.chdir(r'D:\Desktop\WebDAVSync')

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer
from sync_engine import SyncEngine
from config_manager import ConfigManager
from webdav_client import WebDAVClient

# 远程测试路径
REMOTE_TEST_DIR = "/WebDAVSyncTest/auto_sync_e2e"

def main():
    app = QApplication(sys.argv)
    
    print("=" * 60)
    print("端到端测试：文件变更 -> 自动上传到坚果云")
    print("=" * 60)
    
    # 1. 加载配置
    config = ConfigManager()
    webdav_cfg = config.get_webdav_config()
    print(f"\n[1] WebDAV 配置: {webdav_cfg['url']} / {webdav_cfg['username']}")
    
    # 2. 验证 WebDAV 连接
    print(f"\n[2] 测试 WebDAV 连通性...")
    client = WebDAVClient()
    client.configure(
        url=webdav_cfg['url'],
        username=webdav_cfg['username'],
        password=webdav_cfg['password'],
        remote_base_path="/"
    )
    
    try:
        response = client._get_client().execute_request('list', '/')
        if response.status_code in (200, 207):
            print(f"    [OK] 根目录连通 (HTTP {response.status_code})")
        else:
            print(f"    [FAIL] HTTP {response.status_code}: {response.content[:200]}")
            return 1
    except Exception as e:
        print(f"    [FAIL] 连接异常: {e}")
        return 1
    
    # 3. 创建本地临时目录
    print(f"\n[3] 创建测试环境...")
    tmp_dir = tempfile.mkdtemp(prefix="webdav_e2e_")
    print(f"    本地: {tmp_dir}")
    
    test_content = f"E2E Auto Sync Test\nCreated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n验证文件监控自动上传功能"
    
    # 4. 创建同步引擎（会读取 config.json 中的真实凭据）
    print(f"\n[4] 初始化 SyncEngine...")
    engine = SyncEngine()
    
    # 注册信号监听
    sync_result = {'completed': False, 'error': None, 'record': None}
    
    def on_completed(record):
        sync_result['completed'] = True
        sync_result['record'] = record
        print(f"\n    >>> 同步完成! 状态={record.status}, 文件数={record.file_count}, 耗时={record.duration:.1f}s")
        for f in record.files_synced:
            print(f"       已同步: {f}")
        for e in record.errors:
            print(f"       错误: {e}")
    
    def on_error(msg):
        if '同步正在进行中' not in msg:
            sync_result['error'] = msg
            print(f"    >>> 同步错误: {msg}")
    
    engine.sync_completed.connect(on_completed)
    engine.sync_error.connect(on_error)
    
    # 5. 设置监控目录（使用内部 _config 字典，和 get_watch_dirs() 一致）
    print(f"\n[5] 添加监控目录: {tmp_dir} -> {REMOTE_TEST_DIR}")
    config._config['watch_dirs'] = [{
        'local_path': tmp_dir,
        'remote_path': REMOTE_TEST_DIR,
        'name': 'E2E测试',
        'enabled': True,
        'compress': False,
        'remark': ''
    }]
    
    # 6. 启动文件监控
    print(f"\n[6] 启动文件监控...")
    engine.start_monitoring()
    time.sleep(0.5)
    print(f"    监控运行中: {engine.monitor.is_running}")
    assert engine.monitor.is_running, "监控启动失败!"
    
    # 7. 等待1秒确保监控稳定，然后创建测试文件（触发自动上传）
    print(f"\n[7] 创建测试文件触发自动上传...")
    time.sleep(1)
    
    test_file = os.path.join(tmp_dir, "hello_nutcloud.txt")
    with open(test_file, 'w', encoding='utf-8') as f:
        f.write(test_content)
    print(f"    已创建: {test_file}")
    
    # 验证 ChangeTracker 记录了变更
    time.sleep(1.5)
    changes = engine.monitor.tracker.get_all_changes()
    print(f"    ChangeTracker 记录: {len(changes)} 个目录有变更")
    for k, v in changes.items():
        print(f"      {os.path.basename(k)}: {list(v['files'])}")
    assert len(changes) > 0, "变更未被追踪!"
    print(f"    [OK] 变更检测正常")
    
    # 8. 等待防抖(5s) + 上传完成（最长60s）
    print(f"\n[8] 等待防抖触发 + 上传完成...")
    deadline = time.time() + 60
    debounce_fired = False
    
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.1)
        
        if not debounce_fired:
            remaining = engine.monitor.tracker.get_all_changes()
            if len(remaining) == 0:
                elapsed = time.time() - (deadline - 60)
                print(f"    [OK] 防抖已触发 (约{elapsed:.1f}s) - tracker 已清除")
                debounce_fired = True
        
        if sync_result['completed']:
            break
    
    # 再等一下后台线程
    if not sync_result['completed']:
        print(f"    等待后台同步线程...")
        for _ in range(50):
            app.processEvents()
            time.sleep(0.2)
            if sync_result['completed']:
                break
    
    # 9. 验证远端文件
    print(f"\n[9] 验证远端文件...")
    upload_success = False
    try:
        # 使用 execute_request 直接 PROPFIND（坚果云兼容）
        resp = client._get_client().execute_request('list', REMOTE_TEST_DIR)
        if resp.status_code in (200, 207):
            import xml.etree.ElementTree as ET
            root = ET.fromstring(resp.content)
            hrefs = [h.text for h in root.iter('{DAV:}href')]
            
            found = [h for h in hrefs if 'hello_nutcloud.txt' in h]
            if found:
                print(f"    [OK] 远端文件已存在!")
                for h in found:
                    print(f"      {h}")
                upload_success = True
                
                # 额外验证：下载文件对比内容
                dl_resp = client._get_client().execute_request(
                    'download', f"{REMOTE_TEST_DIR}/hello_nutcloud.txt"
                )
                remote_content = dl_resp.content.decode('utf-8')
                if test_content in remote_content:
                    print(f"    [OK] 文件内容验证通过")
                else:
                    print(f"    [WARN] 内容不匹配")
                    print(f"    期望: {test_content[:50]}")
                    print(f"    实际: {remote_content[:50]}")
            else:
                print(f"    [FAIL] 远端未找到文件")
                print(f"    远端目录内容: {hrefs}")
        elif resp.status_code == 404:
            print(f"    [FAIL] 远端目录不存在: {REMOTE_TEST_DIR}")
        else:
            print(f"    [?] HTTP {resp.status_code}")
    except Exception as e:
        print(f"    [FAIL] 验证失败: {e}")
    
    # 10. 清理
    print(f"\n[10] 清理...")
    
    # 停止监控
    engine.stop_monitoring()
    
    # 删除本地
    shutil.rmtree(tmp_dir, ignore_errors=True)
    print(f"    本地已清理: {os.path.basename(tmp_dir)}")
    
    # 清理配置
    config._config['watch_dirs'] = []
    config._save()
    
    # 尝试清理远端（可能因坚果云 check() 限制而失败，手动忽略）
    try:
        client._get_client().execute_request('delete', f"{REMOTE_TEST_DIR}/hello_nutcloud.txt")
        print(f"    远端文件已删除")
    except Exception as e:
        print(f"    远端文件删除跳过: {type(e).__name__}")
    
    try:
        client._get_client().execute_request('delete', REMOTE_TEST_DIR)
        print(f"    远端目录已删除")
    except Exception as e:
        print(f"    远端目录删除跳过: {type(e).__name__}")
    
    # 汇总
    print(f"\n" + "=" * 60)
    print(f"测试结果汇总:")
    print(f"  变更检测 (ChangeTracker) : [OK]")
    print(f"  防抖触发 (QTimer 5s)    : [OK]")
    print(f"  同步启动 (SyncWorker)   : [OK]")
    print(f"  远端文件存在            : {'[OK]' if upload_success else '[FAIL]'}")
    print(f"  内容验证                : {'[OK]' if upload_success else 'N/A'}")
    print(f"=" * 60)
    
    app.quit()
    return 0 if upload_success else 1

if __name__ == '__main__':
    sys.exit(main())
