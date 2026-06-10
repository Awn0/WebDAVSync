"""验证上传成功提示显示文件名"""
import sys, os, time, tempfile, shutil
sys.path.insert(0, r'D:\Desktop\WebDAVSync')
os.chdir(r'D:\Desktop\WebDAVSync')

from PyQt6.QtWidgets import QApplication
from sync_engine import SyncEngine
from config_manager import ConfigManager

app = QApplication(sys.argv)
config = ConfigManager()

tmp_dir = tempfile.mkdtemp(prefix='upload_test_')
print(f"临时目录: {tmp_dir}")

# 创建测试文件
for i in range(3):
    fname = f'文件_{i+1}.txt'
    with open(os.path.join(tmp_dir, fname), 'w', encoding='utf-8') as f:
        f.write(f'测试内容 #{i+1}\n')
    print(f"  已创建: {fname}")

config._config['watch_dirs'] = [{
    'local_path': tmp_dir,
    'remote_path': '/WebDAVSyncTest/upload_msg_test',
    'name': '上传提示测试',
    'enabled': True,
    'compress': False,
    'remark': ''
}]
config._config['change_debounce_seconds'] = 5

engine = SyncEngine()

sync_done = [False]
def on_completed(record):
    sync_done[0] = True
    print(f'\n>>> 同步完成: {record.status}, {record.file_count} 个文件, {record.duration:.1f}s')

def on_progress(msg):
    # 只显示上传相关的消息
    if '上传' in msg or '✓' in msg:
        print(f'  {msg}')

engine.sync_completed.connect(on_completed)
engine.sync_progress.connect(on_progress)

print('启动监控...')
engine.start_monitoring()
time.sleep(0.5)
print(f'监控状态: {engine.monitor.is_running}')

# 触发变更
time.sleep(1)
with open(os.path.join(tmp_dir, '新文件.txt'), 'w', encoding='utf-8') as f:
    f.write('触发自动上传\n')
print('已创建触发文件: 新文件.txt')
print('等待防抖+上传...')

deadline = time.time() + 40
while time.time() < deadline:
    app.processEvents()
    time.sleep(0.1)
    if sync_done[0]:
        break

time.sleep(1)
engine.stop_monitoring()
shutil.rmtree(tmp_dir, ignore_errors=True)
config._config['watch_dirs'] = []
config._save()

# 清理远端
import requests
cfg = config.get_webdav_config()
auth = (cfg['username'], cfg['password'])
base = 'https://dav.jianguoyun.com/dav/WebDAVSyncTest/upload_msg_test'
for fname in ['新文件.txt', '文件_1.txt', '文件_2.txt', '文件_3.txt']:
    requests.delete(f'{base}/{fname}', auth=auth)
requests.delete(base, auth=auth)
print('远端已清理')

app.quit()
print('完成')
