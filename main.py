"""
WebDAV Sync - 目录监控与自动同步工具
主入口文件
"""
import sys
import os
import logging
from datetime import datetime

# 确保能找到同目录下的模块
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

sys.path.insert(0, BASE_DIR)
os.chdir(BASE_DIR)

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QPolygon, QPen

from gui.main_window import MainWindow
from config_manager import get_log_dir, get_app_dir

# qfluentwidgets 主题设置
from qfluentwidgets import setTheme, Theme, setThemeColor


def setup_logging():
    """配置日志"""
    log_dir = get_log_dir()
    log_file = os.path.join(
        log_dir,
        f"webdav_sync_{datetime.now().strftime('%Y%m%d')}.log"
    )

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        handlers=[
            logging.FileHandler(log_file, encoding='utf-8'),
            logging.StreamHandler()
        ]
    )
    return logging.getLogger('WebDAVSync')


def create_default_icon() -> str:
    """
    生成白色主题图标：白色圆角背景 + 蓝色云同步符号
    返回图标文件路径
    """
    icon_path = os.path.join(get_app_dir(), 'icon.ico')
    if os.path.exists(icon_path):
        return icon_path

    try:
        from PyQt6.QtCore import QSize, QPoint
        from PyQt6.QtGui import QPainterPath

        sizes = [256, 128, 64, 48, 32, 16]

        for size in sizes:
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            s = size / 64.0  # 缩放因子

            # 白色圆角矩形背景（带轻微阴影效果）
            painter.setBrush(QColor("#FFFFFF"))
            painter.setPen(QPen(QColor("#E5E7EB"), max(1, int(1 * s))))
            painter.drawRoundedRect(
                int(2 * s), int(2 * s),
                int(60 * s), int(60 * s),
                int(12 * s), int(12 * s)
            )

            # 蓝色云朵
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#0078D4"))
            
            # 云朵由多个椭圆组成
            painter.drawEllipse(
                int(14 * s), int(30 * s),
                int(18 * s), int(14 * s)
            )
            painter.drawEllipse(
                int(22 * s), int(22 * s),
                int(22 * s), int(18 * s)
            )
            painter.drawEllipse(
                int(32 * s), int(30 * s),
                int(16 * s), int(12 * s)
            )
            painter.drawRect(
                int(16 * s), int(36 * s),
                int(30 * s), int(8 * s)
            )

            # 白色向上箭头（同步符号）
            painter.setBrush(QColor("#FFFFFF"))
            arrow = QPolygon([
                QPoint(int(31 * s), int(24 * s)),
                QPoint(int(36 * s), int(30 * s)),
                QPoint(int(33 * s), int(30 * s)),
                QPoint(int(33 * s), int(38 * s)),
                QPoint(int(29 * s), int(38 * s)),
                QPoint(int(29 * s), int(30 * s)),
                QPoint(int(26 * s), int(30 * s)),
            ])
            painter.drawPolygon(arrow)

            painter.end()

            # 保存为ico（只保存第一个尺寸，PyQt会自动处理）
            if size == 256:
                pixmap.save(icon_path, 'ICO')

    except Exception as e:
        logging.getLogger('WebDAVSync').warning(f"创建图标失败: {e}")

    return icon_path


def main():
    """主函数"""
    logger = setup_logging()
    logger.info("=" * 50)
    logger.info("WebDAV Sync 启动")
    logger.info("=" * 50)

    # 高DPI支持
    os.environ.setdefault('QT_ENABLE_HIGHDPI_SCALING', '1')

    app = QApplication(sys.argv)
    app.setApplicationName("WebDAV Sync")
    app.setApplicationVersion("1.0.0")

    # ===== 设置浅色主题 =====
    setTheme(Theme.LIGHT)
    setThemeColor("#0078D4")  # Fluent Blue 主题色

    # 设置图标
    icon_path = create_default_icon()
    if icon_path and os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    # 创建主窗口
    window = MainWindow()

    # 检查是否最小化启动
    from config_manager import ConfigManager
    config = ConfigManager()
    if config.get('start_minimized', False):
        window.hide()
    else:
        window.show()

    logger.info("应用程序界面已加载")

    sys.exit(app.exec())


if __name__ == '__main__':
    main()
