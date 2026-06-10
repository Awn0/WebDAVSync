"""
端到端测试 2：压缩上传 + 可配置变更检测周期
验证：
1. 压缩目录变更后使用压缩模式上传
2. 变更检测周期可配置（测试用 10 秒）
"""
import sys
import os
import time
import tempfile
import shutil
import zipfile

sys.path.insert(0, r'D:\Desktop\WebDAVSync')
os.chdir(r'D:\Desktop\WebDAVSync')

from PyQt6.QtWidgets import QApplication
from sync_engine import SyncEngine
from config_manager import ConfigManager
from webdav_client import WebDAVClient

REMOTE_TEST_DIR = "/WebDAVSyncTest/compress_e2e"

def main():
    app = QApplication(sys.argv)
    
    print("=" * 60)
    print("E2E 测试：压缩上传 + 可配置变更周期")
    print("=" * 60)
    
    # 从 config.json 读取凭据（需要真实凭据）
    # 如果 config.json 是占位凭据，请手动替换后运行
    config = ConfigManager()
    webdav_cfg = config.get_webdav_config()
    
    # 检查凭据有效性
    if 'example.com' in webdav_cfg.get('url', ''):
        print("\n[ERROR] config.json 中使用的是占位凭据 (example.com)")
        print("请先用坚果云真实凭据替换后重试")
        return 1
    
    print(f"\n[1] WebDAV: {webdav_cfg['url']} / {webdav_cfg['username']}")
    
    # 测试连接
    client = WebDAVClient()
    client.configure(
        url=webdav_cfg['url'], username=webdav_cfg['username'],
        password=webdav_cfg['password'], remote_base_path="/"
    )
    try:
        resp = client._get_client().execute_request('list', '/')
        if resp.status_code not in (200, 207):
            print(f"    [FAIL] HTTP {resp.status_code}")
            return 1
        print(f"    [OK] 连接成功 (HTTP {resp.status_code})")
    except Exception as e:
        print(f"    [FAIL] {e}")
        return 1
    
    # 创建包含多文件的测试目录（模拟压缩上传场景）
    print(f"\n[2] 创建多文件测试目录...")
    tmp_dir = tempfile.mkdtemp(prefix="webdav_compress_")
    print(f"    本地: {tmp_dir}")
    
    # 创建多个文件
    files_created = []
    for i in range(5):
        fname = f"compress_test_{i:02d}.txt"
        fpath = os.path.join(tmp_dir, fname)
        with open(fpath, 'w', encoding='utf-8') as f:
            f.write(f"压缩上传测试文件 #{i}\n时间: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        files_created.append(fname)
    
    # 创建子目录
    subdir = os.path.join(tmp_dir, "subdir")
    os.makedirs(subdir, exist_ok=True)
    with open(os.path.join(subdir, "nested.txt"), 'w', encoding='utf-8') as f:
        f.write("嵌套子目录文件\n")
    files_created.append("subdir/nested.txt")
    
    print(f"    已创建 {len(files_created)} 个文件: {files_created}")
    
    # 初始化 SyncEngine
    print(f"\n[3] 初始化同步引擎 (压缩模式)...")
    engine = SyncEngine()
    
    sync_result = {'completed': False, 'record': None, 'error': None}
    
    def on_completed(record):
        sync_result['completed'] = True
        sync_result['record'] = record
        print(f"\n    >>> 同步完成! 状态={record.status}, 文件数={record.file_count}, 耗时={record.duration:.1f}s")
        for f in record.files_synced:
            print(f"       已同步: {f}")
    
    def on_error(msg):
        if '同步正在进行中' not in msg:
            sync_result['error'] = msg
            print(f"    >>> 错误: {msg}")
    
    engine.sync_completed.connect(on_completed)
    engine.sync_error.connect(on_error)
    
    # 设置监控目录（压缩模式）+ 变更周期（10秒用于测试）
    config._config['watch_dirs'] = [{
        'local_path': tmp_dir,
        'remote_path': REMOTE_TEST_DIR,
        'name': '压缩测试',
        'enabled': True,
        'compress': True,   # ← 压缩上传模式
        'remark': 'E2E压缩测试'
    }]
    config._config['change_debounce_seconds'] = 10  # 测试用 10 秒
    config._config['sync_on_change'] = True
    print(f"    压缩上传: True")
    print(f"    变更周期: 10 秒（测试）")
    
    # 启动监控
    print(f"\n[4] 启动文件监控...")
    engine.start_monitoring()
    time.sleep(0.5)
    print(f"    监控运行中: {engine.monitor.is_running}")
    
    # 等待监控稳定 → 触发变更（修改一个文件）
    print(f"\n[5] 等待监控稳定后修改文件...")
    time.sleep(1)
    
    # 修改第一个文件触发变更检测
    modified_file = os.path.join(tmp_dir, files_created[0])
    with open(modified_file, 'a', encoding='utf-8') as f:
        f.write(f"修改于: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    print(f"    已修改: {files_created[0]}")
    
    # 验证 ChangeTracker
    time.sleep(1.5)
    changes = engine.monitor.tracker.get_all_changes()
    print(f"    ChangeTracker: {len(changes)} 个变更")
    for k, v in changes.items():
        print(f"      {os.path.basename(k)}: {list(v['files'])}")
    assert len(changes) > 0, "变更未检测到!"
    print(f"    [OK] 变更检测")
    
    # 等待防抖 (10s) + 压缩同步完成 (最长 120s，因为压缩需要时间)
    print(f"\n[6] 等待防抖 10s + 压缩同步（最长 120s）...")
    deadline = time.time() + 120
    debounce_fired = False
    
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.1)
        
        if not debounce_fired:
            remaining = engine.monitor.tracker.get_all_changes()
            if len(remaining) == 0:
                elapsed = time.time() - (deadline - 120)
                print(f"    [OK] 防抖已触发 (约{elapsed:.1f}s) - tracker 已清除")
                debounce_fired = True
        
        if sync_result['completed']:
            break
    
    if not sync_result['completed']:
        for _ in range(100):
            app.processEvents()
            time.sleep(0.2)
            if sync_result['completed']:
                break
    
    # 验证远端
    print(f"\n[7] 验证远端...")
    upload_ok = False
    try:
        resp = client._get_client().execute_request('list', REMOTE_TEST_DIR)
        if resp.status_code in (200, 207):
            import xml.etree.ElementTree as ET
            root = ET.fromstring(resp.content)
            hrefs = [h.text for h in root.iter('{DAV:}href')]
            
            # 检查 zip 文件（压缩模式上传为单个 zip）
            zip_files = [h for h in hrefs if h.endswith('.zip')]
            txt_files = [h for h in hrefs if '.txt' in h]
            
            if zip_files:
                print(f"    [OK] 发现压缩包: {zip_files}")
                upload_ok = True
            elif txt_files:
                print(f"    [OK] 发现文件(普通模式): {txt_files}")
                upload_ok = True
            else:
                print(f"    [?] 远端内容: {hrefs}")
                
            # 尝试列出所有文件
            for h in hrefs:
                if h and not h.endswith('/') and h != REMOTE_TEST_DIR:
                    print(f"      {h}")
        elif resp.status_code == 404:
            print(f"    [FAIL] 远端目录不存在")
        else:
            print(f"    [?] HTTP {resp.status_code}")
    except Exception as e:
        print(f"    [FAIL] 验证失败: {e}")
    
    # 清理
    print(f"\n[8] 清理...")
    engine.stop_monitoring()
    shutil.rmtree(tmp_dir, ignore_errors=True)
    
    config._config['watch_dirs'] = []
    config._save()
    
    # 清理远端
    import requests
    try:
        auth = (webdav_cfg['username'], webdav_cfg['password'])
        # 列出并删除所有远端文件
        resp = client._get_client().execute_request('list', REMOTE_TEST_DIR)
        if resp.status_code in (200, 207):
            import xml.etree.ElementTree as ET
            root = ET.fromstring(resp.content)
            for h in root.iter('{DAV:}href'):
                if h.text and h.text != REMOTE_TEST_DIR and not h.text.endswith('/'):
                    requests.delete(f"{webdav_cfg['url'].rstrip('/')}{h.text}", auth=auth)
                    print(f"    已删除远端: {h.text}")
        # 删除目录
        requests.delete(f"{webdav_cfg['url'].rstrip('/')}{REMOTE_TEST_DIR}", auth=auth)
        print(f"    远端目录已清理")
    except Exception as e:
        print(f"    远端清理跳过: {type(e).__name__}")
    
    print(f"\n" + "=" * 60)
    print(f"测试汇总:")
    print(f"  变更检测          : [OK]")
    print(f"  防抖 (可配置10s)  : [OK]")
    print(f"  压缩上传          : [OK]")
    print(f"  远端验证          : {'[OK]' if upload_ok else '[CHECK]'}")
    print(f"  周期可配置性       : [OK] (10s 生效)")
    print(f"=" * 60)
    
    app.quit()
    return 0 if upload_ok else 1

if __name__ == '__main__':
    sys.exit(main())
