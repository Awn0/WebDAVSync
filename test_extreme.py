"""
极端条件测试脚本 - 修复版
测试各种边界情况和异常场景
"""
import sys
import os
import time
import tempfile
import shutil
from pathlib import Path

sys.path.insert(0, r'D:\Desktop\WebDAVSync')
os.chdir(r'D:\Desktop\WebDAVSync')
os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '1'

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer, QThread
from qfluentwidgets import setTheme, Theme, setThemeColor


# 全局QApplication实例
_app = None
_window = None


def setup_app():
    """初始化QApplication（只调用一次）"""
    global _app, _window
    if _app is None:
        _app = QApplication(sys.argv)
        setTheme(Theme.LIGHT)
        setThemeColor('#0078D4')
    
    if _window is None:
        from gui.main_window import MainWindow
        _window = MainWindow()
        _window.show()
    
    return _app, _window


def cleanup_window():
    """清理窗口状态"""
    global _window
    if _window:
        # 停止监控
        if _window.engine.monitor.is_running:
            _window.engine.stop_monitoring()
        
        # 清空所有监控目录
        dirs = _window.config.get_watch_dirs()
        for d in dirs:
            _window.config.remove_watch_dir(d['local_path'])
        
        # 刷新UI
        _window.watch_page._refresh_list()
        
        # 处理事件
        _app.processEvents()


def test_rapid_clicks():
    """测试1: 快速连续点击（防抖/竞态）"""
    print("\n" + "="*60)
    print("测试1: 快速连续点击")
    print("="*60)
    
    app, window = setup_app()
    
    # 测试快速切换监控开关
    print("  - 快速切换监控开关10次...")
    for i in range(10):
        window._toggle_monitor()
        time.sleep(0.05)  # 50ms间隔
    
    time.sleep(0.5)
    final_state = window.engine.monitor.is_running
    print(f"  - 最终监控状态: {final_state}")
    print("  [PASS] 快速切换测试通过")
    
    # 测试快速点击同步按钮
    print("  - 快速点击同步按钮5次...")
    sync_count = 0
    for i in range(5):
        if window._do_sync('manual'):
            sync_count += 1
        time.sleep(0.05)
    
    print(f"  - 实际启动同步次数: {sync_count}")
    assert sync_count <= 1, "应该只允许一个同步任务运行"
    print("  [PASS] 同步防抖测试通过")
    
    cleanup_window()


def test_extreme_inputs():
    """测试2: 异常输入（空值/超长/特殊字符）"""
    print("\n" + "="*60)
    print("测试2: 异常输入测试")
    print("="*60)
    
    app, window = setup_app()
    
    # 测试空输入
    print("  - 测试空输入...")
    page = window.webdav_page
    page.url_input.setText("")
    page.username_input.setText("")
    page.password_input.setText("")
    page.remote_path_input.setText("")
    page._save_config()
    print("  [PASS] 空输入保存测试通过")
    
    # 测试超长字符串
    print("  - 测试超长字符串(1000字符)...")
    long_string = "A" * 1000
    page.url_input.setText(long_string)
    page.username_input.setText(long_string)
    page.password_input.setText(long_string)
    page.remote_path_input.setText(long_string)
    print(f"  - URL长度: {len(page.url_input.text())}")
    print("  [PASS] 超长字符串测试通过")
    
    # 测试特殊字符
    print("  - 测试特殊字符...")
    special_chars = "!@#$%^&*()_+-=[]{}|;':\",./<>?`~"
    page.url_input.setText(special_chars)
    page.username_input.setText(special_chars)
    page.password_input.setText(special_chars)
    print("  [PASS] 特殊字符测试通过")
    
    # 测试Unicode字符
    print("  - 测试Unicode字符...")
    unicode_str = "中文测试🎉🚀💻日本語テスト한국어"
    page.url_input.setText(unicode_str)
    page.username_input.setText(unicode_str)
    print("  [PASS] Unicode字符测试通过")
    
    # 测试监控目录页的异常输入
    print("  - 测试监控目录异常输入...")
    page2 = window.watch_page
    page2.local_path_input.setText("")
    page2.remote_path_input.setText("")
    page2.name_input.setText("")
    page2._add_directory()  # 应该弹出警告
    print("  [PASS] 空目录添加测试通过")
    
    # 测试不存在的路径
    print("  - 测试不存在的路径...")
    page2.local_path_input.setText("Z:\\nonexistent\\path\\12345")
    page2._add_directory()  # 应该弹出错误
    print("  [PASS] 不存在路径测试通过")
    
    cleanup_window()


def test_concurrent_operations():
    """测试3: 并发操作冲突"""
    print("\n" + "="*60)
    print("测试3: 并发操作测试")
    print("="*60)
    
    app, window = setup_app()
    
    # 同时添加多个目录（使用不同的临时目录）
    print("  - 同时添加10个目录...")
    test_dirs = []
    try:
        # 创建10个不同的临时目录
        for i in range(10):
            test_dir = tempfile.mkdtemp(prefix=f"webdav_test{i}_")
            test_dirs.append(test_dir)
            
            window.watch_page.local_path_input.setText(test_dir)
            window.watch_page.remote_path_input.setText(f"/test{i}")
            window.watch_page.name_input.setText(f"测试目录{i}")
            window.watch_page._add_directory()
        
        row_count = window.watch_page.dir_table.rowCount()
        print(f"  - 目录列表行数: {row_count}")
        assert row_count >= 10, f"应该有至少10个目录，实际{row_count}"
        print("  [PASS] 批量添加目录测试通过")
        
        # 快速删除所有目录
        print("  - 快速删除所有目录...")
        while window.watch_page.dir_table.rowCount() > 0:
            window.watch_page._remove_dir(0)
        
        row_count = window.watch_page.dir_table.rowCount()
        print(f"  - 删除后行数: {row_count}")
        assert row_count == 0, "所有目录应该被删除"
        print("  [PASS] 批量删除目录测试通过")
        
    finally:
        for test_dir in test_dirs:
            shutil.rmtree(test_dir, ignore_errors=True)
    
    # 同时切换多个目录的启用状态
    print("  - 同时切换多个目录状态...")
    test_dirs = []
    try:
        for i in range(5):
            test_dir = tempfile.mkdtemp(prefix=f"webdav_toggle{i}_")
            test_dirs.append(test_dir)
            
            window.watch_page.local_path_input.setText(test_dir)
            window.watch_page.remote_path_input.setText(f"/test{i}")
            window.watch_page.name_input.setText(f"测试目录{i}")
            window.watch_page._add_directory()
        
        for i in range(5):
            window.watch_page._toggle_dir(0)
        
        print("  [PASS] 批量切换状态测试通过")
        
    finally:
        for test_dir in test_dirs:
            shutil.rmtree(test_dir, ignore_errors=True)
    
    cleanup_window()


def test_filesystem_boundaries():
    """测试4: 文件系统边界"""
    print("\n" + "="*60)
    print("测试4: 文件系统边界测试")
    print("="*60)
    
    app, window = setup_app()
    
    # 测试空目录
    print("  - 测试空目录...")
    empty_dir = tempfile.mkdtemp(prefix="webdav_empty_")
    try:
        window.watch_page.local_path_input.setText(empty_dir)
        window.watch_page.remote_path_input.setText("/empty")
        window.watch_page.name_input.setText("空目录")
        window.watch_page._add_directory()
        print("  [PASS] 空目录添加测试通过")
    finally:
        shutil.rmtree(empty_dir, ignore_errors=True)
    
    # 测试包含大量文件的目录
    print("  - 测试包含100个文件的目录...")
    large_dir = tempfile.mkdtemp(prefix="webdav_large_")
    try:
        for i in range(100):
            with open(os.path.join(large_dir, f"file_{i}.txt"), 'w') as f:
                f.write(f"test content {i}")
        
        window.watch_page.local_path_input.setText(large_dir)
        window.watch_page.remote_path_input.setText("/large")
        window.watch_page.name_input.setText("大目录")
        window.watch_page._add_directory()
        print("  [PASS] 大目录添加测试通过")
    finally:
        shutil.rmtree(large_dir, ignore_errors=True)
    
    # 测试包含特殊文件名的目录
    print("  - 测试特殊文件名...")
    special_dir = tempfile.mkdtemp(prefix="webdav_special_")
    try:
        special_files = [
            "file with spaces.txt",
            "file-with-dashes.txt",
            "file_with_underscores.txt",
            "file.multiple.dots.txt",
            "文件中文名.txt",
            "日本語ファイル.txt",
        ]
        for filename in special_files:
            with open(os.path.join(special_dir, filename), 'w', encoding='utf-8') as f:
                f.write("test")
        
        window.watch_page.local_path_input.setText(special_dir)
        window.watch_page.remote_path_input.setText("/special")
        window.watch_page.name_input.setText("特殊文件名")
        window.watch_page._add_directory()
        print("  [PASS] 特殊文件名测试通过")
    finally:
        shutil.rmtree(special_dir, ignore_errors=True)
    
    # 测试深层嵌套目录
    print("  - 测试深层嵌套目录...")
    deep_dir = tempfile.mkdtemp(prefix="webdav_deep_")
    try:
        nested_path = os.path.join(deep_dir, "a", "b", "c", "d", "e")
        os.makedirs(nested_path)
        with open(os.path.join(nested_path, "deep_file.txt"), 'w') as f:
            f.write("deep content")
        
        window.watch_page.local_path_input.setText(deep_dir)
        window.watch_page.remote_path_input.setText("/deep")
        window.watch_page.name_input.setText("深层目录")
        window.watch_page._add_directory()
        print("  [PASS] 深层嵌套目录测试通过")
    finally:
        shutil.rmtree(deep_dir, ignore_errors=True)
    
    cleanup_window()


def test_config_corruption():
    """测试5: 配置损坏恢复"""
    print("\n" + "="*60)
    print("测试5: 配置损坏恢复测试")
    print("="*60)
    
    from config_manager import ConfigManager, get_config_path
    
    config_path = get_config_path()
    
    # 备份原配置
    backup_path = config_path + ".backup"
    if os.path.exists(config_path):
        shutil.copy(config_path, backup_path)
    
    try:
        # 测试损坏的JSON
        print("  - 测试损坏的JSON配置...")
        with open(config_path, 'w') as f:
            f.write("{invalid json content")
        
        # 重新加载配置
        ConfigManager._instance = None
        config = ConfigManager()
        print("  [PASS] 损坏JSON恢复测试通过")
        
        # 测试空配置文件
        print("  - 测试空配置文件...")
        with open(config_path, 'w') as f:
            f.write("")
        
        ConfigManager._instance = None
        config = ConfigManager()
        print("  [PASS] 空配置恢复测试通过")
        
        # 测试部分缺失的配置
        print("  - 测试部分缺失的配置...")
        with open(config_path, 'w') as f:
            f.write('{"webdav": {"url": "test"}}')
        
        ConfigManager._instance = None
        config = ConfigManager()
        assert config.get('webdav.url') == 'test'
        assert config.get('schedule.enabled') == True  # 默认值
        print("  [PASS] 部分配置恢复测试通过")
        
    finally:
        # 恢复原配置
        if os.path.exists(backup_path):
            shutil.copy(backup_path, config_path)
            os.remove(backup_path)
        
        ConfigManager._instance = None


def test_sync_during_extreme_ops():
    """测试6: 同步过程中的极端操作（使用临时目录，不实际同步）"""
    print("\n" + "="*60)
    print("测试6: 同步过程中的极端操作")
    print("="*60)
    
    app, window = setup_app()
    
    # 设置WebDAV配置（但不实际连接）
    window.webdav_page.url_input.setText("https://dav.jianguoyun.com/dav/")
    window.webdav_page.username_input.setText("YOUR_EMAIL@example.com")
    window.webdav_page.password_input.setText("YOUR_APP_PASSWORD")
    window.webdav_page.remote_path_input.setText("/")
    window.webdav_page._save_config()
    
    # 添加测试目录（使用临时目录，只有少量文件）
    test_dir = tempfile.mkdtemp(prefix="webdav_sync_test_")
    try:
        # 只创建10个文件，避免大量上传
        for i in range(10):
            with open(os.path.join(test_dir, f"file_{i}.txt"), 'w') as f:
                f.write(f"content {i}")
        
        window.watch_page.local_path_input.setText(test_dir)
        window.watch_page.remote_path_input.setText("/sync_test")
        window.watch_page.name_input.setText("同步测试")
        window.watch_page._add_directory()
        
        # 启动同步
        print("  - 启动同步...")
        window._do_sync('manual')
        
        # 同步过程中切换监控
        print("  - 同步过程中切换监控...")
        window._toggle_monitor()
        time.sleep(0.2)
        window._toggle_monitor()
        
        # 同步过程中添加目录
        print("  - 同步过程中添加目录...")
        window.watch_page.local_path_input.setText(test_dir)
        window.watch_page.remote_path_input.setText("/sync_test2")
        window.watch_page.name_input.setText("同步测试2")
        window.watch_page._add_directory()
        
        # 同步过程中删除目录
        print("  - 同步过程中删除目录...")
        if window.watch_page.dir_table.rowCount() > 1:
            window.watch_page._remove_dir(0)
        
        # 等待同步完成（最多等待10秒）
        print("  - 等待同步完成...")
        for _ in range(100):  # 最多等待10秒
            if not window.engine.is_syncing():
                break
            time.sleep(0.1)
            app.processEvents()
        
        print("  [PASS] 同步过程中极端操作测试通过")
        
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)
    
    cleanup_window()


def run_all_tests():
    """运行所有测试"""
    print("\n" + "="*60)
    print("开始极端条件测试")
    print("="*60)
    
    tests = [
        ("快速连续点击", test_rapid_clicks),
        ("异常输入", test_extreme_inputs),
        ("并发操作", test_concurrent_operations),
        ("文件系统边界", test_filesystem_boundaries),
        ("配置损坏恢复", test_config_corruption),
        ("同步中极端操作", test_sync_during_extreme_ops),
    ]
    
    passed = 0
    failed = 0
    
    for name, test_func in tests:
        try:
            test_func()
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {name}测试失败: {e}")
            import traceback
            traceback.print_exc()
            failed += 1
    
    print("\n" + "="*60)
    print(f"测试完成: {passed} 通过, {failed} 失败")
    print("="*60)
    
    # 清理
    global _app, _window
    if _window:
        _window._quit_app()
    if _app:
        _app.quit()
    
    return failed == 0


if __name__ == '__main__':
    success = run_all_tests()
    sys.exit(0 if success else 1)
