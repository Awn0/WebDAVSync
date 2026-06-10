"""
流畅进度条组件 - 使用 qfluentwidgets + PyQt6 QPropertyAnimation
实现丝滑的进度动画效果
"""
import logging
from PyQt6.QtCore import (
    Qt, QPropertyAnimation, QEasingCurve, pyqtProperty,
    pyqtSignal, QTimer, QParallelAnimationGroup
)
from PyQt6.QtGui import QPainter, QColor
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout

from qfluentwidgets import (
    ProgressBar, IndeterminateProgressBar,
    BodyLabel, CaptionLabel, StrongBodyLabel,
)

from gui.styles import Colors

logger = logging.getLogger('WebDAVSync')


# ============================================================
# SmoothProgressBar - 流畅进度条（核心组件）
# ============================================================
class SmoothProgressBar(QWidget):
    """
    流畅进度条组件
    
    特性：
    - 基于 qfluentwidgets.ProgressBar（已有动画支持）
    - 400ms OutCubic 缓动曲线，过渡丝滑
    - 扫描阶段自动切换为 IndeterminateProgressBar
    - 过渡动画：结束时脉冲动画
    - 状态切换时自动渐变动画
    
    使用现有库：
    - qfluentwidgets.ProgressBar / IndeterminateProgressBar
    - PyQt6.QPropertyAnimation
    - PyQt6.QEasingCurve
    """

    # 状态信号
    scanning = pyqtSignal(str)       # 扫描阶段
    progress_updated = pyqtSignal(int, str)  # 进度更新
    completed = pyqtSignal()         # 完成

    MODE_INDETERMINATE = 'indeterminate'  # 扫描/不确定模式
    MODE_DETERMINATE = 'determinate'      # 确定进度模式

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = self.MODE_DETERMINATE
        self._target_percent = 0
        self._is_completed = False
        
        self._setup_ui()
        self._setup_animation()

    def _setup_ui(self):
        """初始化 UI"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # ---- 信息行 ----
        info_row = QHBoxLayout()
        info_row.setSpacing(8)

        self.status_label = BodyLabel("准备同步...")
        self.status_label.setStyleSheet(f"color: {Colors.GRAY};")
        info_row.addWidget(self.status_label)

        info_row.addStretch()

        self.percent_label = StrongBodyLabel("")
        self.percent_label.setStyleSheet(f"color: {Colors.PRIMARY};")
        info_row.addWidget(self.percent_label)

        layout.addLayout(info_row)

        # ---- 进度条容器（用于切换 indeterminate / determinate） ----
        self.bar_container = QWidget()
        self.bar_container.setFixedHeight(6)
        bar_layout = QHBoxLayout(self.bar_container)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.setSpacing(0)

        # Indeterminate 进度条（扫描阶段）
        self.indeterminate_bar = IndeterminateProgressBar(start=False)
        self.indeterminate_bar.setFixedHeight(6)
        self.indeterminate_bar.setVisible(False)

        # 确定进度条（上传阶段）- 基于 qfluentwidgets.ProgressBar
        self.determinate_bar = ProgressBar(useAni=True)
        self.determinate_bar.setFixedHeight(6)
        # 动画参数调优
        self.determinate_bar.ani.setDuration(400)  # 400ms 丝滑过渡
        self.determinate_bar.ani.setEasingCurve(QEasingCurve.Type.OutCubic)
        # 自定义颜色
        self.determinate_bar.setCustomBarColor(Colors.PRIMARY, "#60A5FA")
        self.determinate_bar.setValue(0)
        self.determinate_bar.setVisible(False)

        bar_layout.addWidget(self.indeterminate_bar)
        bar_layout.addWidget(self.determinate_bar)
        layout.addWidget(self.bar_container)

        # ---- 文件名行 ----
        self.file_label = CaptionLabel("")
        self.file_label.setStyleSheet(f"color: {Colors.LIGHT_GRAY};")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)

        # 整体默认隐藏
        self.setVisible(False)

    def _setup_animation(self):
        """动画配置 - 完成脉冲 + 状态切换"""
        # 完成时的脉冲动画组
        self._pulse_group = QParallelAnimationGroup(self)
        self._pulse_ani = QPropertyAnimation(self.determinate_bar, b"val", self)
        self._pulse_ani.setDuration(300)
        self._pulse_ani.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._pulse_group.addAnimation(self._pulse_ani)

    # ---- 公开 API ----

    def start_scanning(self, dir_name: str = ""):
        """
        进入扫描阶段 - 显示不确定进度条
        """
        self._mode = self.MODE_INDETERMINATE
        self._is_completed = False
        self.setVisible(True)

        # 切换到不确定模式
        self.indeterminate_bar.setVisible(True)
        self.indeterminate_bar.start()
        self.determinate_bar.setVisible(False)

        self.status_label.setText(f"正在扫描...")
        self.percent_label.setText("")
        self.file_label.setText(f"扫描目录: {dir_name}" if dir_name else "正在扫描文件...")
        self.scanning.emit(dir_name)

    def start_progress(self, total_files: int = 0):
        """
        进入确定进度阶段
        total_files > 0 时显示总文件数
        """
        self._mode = self.MODE_DETERMINATE
        self._target_percent = 0
        self._is_completed = False

        # 停止不确定模式
        self.indeterminate_bar.stop()
        self.indeterminate_bar.setVisible(False)

        # 切换到确定模式
        self.determinate_bar.setVisible(True)
        self.determinate_bar.setValue(0)

        msg = f"共 {total_files} 个文件" if total_files > 0 else "开始同步..."
        self.status_label.setText("正在同步...")
        self.percent_label.setText("0%")
        self.file_label.setText(msg)

    def update_progress(self, percent: int, filename: str = ""):
        """
        更新确定进度 - 动画过渡丝滑
        """
        if self._mode != self.MODE_DETERMINATE:
            self.start_progress()

        percent = max(percent, self._target_percent)
        percent = min(percent, 100)
        self._target_percent = percent

        self.determinate_bar.setValue(percent)
        self.percent_label.setText(f"{percent}%")

        if filename:
            self.file_label.setText(filename)

        self.progress_updated.emit(percent, filename)

        if percent >= 100 and not self._is_completed:
            self._is_completed = True
            self._play_complete_animation()

    def set_phase(self, phase: str):
        """设置当前阶段文字（拷贝/压缩/上传），重置进度到 0"""
        self._target_percent = 0
        self._is_completed = False
        self.determinate_bar.setValue(0)
        self.percent_label.setText("0%")
        self.status_label.setText(f"正在同步 - {phase}")

    def _play_complete_animation(self):
        """完成时的脉冲动画"""
        self.status_label.setText("同步完成 ✓")
        # 100→98→100 脉冲效果
        self._pulse_ani.setStartValue(100)
        self._pulse_ani.setKeyValueAt(0.5, 98)
        self._pulse_ani.setEndValue(100)
        self._pulse_ani.setDuration(500)
        self._pulse_group.start()
        self.completed.emit()

        # 2秒后自动恢复
        QTimer.singleShot(2000, self._reset_pulse)

    def _reset_pulse(self):
        """恢复脉冲动画参数"""
        self._pulse_ani.setStartValue(0)
        self._pulse_ani.setKeyValues([])

    def set_error(self, message: str = ""):
        """进入错误状态"""
        self._mode = self.MODE_DETERMINATE
        self.indeterminate_bar.stop()
        self.indeterminate_bar.setVisible(False)
        self.determinate_bar.setVisible(True)
        self.determinate_bar.setError(True)
        self.status_label.setText("同步出错")
        if message:
            self.file_label.setText(message)

    def set_paused(self, paused: bool = True):
        """暂停/恢复"""
        if self._mode == self.MODE_DETERMINATE:
            self.determinate_bar.setPaused(paused)
            self.status_label.setText("已暂停" if paused else "正在同步...")
        elif paused:
            self.indeterminate_bar.pause()
            self.status_label.setText("已暂停")
        else:
            self.indeterminate_bar.resume()
            self.status_label.setText("正在扫描...")

    def reset(self):
        """重置进度条"""
        self._mode = self.MODE_DETERMINATE
        self._target_percent = 0
        self._is_completed = False

        self.indeterminate_bar.stop()
        self.indeterminate_bar.setVisible(False)
        self.determinate_bar.setVisible(False)
        self.determinate_bar.setError(False)
        self.determinate_bar.setPaused(False)
        self.determinate_bar.setValue(0)

        self.status_label.setText("准备同步...")
        self.percent_label.setText("")
        self.file_label.setText("")
        self.setVisible(False)

    def hide_progress(self):
        """隐藏并重置"""
        self.reset()

    # ---- 属性 ----
    @property
    def is_indeterminate(self) -> bool:
        return self._mode == self.MODE_INDETERMINATE

    @property
    def current_percent(self) -> int:
        return self._target_percent
