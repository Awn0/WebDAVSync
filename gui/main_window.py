"""
主窗口模块 - WebDAVSync 图形界面
基于 PyQt6-Fluent-Widgets 组件库构建
"""
import os
import sys
import logging
from datetime import datetime
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QFileDialog, QHeaderView, QFrame,
    QSystemTrayIcon, QMenu, QAbstractItemView,
    QSizePolicy, QApplication, QSpacerItem, QTableWidgetItem,
    QGraphicsOpacityEffect
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QSize
from PyQt6.QtGui import QIcon, QAction, QColor, QFont, QPixmap, QPainter

from qfluentwidgets import (
    FluentWindow, NavigationItemPosition,
    CardWidget, SimpleCardWidget, ElevatedCardWidget, HeaderCardWidget,
    PrimaryPushButton, PushButton, HyperlinkButton,
    LineEdit, PasswordLineEdit, TextEdit,
    SwitchButton, CheckBox,
    InfoBar, InfoBarPosition,
    MessageBox,
    setTheme, Theme, setThemeColor,
    SubtitleLabel, BodyLabel, CaptionLabel, StrongBodyLabel, TitleLabel,
    DisplayLabel, LargeTitleLabel,
    ScrollArea,
    ListWidget, TableWidget,
    ComboBox,
    FluentIcon,
    ToolButton, TransparentToolButton, PrimaryToolButton,
    Action,
    FluentStyleSheet,
)

from sync_engine import SyncEngine, SyncRecord
from config_manager import ConfigManager
from gui.time_picker import TimeSchedulePicker
from gui.heatmap import HeatmapStatsCard
from gui.styles import Colors, QSS
from gui.progress import SmoothProgressBar


def create_card_content(card: HeaderCardWidget) -> QWidget:
    """
    为 HeaderCardWidget 创建内容容器
    HeaderCardWidget.view 已有 QHBoxLayout，不能直接设置新布局
    需要在 view 内创建容器 widget，然后在这个容器上设置布局
    """
    container = QWidget()
    card.view.layout().addWidget(container)
    return container

logger = logging.getLogger('WebDAVSync')


def get_icon_path() -> str:
    """获取图标路径"""
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    icon_path = os.path.join(base, 'icon.ico')
    if os.path.exists(icon_path):
        return icon_path
    return ""


# ============================================================
# 状态指示器
# ============================================================
class StatusIndicator(QWidget):
    """带圆点的状态指示器"""

    def __init__(self, text: str = "未连接", color: str = Colors.LIGHT_GRAY, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._dot = QLabel("●")
        self._dot.setFixedSize(12, 12)
        self._dot.setStyleSheet(QSS.status_dot(color))
        layout.addWidget(self._dot)

        self._text = BodyLabel(text)
        self._text.setStyleSheet(QSS.status_text())
        layout.addWidget(self._text)

    def set_status(self, text: str, color: str = Colors.LIGHT_GRAY):
        self._dot.setStyleSheet(QSS.status_dot(color))
        self._text.setText(text)


# ============================================================
# 状态卡片
# ============================================================
class StatusCard(SimpleCardWidget):
    """状态展示卡片"""

    def __init__(self, title: str, value: str = "--",
                 color: str = Colors.PRIMARY, parent=None):
        super().__init__(parent)
        self.setBorderRadius(8)
        self.setFixedHeight(100)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(6)

        self._title_label = CaptionLabel(title)
        self._title_label.setStyleSheet(QSS.CARD_TITLE)
        layout.addWidget(self._title_label)

        self._value_label = TitleLabel(value)
        self._value_label.setStyleSheet(QSS.card_value(color))
        layout.addWidget(self._value_label)

        layout.addStretch()

    def update_value(self, value: str, color: Optional[str] = None):
        self._value_label.setText(value)
        if color:
            self._value_label.setStyleSheet(QSS.card_value(color))


# ============================================================
# 同步状态页
# ============================================================
class SyncStatusPage(QWidget):
    """同步状态页面"""

    sync_requested = pyqtSignal()
    monitor_toggle_requested = pyqtSignal()

    def __init__(self, engine: SyncEngine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.config = ConfigManager()
        self._monitoring = False
        self._setup_ui()
        # 加载历史热力图数据
        records = self.config.get_heatmap_records()
        if records:
            self.heatmap_stats.heatmap.load_records(records)
            self.heatmap_stats.update_stats()
        # 加载最后同步时间
        last_sync = self.config.get_last_sync_time()
        if last_sync:
            try:
                dt = datetime.strptime(last_sync, '%Y-%m-%d %H:%M:%S')
                action = self.config.get_last_sync_action()
                self.update_last_sync(dt, action)
            except ValueError:
                pass
        # 加载上次同步文件数量
        last_count = self.config.get_last_sync_file_count()
        if last_count > 0:
            self.update_file_count(last_count)
        # 加载持久化的同步历史记录
        history = self.config.get_sync_history()
        for record in reversed(history):
            self.add_history_record(record)

    def _setup_ui(self):
        # 滚动区域
        scroll = ScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(QSS.SCROLL_AREA)

        container = QWidget()
        self._layout = QVBoxLayout(container)
        self._layout.setContentsMargins(24, 20, 24, 20)
        self._layout.setSpacing(20)

        # ---- 页面标题 ----
        title = TitleLabel("同步状态")
        self._layout.addWidget(title)
        subtitle = CaptionLabel("查看同步状态、管理同步任务和定时计划")
        subtitle.setStyleSheet(QSS.SUBTITLE)
        self._layout.addWidget(subtitle)

        # ---- 状态卡片行（响应式 FlowLayout）----
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(16)

        self.conn_card = StatusCard("连接状态", "未连接", "#EF4444")
        self.monitor_card = StatusCard("监控状态", "已停止", "#9CA3AF")
        self.last_sync_card = StatusCard("最后同步", "从未", "#6B7280")
        self.files_card = StatusCard("上次同步文件", "0", "#0078D4")

        for card in [self.conn_card, self.monitor_card,
                     self.last_sync_card, self.files_card]:
            cards_layout.addWidget(card)

        self._layout.addLayout(cards_layout)

        # ---- 操作区 ----
        action_card = HeaderCardWidget()
        action_card.setTitle("同步操作")
        action_container = create_card_content(action_card)
        action_layout = QVBoxLayout(action_container)
        action_layout.setSpacing(16)

        # 按钮行
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        self.sync_btn = PrimaryPushButton(FluentIcon.SYNC, "立即同步")
        self.sync_btn.setFixedHeight(40)
        self.sync_btn.setMinimumWidth(160)
        self.sync_btn.clicked.connect(self.sync_requested.emit)
        btn_row.addWidget(self.sync_btn)

        self.monitor_btn = PushButton(FluentIcon.STOP_WATCH, "启动监控")
        self.monitor_btn.setFixedHeight(40)
        self.monitor_btn.setMinimumWidth(140)
        self.monitor_btn.clicked.connect(self._toggle_monitor)
        btn_row.addWidget(self.monitor_btn)

        btn_row.addStretch()
        action_layout.addLayout(btn_row)

        # 文件变更时自动同步
        auto_sync_row = QHBoxLayout()
        auto_sync_label = BodyLabel("文件变更时自动同步")
        auto_sync_row.addWidget(auto_sync_label)

        self.auto_sync_switch = SwitchButton()
        self.auto_sync_switch.setChecked(self.config.get('sync_on_change', True))
        self.auto_sync_switch.checkedChanged.connect(
            lambda v: self.config.set('sync_on_change', v)
        )
        auto_sync_row.addWidget(self.auto_sync_switch)

        auto_sync_row.addStretch()
        action_layout.addLayout(auto_sync_row)

        # 变更检测周期
        self._debounce_options = [30, 60, 120, 300, 600, 900, 1800, 3600]
        self._debounce_labels = ["30 秒", "1 分钟", "2 分钟", "5 分钟（默认）",
                                  "10 分钟", "15 分钟", "30 分钟", "1 小时"]

        debounce_row = QHBoxLayout()
        debounce_label = BodyLabel("变更检测周期")
        debounce_row.addWidget(debounce_label)

        self.debounce_combo = ComboBox()
        current_sec = self.config.get_change_debounce_seconds()
        current_idx = 3  # default to 5 分钟
        for i, (label, sec) in enumerate(zip(self._debounce_labels, self._debounce_options)):
            self.debounce_combo.addItem(label)
            if sec == current_sec:
                current_idx = i
        self.debounce_combo.setCurrentIndex(current_idx)
        self.debounce_combo.currentIndexChanged.connect(self._on_debounce_changed)
        debounce_row.addWidget(self.debounce_combo)

        debounce_row.addStretch()
        action_layout.addLayout(debounce_row)

        # 流畅进度条（SmoothProgressBar - 基于 qfluentwidgets + QPropertyAnimation）
        self.smooth_progress = SmoothProgressBar()
        self.smooth_progress.setVisible(False)
        action_layout.addWidget(self.smooth_progress)

        self._layout.addWidget(action_card)

        # ---- 时间计划 ----
        time_card = HeaderCardWidget()
        time_card.setTitle("同步时间计划")
        time_container = create_card_content(time_card)
        time_layout = QVBoxLayout(time_container)

        # 启用定时同步开关
        schedule_switch_row = QHBoxLayout()
        schedule_label = BodyLabel("启用定时同步")
        schedule_switch_row.addWidget(schedule_label)

        self.schedule_switch = SwitchButton()
        self.schedule_switch.setChecked(self.config.is_schedule_enabled())
        self.schedule_switch.checkedChanged.connect(self._on_schedule_toggle)
        schedule_switch_row.addWidget(self.schedule_switch)
        schedule_switch_row.addStretch()
        time_layout.addLayout(schedule_switch_row)

        # 时间选择器（带暗淡效果容器）
        self._time_picker_container = QWidget()
        self._time_picker_container_layout = QVBoxLayout(self._time_picker_container)
        self._time_picker_container_layout.setContentsMargins(0, 0, 0, 0)

        self.time_picker = TimeSchedulePicker()
        # 加载已保存的时间
        saved_times = self.config.get_schedule_times()
        if saved_times:
            self.time_picker.set_times(saved_times)
        self.time_picker.times_changed.connect(self._on_times_changed)
        self._time_picker_container_layout.addWidget(self.time_picker)

        time_layout.addWidget(self._time_picker_container)

        # 初始化视觉状态
        self._update_schedule_picker_state(self.schedule_switch.isChecked())

        self._layout.addWidget(time_card)

        # ---- 数据变更热点图 ----
        self.heatmap_stats = HeatmapStatsCard()
        self.heatmap_stats.heatmap.cell_clicked.connect(self._show_heatmap_detail)
        self._layout.addWidget(self.heatmap_stats)

        # ---- 同步记录 ----
        history_card = HeaderCardWidget()
        history_card.setTitle("同步记录")
        history_container = create_card_content(history_card)
        history_layout = QVBoxLayout(history_container)

        self.history_table = TableWidget()
        self.history_table.setColumnCount(6)
        self.history_table.setHorizontalHeaderLabels([
            "时间", "目录", "类型", "状态", "文件数", "耗时"
        ])
        self.history_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.history_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.history_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.setMinimumHeight(200)
        self.history_table.setAlternatingRowColors(True)
        history_layout.addWidget(self.history_table)

        self._layout.addWidget(history_card)
        self._layout.addStretch()

        scroll.setWidget(container)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)

    def _toggle_monitor(self):
        # 只发出信号，由 MainWindow 处理实际逻辑
        self.monitor_toggle_requested.emit()

    def _on_schedule_toggle(self, checked: bool):
        self.config.set_schedule_enabled(checked)
        self._update_schedule_picker_state(checked)

    def _update_schedule_picker_state(self, enabled: bool):
        """根据定时同步开关状态更新时间选择器的视觉效果"""
        self.time_picker.setEnabled(enabled)
        if not enabled:
            effect = QGraphicsOpacityEffect()
            effect.setOpacity(0.35)
            self._time_picker_container.setGraphicsEffect(effect)
        else:
            self._time_picker_container.setGraphicsEffect(None)

    def _on_times_changed(self, times: list):
        self.config.set_schedule_times(times)

    def _on_debounce_changed(self, idx: int):
        """变更检测周期下拉框变化"""
        seconds = self._debounce_options[idx]
        self.config.set_change_debounce_seconds(seconds)

    def set_monitoring(self, monitoring: bool):
        self._monitoring = monitoring
        if monitoring:
            self.monitor_btn.setText("停止监控")
            self.monitor_card.update_value("监控中", "#10B981")
        else:
            self.monitor_btn.setText("启动监控")
            self.monitor_card.update_value("已停止", "#9CA3AF")

    def update_connection_status(self, connected: bool):
        if connected:
            self.conn_card.update_value("已连接", "#10B981")
        else:
            self.conn_card.update_value("未连接", "#EF4444")

    def update_last_sync(self, dt: Optional[datetime] = None, action: str = ''):
        """更新最后同步时间显示，action 为同步类型标签"""
        action_map = {'manual': '手动', 'scheduled': '定时', 'auto': '自动'}
        action_label = action_map.get(action, '')
        if dt:
            display = dt.strftime('%H:%M:%S')
            if action_label:
                display += f' ({action_label})'
            self.last_sync_card.update_value(display, "#0078D4")
            # 悬停显示完整日期时间
            tooltip = dt.strftime('%Y-%m-%d %H:%M:%S')
            if action_label:
                tooltip += f' [{action_label}]'
            self.last_sync_card._value_label.setToolTip(tooltip)
        else:
            self.last_sync_card.update_value("从未", "#6B7280")
            self.last_sync_card._value_label.setToolTip("")

    def update_file_count(self, count: int):
        self.files_card.update_value(str(count), "#0078D4")

    def show_progress(self, visible: bool = True):
        """显示/隐藏进度条"""
        if visible:
            self.smooth_progress.start_scanning()
        else:
            self.smooth_progress.reset()

    def update_progress(self, percent: int, filename: str):
        """更新进度 - 使用 SmoothProgressBar 丝滑动画"""
        self.smooth_progress.update_progress(percent, filename)

    def hide_progress(self):
        """隐藏进度条"""
        self.smooth_progress.reset()

    def start_scanning(self, dir_name: str):
        """进入扫描阶段"""
        self.smooth_progress.start_scanning(dir_name)

    def finish_scanning(self, dir_name: str, total_files: int):
        """扫描完成，进入上传阶段"""
        self.smooth_progress.start_progress(total_files)

    def set_sync_phase(self, phase: str):
        """设置同步阶段（拷贝/压缩/上传）"""
        self.smooth_progress.set_phase(phase)

    def add_history_record(self, record: dict):
        self.history_table.insertRow(0)
        start_time_str = record.get('start_time', '')
        time_item = QTableWidgetItem(start_time_str)
        time_item.setToolTip(start_time_str)  # 悬停显示完整时间
        self.history_table.setItem(0, 0, time_item)
        self.history_table.setItem(0, 1, QTableWidgetItem(
            os.path.basename(record.get('local_path', ''))
        ))
        action_map = {'manual': '手动', 'scheduled': '定时', 'auto': '自动'}
        self.history_table.setItem(0, 2, QTableWidgetItem(
            action_map.get(record.get('action', ''), record.get('action', ''))
        ))

        status = record.get('status', '')
        status_map = {'success': '成功', 'failed': '失败', 'partial': '部分成功'}
        status_item = QTableWidgetItem(status_map.get(status, status))
        color_map = {'success': '#10B981', 'failed': '#EF4444', 'partial': '#F59E0B'}
        status_item.setForeground(QColor(color_map.get(status, '#6B7280')))
        self.history_table.setItem(0, 3, status_item)

        self.history_table.setItem(0, 4, QTableWidgetItem(
            str(record.get('file_count', 0))
        ))
        duration_str = record.get('duration', '')
        duration_item = QTableWidgetItem(duration_str)
        duration_item.setToolTip(duration_str)  # 悬停显示完整耗时
        self.history_table.setItem(0, 5, duration_item)

    def update_heatmap(self, changes: list[dict]):
        """更新热力图数据"""
        if not changes:
            return
        self.heatmap_stats.add_changes_batch(changes)

    def _show_heatmap_detail(self, cell):
        """点击热力图单元格时弹出详情"""
        from gui.heatmap import HeatmapDetailDialog
        dialog = HeatmapDetailDialog(cell, self.window())
        dialog.exec()


# ============================================================
# WebDAV 设置页
# ============================================================
class WebDAVSettingsPage(QWidget):
    """WebDAV 连接设置页面"""

    connection_tested = pyqtSignal(bool, str)

    def __init__(self, engine: SyncEngine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.config = ConfigManager()
        self._setup_ui()
        self._load_config()

    def _setup_ui(self):
        scroll = ScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(QSS.SCROLL_AREA)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        # 标题
        title = TitleLabel("WebDAV 连接设置")
        layout.addWidget(title)
        subtitle = CaptionLabel("配置您的 WebDAV 服务器连接信息，支持坚果云、Nextcloud 等")
        subtitle.setStyleSheet(QSS.SUBTITLE)
        layout.addWidget(subtitle)

        # ---- 服务器信息表单 ----
        form_card = HeaderCardWidget()
        form_card.setTitle("服务器信息")
        # HeaderCardWidget.view 已有 QHBoxLayout，需在其中放容器再设 QGridLayout
        form_container = QWidget()
        form_layout = QGridLayout(form_container)
        form_layout.setSpacing(16)
        form_layout.setContentsMargins(4, 4, 4, 4)

        # URL
        form_layout.addWidget(StrongBodyLabel("服务器地址"), 0, 0)
        self.url_input = LineEdit()
        self.url_input.setPlaceholderText("https://dav.jianguoyun.com/dav")
        form_layout.addWidget(self.url_input, 0, 1)

        # 用户名
        form_layout.addWidget(StrongBodyLabel("用户名"), 1, 0)
        self.username_input = LineEdit()
        self.username_input.setPlaceholderText("输入用户名或邮箱")
        form_layout.addWidget(self.username_input, 1, 1)

        # 密码
        form_layout.addWidget(StrongBodyLabel("密码"), 2, 0)
        self.password_input = PasswordLineEdit()
        self.password_input.setPlaceholderText("输入密码或应用密钥")
        form_layout.addWidget(self.password_input, 2, 1)

        # 远程路径
        form_layout.addWidget(StrongBodyLabel("远程基础路径"), 3, 0)
        self.remote_path_input = LineEdit()
        self.remote_path_input.setPlaceholderText("/")
        self.remote_path_input.setText("/")
        form_layout.addWidget(self.remote_path_input, 3, 1)

        form_layout.setColumnStretch(1, 1)
        form_card.view.layout().addWidget(form_container)
        layout.addWidget(form_card)

        # ---- 操作按钮 ----
        btn_card = SimpleCardWidget()
        btn_card.setBorderRadius(8)
        btn_layout = QHBoxLayout(btn_card)
        btn_layout.setContentsMargins(20, 12, 20, 12)
        btn_layout.setSpacing(12)

        self.test_btn = PushButton(FluentIcon.LINK, "测试连接")
        self.test_btn.setFixedHeight(38)
        self.test_btn.setMinimumWidth(130)
        self.test_btn.clicked.connect(self._test_connection)
        btn_layout.addWidget(self.test_btn)

        self.save_btn = PrimaryPushButton(FluentIcon.SAVE, "保存配置")
        self.save_btn.setFixedHeight(38)
        self.save_btn.setMinimumWidth(130)
        self.save_btn.clicked.connect(self._save_config)
        btn_layout.addWidget(self.save_btn)

        self.import_btn = PushButton(FluentIcon.DOWNLOAD, "从云端导入")
        self.import_btn.setFixedHeight(38)
        self.import_btn.setMinimumWidth(130)
        self.import_btn.setToolTip("从云端 /WebDAVSyncSettings/config.json 恢复配置")
        self.import_btn.clicked.connect(self._import_from_cloud)
        btn_layout.addWidget(self.import_btn)

        self.upload_cfg_btn = PushButton(FluentIcon.UP, "备份到云端")
        self.upload_cfg_btn.setFixedHeight(38)
        self.upload_cfg_btn.setMinimumWidth(130)
        self.upload_cfg_btn.setToolTip("手动上传当前配置到云端 /WebDAVSyncSettings/")
        self.upload_cfg_btn.clicked.connect(self._upload_config_to_cloud)
        btn_layout.addWidget(self.upload_cfg_btn)

        btn_layout.addStretch()

        self.status_indicator = StatusIndicator("未配置", "#9CA3AF")
        btn_layout.addWidget(self.status_indicator)

        layout.addWidget(btn_card)
        layout.addStretch()

        scroll.setWidget(container)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)

    def _load_config(self):
        webdav_cfg = self.config.get_webdav_config()
        self.url_input.setText(webdav_cfg.get('url', ''))
        self.username_input.setText(webdav_cfg.get('username', ''))
        self.password_input.setText(webdav_cfg.get('password', ''))
        self.remote_path_input.setText(webdav_cfg.get('remote_base_path', '/'))
        if webdav_cfg.get('url'):
            self.status_indicator.set_status("已配置", "#10B981")

    def _get_form_data(self) -> dict:
        return {
            'url': self.url_input.text().strip(),
            'username': self.username_input.text().strip(),
            'password': self.password_input.text().strip(),
            'remote_base_path': self.remote_path_input.text().strip() or '/'
        }

    def _test_connection(self):
        data = self._get_form_data()
        
        # 使用 client 的 validate_config 进行全面验证（只传前3个必要参数）
        from webdav_client import WebDAVClient
        validation_error = WebDAVClient.validate_config(
            data['url'], data['username'], data['password']
        )
        if validation_error:
            InfoBar.error(
                title="输入校验", content=validation_error,
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=4000,
                parent=self.window()
            )
            return

        self.status_indicator.set_status("连接中...", "#F59E0B")
        self.test_btn.setEnabled(False)

        # 先保存配置，再测试连接（避免被重新加载覆盖）
        self.config.set_webdav_config(**data)
        self.engine.reload_webdav_config()
        success, message = self.engine.test_connection()

        self.connection_tested.emit(success, message)

        if success:
            self.status_indicator.set_status("连接成功", "#10B981")
            InfoBar.success(
                title="连接成功", content=message,
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self.window()
            )
        else:
            self.status_indicator.set_status("连接失败", "#EF4444")
            InfoBar.error(
                title="连接失败", content=message,
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=8000,  # 错误提示显示更久
                parent=self.window()
            )
        self.test_btn.setEnabled(True)

    def _save_config(self):
        data = self._get_form_data()
        
        # 使用 client 的 validate_config 进行全面验证（只传前3个必要参数）
        from webdav_client import WebDAVClient
        validation_error = WebDAVClient.validate_config(
            data['url'], data['username'], data['password']
        )
        if validation_error:
            InfoBar.warning(
                title="输入校验", content=validation_error,
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=4000,
                parent=self.window()
            )
            return

        self.config.set_webdav_config(**data)
        self.engine.reload_webdav_config()
        self.status_indicator.set_status("已保存", "#10B981")

        # 构建详细的保存内容提示
        detail_parts = [f"服务器: {data['url']}", f"用户: {data['username']}"]
        if data.get('remote_base_path') and data['remote_base_path'] not in ('/', ''):
            detail_parts.append(f"远程路径: {data['remote_base_path']}")
        InfoBar.success(
            title="WebDAV 配置已保存", content="\n".join(detail_parts),
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP, duration=3000,
            parent=self.window()
        )

    def _import_from_cloud(self):
        """从云端导入配置"""
        webdav_cfg = self.config.get_webdav_config()
        if not webdav_cfg.get('url'):
            InfoBar.warning(
                title="提示", content="请先配置并保存 WebDAV 连接信息",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self.window()
            )
            return

        self.import_btn.setEnabled(False)
        self.import_btn.setText("导入中...")

        self.engine.import_config_from_cloud()

        self.import_btn.setEnabled(True)
        self.import_btn.setText("从云端导入")

    def _upload_config_to_cloud(self):
        """手动上传配置到云端"""
        webdav_cfg = self.config.get_webdav_config()
        if not webdav_cfg.get('url'):
            InfoBar.warning(
                title="提示", content="请先配置并保存 WebDAV 连接信息",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self.window()
            )
            return

        # 收集当前配置摘要
        dirs = self.config.get_watch_dirs()
        enabled_dirs = [d for d in dirs if d.get('enabled', True)]
        times = self.config.get_schedule_times()
        detail = f"监控目录: {len(enabled_dirs)} 个已启用"
        if times:
            detail += f"\n定时同步: {', '.join(times)}"
        detail += "\n云端路径: /WebDAVSyncSettings/config.json"

        ok = self.engine.sync_config_to_cloud()
        if ok:
            InfoBar.success(
                title="备份成功",
                content=detail,
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self.window()
            )
        else:
            InfoBar.error(
                title="备份失败",
                content="无法上传配置到云端，请检查网络和 WebDAV 连接",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=5000,
                parent=self.window()
            )
class WatchDirPage(QWidget):
    """监控目录管理页面"""

    def __init__(self, engine: SyncEngine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.config = ConfigManager()
        self._setup_ui()
        self._refresh_list()

    def _setup_ui(self):
        scroll = ScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(QSS.SCROLL_AREA)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        # 标题
        title = TitleLabel("监控目录")
        layout.addWidget(title)
        subtitle_row = QHBoxLayout()
        subtitle = CaptionLabel("管理需要监控并自动同步到 WebDAV 的本地目录")
        subtitle.setStyleSheet(QSS.SUBTITLE)
        subtitle_row.addWidget(subtitle)
        subtitle_row.addStretch()
        cloud_browse_btn = PushButton("浏览云端")
        cloud_browse_btn.setToolTip("浏览云端目录，选择文件下载到本地")
        cloud_browse_btn.clicked.connect(self._open_cloud_browser)
        subtitle_row.addWidget(cloud_browse_btn)
        layout.addLayout(subtitle_row)

        # ---- 添加目录表单 ----
        add_card = HeaderCardWidget()
        add_card.setTitle("添加监控目录")
        # HeaderCardWidget.view 已有 QHBoxLayout，需在其中放容器再设 QGridLayout
        add_container = QWidget()
        add_layout = QGridLayout(add_container)
        add_layout.setSpacing(12)
        add_layout.setContentsMargins(4, 4, 4, 4)

        add_layout.addWidget(StrongBodyLabel("本地目录"), 0, 0)
        self.local_path_input = LineEdit()
        self.local_path_input.setPlaceholderText("选择或输入本地目录路径")
        add_layout.addWidget(self.local_path_input, 0, 1)

        browse_btn = PushButton("浏览...")
        browse_btn.setFixedWidth(90)
        browse_btn.clicked.connect(self._browse_local)
        add_layout.addWidget(browse_btn, 0, 2)

        add_layout.addWidget(StrongBodyLabel("远程路径"), 1, 0)
        self.remote_path_input = LineEdit()
        self.remote_path_input.setPlaceholderText("/backup/mydocs")
        add_layout.addWidget(self.remote_path_input, 1, 1)

        add_layout.addWidget(StrongBodyLabel("目录名称"), 2, 0)
        self.name_input = LineEdit()
        self.name_input.setPlaceholderText("可选，便于识别")
        add_layout.addWidget(self.name_input, 2, 1)

        add_layout.addWidget(StrongBodyLabel("备注"), 3, 0)
        self.remark_input = LineEdit()
        self.remark_input.setPlaceholderText("可选，项目描述等")
        add_layout.addWidget(self.remark_input, 3, 1)

        self.compress_check = CheckBox("自动压缩上传")
        self.compress_check.setToolTip("同步时将整个目录压缩为 zip 再上传")
        add_layout.addWidget(self.compress_check, 3, 2)

        self._editing_local_path = None  # 编辑模式：非None表示正在编辑
        self.add_btn = PrimaryPushButton(FluentIcon.ADD, "添加目录")
        self.add_btn.setFixedHeight(38)
        self.add_btn.clicked.connect(self._add_or_update_directory)
        add_layout.addWidget(self.add_btn, 4, 1)

        cancel_btn = PushButton("取消编辑")
        cancel_btn.setFixedHeight(38)
        cancel_btn.setVisible(False)
        cancel_btn.clicked.connect(self._cancel_edit)
        add_layout.addWidget(cancel_btn, 4, 2)
        self._cancel_btn = cancel_btn

        add_layout.setColumnStretch(1, 1)
        add_card.view.layout().addWidget(add_container)
        layout.addWidget(add_card)

        # ---- 目录列表 ----
        list_card = HeaderCardWidget()
        list_card.setTitle("已添加的监控目录")
        # 在 view 内放容器再设 QVBoxLayout
        list_container = QWidget()
        list_layout = QVBoxLayout(list_container)

        self.dir_table = TableWidget()
        self.dir_table.setColumnCount(8)
        self.dir_table.setHorizontalHeaderLabels([
            "名称", "本地路径", "远程路径", "模式", "备注", "编辑", "状态", "操作"
        ])
        self.dir_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dir_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.dir_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.dir_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dir_table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dir_table.horizontalHeader().setSectionResizeMode(
            5, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dir_table.horizontalHeader().setSectionResizeMode(
            6, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dir_table.horizontalHeader().setSectionResizeMode(
            7, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dir_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.dir_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.dir_table.verticalHeader().setVisible(False)
        self.dir_table.setMinimumHeight(200)
        self.dir_table.setAlternatingRowColors(True)
        # 右键菜单
        self.dir_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.dir_table.customContextMenuRequested.connect(self._on_dir_context_menu)
        list_layout.addWidget(self.dir_table)

        list_card.view.layout().addWidget(list_container)
        layout.addWidget(list_card)
        layout.addStretch()

        scroll.setWidget(container)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)

    def _browse_local(self):
        dir_path = QFileDialog.getExistingDirectory(self, "选择监控目录")
        if dir_path:
            self.local_path_input.setText(dir_path)
            if not self.name_input.text():
                self.name_input.setText(os.path.basename(dir_path))
            if not self.remote_path_input.text():
                self.remote_path_input.setText(f"/{os.path.basename(dir_path)}")

    def _open_cloud_browser(self):
        """打开云端浏览对话框"""
        import traceback
        try:
            from gui.cloud_browser import CloudBrowserDialog
            from webdav_client import WebDAVClient
            webdav_cfg = self.config.get_webdav_config()
            if not webdav_cfg.get('url'):
                InfoBar.warning(
                    title="提示", content="请先在 WebDAV 设置中配置连接信息",
                    orient=Qt.Orientation.Horizontal, isClosable=True,
                    position=InfoBarPosition.TOP, duration=3000,
                    parent=self.window()
                )
                return
            # 使用独立客户端，从根目录 / 开始浏览（不受 remote_base_path 限制）
            browser_client = WebDAVClient(
                url=webdav_cfg['url'],
                username=webdav_cfg['username'],
                password=webdav_cfg['password'],
                remote_base_path='/'
            )
            dialog = CloudBrowserDialog(browser_client, self.window())
            dialog.exec()
        except Exception as e:
            import logging
            logger = logging.getLogger('WebDAVSync')
            logger.error(f"打开云端浏览失败: {e}\n{traceback.format_exc()}")
            InfoBar.error(
                title="云端浏览失败",
                content=f"错误: {str(e)[:200]}",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=8000,
                parent=self.window()
            )

    def _add_or_update_directory(self):
        local_path = self.local_path_input.text().strip()
        remote_path = self.remote_path_input.text().strip()
        name = self.name_input.text().strip()
        remark = self.remark_input.text().strip()
        is_edit = self._editing_local_path is not None

        # ---- 验证本地路径 ----
        if not local_path:
            InfoBar.warning(title="提示", content="请选择或输入本地目录路径",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000, parent=self.window())
            return
        if not os.path.isdir(local_path):
            InfoBar.error(title="目录不存在",
                content=f"路径 \"{local_path}\" 不存在",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=5000, parent=self.window())
            return
        if not os.access(local_path, os.R_OK):
            InfoBar.error(title="无法读取目录",
                content=f"没有权限读取: {local_path}",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=5000, parent=self.window())
            return
        
        # 检查重复（编辑模式下跳过已编辑的条目）
        existing_dirs = self.config.get_watch_dirs()
        for d in existing_dirs:
            if d['local_path'] == local_path and d['local_path'] != self._editing_local_path:
                InfoBar.warning(title="已存在",
                    content=f"目录 \"{local_path}\" 已在监控列表中",
                    orient=Qt.Orientation.Horizontal, isClosable=True,
                    position=InfoBarPosition.TOP, duration=3000, parent=self.window())
                return

        # ---- 快速扫描（仅添加模式）----
        if not is_edit:
            scan_result = self._quick_scan(local_path)
            if not scan_result['ok']:
                warnings = scan_result['warnings']
                confirm = MessageBox(title="确认添加",
                    content=f"目录 \"{os.path.basename(local_path)}\" 存在以下问题：\n\n" +
                            "\n".join(f"  - {w}" for w in warnings) + "\n\n仍要添加吗？",
                    parent=self.window())
                confirm.yesButton.setText("仍要添加")
                confirm.cancelButton.setText("取消")
                if not confirm.exec():
                    return

        # ---- 处理远程路径 ----
        if not remote_path:
            remote_path = f"/{os.path.basename(local_path)}"
        elif not remote_path.startswith('/'):
            remote_path = '/' + remote_path
        if '\\' in remote_path:
            remote_path = remote_path.replace('\\', '/')
        if not name:
            name = os.path.basename(local_path)

        # ---- 保存 ----
        compress = self.compress_check.isChecked()
        self.config.add_watch_dir(local_path, remote_path, name, compress, remark)
        self._refresh_list()

        # 如果在编辑模式，移除旧条目（如果路径变了）
        if is_edit and self._editing_local_path != local_path:
            self.config.remove_watch_dir(self._editing_local_path)
            self._refresh_list()

        self._reset_form()

        if self.engine.monitor.is_running:
            self.engine.monitor.add_watch(local_path)

        msg = "已更新" if is_edit else "已添加"
        InfoBar.success(title=msg, content=f"监控目录: {name}",
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP, duration=2000, parent=self.window())

    def _start_edit(self, local_path: str):
        """进入编辑模式，加载目录数据到表单"""
        dirs = self.config.get_watch_dirs()
        for d in dirs:
            if d['local_path'] == local_path:
                self.local_path_input.setText(d.get('local_path', ''))
                self.remote_path_input.setText(d.get('remote_path', ''))
                self.name_input.setText(d.get('name', ''))
                self.remark_input.setText(d.get('remark', ''))
                self.compress_check.setChecked(d.get('compress', False))
                break
        self._editing_local_path = local_path
        self.add_btn.setText("保存修改")
        self._cancel_btn.setVisible(True)

    def _cancel_edit(self):
        """取消编辑模式"""
        self._reset_form()

    def _reset_form(self):
        """清空表单"""
        self.local_path_input.clear()
        self.remote_path_input.clear()
        self.name_input.clear()
        self.remark_input.clear()
        self.compress_check.setChecked(False)
        self._editing_local_path = None
        self.add_btn.setText("添加目录")
        self._cancel_btn.setVisible(False)

    @staticmethod
    def _quick_scan(local_path: str) -> dict:
        """
        快速扫描目录，检测潜在问题
        返回: {'ok': bool, 'warnings': [str], 'file_count': int, 'heavy_dirs': [str]}
        """
        warnings = []
        file_count = 0
        heavy_dirs = []
        MAX_SCAN_FILES = 3000  # 扫描上限，避免阻塞
        
        # 已知的大目录特征
        HEAVY_DIR_PATTERNS = {
            'node_modules': 'Node.js 依赖目录（通常有数千个文件，不建议同步）',
            '.git': 'Git 版本库（包含完整历史记录）',
            '__pycache__': 'Python 缓存目录',
            'venv': 'Python 虚拟环境',
            '.venv': 'Python 虚拟环境',
            'env': 'Python 虚拟环境',
            'dist': '构建输出目录',
            'build': '构建输出目录',
            '.next': 'Next.js 构建输出',
            'target': 'Rust 构建输出',
        }
        
        try:
            for root, dirs, files in os.walk(local_path):
                # 检测大目录
                for d in dirs:
                    if d in HEAVY_DIR_PATTERNS:
                        # 统计该大目录下的文件数（粗略）
                        heavy_path = os.path.join(root, d)
                        try:
                            heavy_count = sum(1 for _ in os.walk(heavy_path) 
                                            for f in _[2] if not f.startswith('.'))
                            if heavy_count > 50:
                                heavy_dirs.append({
                                    'name': os.path.relpath(heavy_path, local_path),
                                    'count': heavy_count,
                                    'reason': HEAVY_DIR_PATTERNS[d],
                                })
                        except (PermissionError, OSError):
                            heavy_dirs.append({
                                'name': os.path.relpath(heavy_path, local_path),
                                'count': '?',
                                'reason': HEAVY_DIR_PATTERNS[d] + '（无权限访问）',
                            })
                
                # 统计文件数
                for filename in files:
                    if filename.startswith('.'):
                        continue
                    file_count += 1
                    # 超限时停止
                    if file_count >= MAX_SCAN_FILES:
                        break
                
                if file_count >= MAX_SCAN_FILES:
                    break
        
        except (PermissionError, OSError) as e:
            warnings.append(f"部分子目录无权限访问")
        
        # 生成警告
        if heavy_dirs:
            for hd in heavy_dirs[:3]:  # 最多显示3个
                warnings.append(f"发现 {hd['name']}（{hd['count']} 个文件）— {hd['reason']}")
        
        if file_count >= MAX_SCAN_FILES:
            warnings.append(f"文件数已超过 {MAX_SCAN_FILES} 个（实际可能更多），同步可能非常耗时")
        elif file_count > 500:
            warnings.append(f"检测到约 {file_count} 个文件，同步可能需要较长时间")
        
        return {
            'ok': len(warnings) == 0,
            'warnings': warnings,
            'file_count': file_count,
            'heavy_dirs': heavy_dirs,
        }

    def _toggle_dir(self, row: int):
        local_path = self.dir_table.item(row, 1).text()
        dirs = self.config.get_watch_dirs()
        new_state = None
        for d in dirs:
            if d['local_path'] == local_path:
                new_state = not d.get('enabled', True)
                self.config.toggle_watch_dir(local_path, new_state)
                break
        
        self._refresh_list()
        
        # 如果监控正在运行，更新实际监控状态
        if self.engine.monitor.is_running:
            if new_state is False:
                # 禁用目录，移除监控
                self.engine.monitor.remove_watch(local_path)
            elif new_state is True:
                # 启用目录，添加监控
                if os.path.isdir(local_path):
                    self.engine.monitor.add_watch(local_path)

    def _remove_dir(self, row: int):
        local_path = self.dir_table.item(row, 1).text()
        self.config.remove_watch_dir(local_path)
        self.engine.monitor.remove_watch(local_path)
        self._refresh_list()
        InfoBar.info(
            title="已删除", content="监控目录已移除",
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP, duration=2000,
            parent=self.window()
        )

    def _on_dir_context_menu(self, pos):
        """右键菜单：复制配置的各路径/名称/备注"""
        row = self.dir_table.rowAt(pos.y())
        if row < 0:
            return

        name = self.dir_table.item(row, 0).text() if self.dir_table.item(row, 0) else ""
        local = self.dir_table.item(row, 1).text() if self.dir_table.item(row, 1) else ""
        remote = self.dir_table.item(row, 2).text() if self.dir_table.item(row, 2) else ""
        remark_item = self.dir_table.item(row, 4)
        remark = ""
        if remark_item:
            remark = remark_item.toolTip() or remark_item.text()

        menu = QMenu(self)
        title = menu.addAction(f"📁 {name}" if name else "📁 监控目录")
        title.setEnabled(False)
        menu.addSeparator()

        copy_name = menu.addAction("📋 复制名称")
        copy_name.triggered.connect(lambda _checked, v=name: QApplication.clipboard().setText(v))

        copy_local = menu.addAction("📋 复制本地路径")
        copy_local.triggered.connect(lambda _checked, v=local: QApplication.clipboard().setText(v))

        copy_remote = menu.addAction("📋 复制远程路径")
        copy_remote.triggered.connect(lambda _checked, v=remote: QApplication.clipboard().setText(v))

        if remark:
            copy_remark = menu.addAction("📋 复制备注")
            copy_remark.triggered.connect(lambda _checked, v=remark: QApplication.clipboard().setText(v))

        menu.exec(self.dir_table.viewport().mapToGlobal(pos))

    def _refresh_list(self):
        dirs = self.config.get_watch_dirs()
        self.dir_table.setRowCount(len(dirs))
        for i, d in enumerate(dirs):
            self.dir_table.setItem(i, 0, QTableWidgetItem(d.get('name', '')))
            self.dir_table.setItem(i, 1, QTableWidgetItem(d.get('local_path', '')))
            self.dir_table.setItem(i, 2, QTableWidgetItem(d.get('remote_path', '')))

            # 模式列
            compress = d.get('compress', False)
            mode_item = QTableWidgetItem("压缩" if compress else "普通")
            mode_item.setForeground(QColor("#F59E0B" if compress else "#6B7280"))
            self.dir_table.setItem(i, 3, mode_item)

            # 备注列（截断 + 悬停显示完整）
            remark = d.get('remark', '')
            remark_display = (remark[:15] + '…') if len(remark) > 15 else remark
            remark_item = QTableWidgetItem(remark_display)
            if remark:
                remark_item.setToolTip(remark)
                remark_item.setForeground(QColor("#6B7280"))
            self.dir_table.setItem(i, 4, remark_item)

            # 编辑按钮
            edit_btn = TransparentToolButton(FluentIcon.EDIT)
            edit_btn.setFixedSize(28, 28)
            edit_btn.setToolTip("编辑此目录")
            local_path = d['local_path']  # capture
            edit_btn.clicked.connect(lambda _, lp=local_path: self._start_edit(lp))
            self.dir_table.setCellWidget(i, 5, edit_btn)

            # 状态
            enabled = d.get('enabled', True)
            status_item = QTableWidgetItem("已启用" if enabled else "已禁用")
            status_item.setForeground(QColor("#10B981" if enabled else "#9CA3AF"))
            self.dir_table.setItem(i, 6, status_item)

            # 操作按钮组
            btn_widget = QWidget()
            btn_layout = QHBoxLayout(btn_widget)
            btn_layout.setContentsMargins(4, 2, 4, 2)
            btn_layout.setSpacing(4)

            toggle_btn = TransparentToolButton(FluentIcon.POWER_BUTTON)
            toggle_btn.setFixedSize(32, 32)
            toggle_btn.setToolTip("启用/禁用")
            toggle_btn.clicked.connect(lambda _, r=i: self._toggle_dir(r))
            btn_layout.addWidget(toggle_btn)

            del_btn = TransparentToolButton(FluentIcon.DELETE)
            del_btn.setFixedSize(32, 32)
            del_btn.setToolTip("删除")
            del_btn.clicked.connect(lambda _, r=i: self._remove_dir(r))
            btn_layout.addWidget(del_btn)

            self.dir_table.setCellWidget(i, 7, btn_widget)


# ============================================================
# 日志页
# ============================================================
class LogPage(QWidget):
    """运行日志页面"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()
        self._load_persisted_log()

    @staticmethod
    def _get_persist_path() -> str:
        """获取日志持久化文件路径"""
        from config_manager import get_app_dir
        return os.path.join(get_app_dir(), 'gui_log_persist.txt')

    def _load_persisted_log(self):
        """启动时加载持久化的日志内容（仅加载最近 1 年）"""
        try:
            from datetime import timedelta
            path = self._get_persist_path()
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    content = f.read()
                if content:
                    import logging
                    logger = logging.getLogger('WebDAVSync')
                    logger.info("加载持久化日志...")
                    cutoff = (datetime.now() - timedelta(days=365)).strftime('%Y-%m-%d')
                    for line in content.split('\n'):
                        stripped = line.strip()
                        if not stripped:
                            continue
                        # 检查是否有日期前缀 [YYYY-MM-DD HH:MM:SS]
                        has_date = (len(stripped) > 12 and
                                    stripped.startswith('[') and
                                    stripped[5] == '-' and stripped[8] == '-')
                        if has_date:
                            date_part = stripped[1:11]  # YYYY-MM-DD
                            if date_part < cutoff:
                                continue  # 超过 1 年，跳过
                            # 保留完整时间用于显示 [YYYY-MM-DD HH:MM:SS] ...
                            display = stripped
                        else:
                            # 无日期前缀的旧格式，保留显示
                            display = stripped
                        # 检测日志级别
                        level = 'info'
                        upper = display.upper()
                        if 'ERROR' in upper or '失败' in display or '错误' in display:
                            level = 'error'
                        elif 'WARNING' in upper or '警告' in display:
                            level = 'warning'
                        elif '成功' in display or '完成' in display or 'SUCCESS' in upper:
                            level = 'success'
                        self._append_html(display, level)
        except Exception:
            pass

    def _save_persisted_log(self):
        """保存日志到持久化文件（仅保留最近 1 年 + 最近 2000 行）"""
        try:
            from datetime import timedelta
            path = self._get_persist_path()
            today = datetime.now().strftime('%Y-%m-%d')
            cutoff = (datetime.now() - timedelta(days=365)).strftime('%Y-%m-%d')

            lines = []
            for line in self.log_text.toPlainText().split('\n'):
                stripped = line.strip()
                if not stripped:
                    continue
                # 检查是否已有日期前缀
                has_date = (len(stripped) > 12 and
                            stripped.startswith('[') and
                            stripped[5] == '-' and stripped[8] == '-')
                if has_date:
                    date_part = stripped[1:11]
                    if date_part >= cutoff:
                        lines.append(stripped)
                else:
                    # 无日期前缀，追加今天的日期
                    lines.append(f'[{today}] {stripped}')

            # 只保留最近 2000 行
            lines = lines[-2000:]

            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines))
        except Exception:
            pass

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        # 标题和按钮
        header = QHBoxLayout()
        title = TitleLabel("运行日志")
        header.addWidget(title)
        header.addStretch()

        clear_btn = PushButton(FluentIcon.DELETE, "清空")
        clear_btn.setFixedHeight(34)
        clear_btn.clicked.connect(self._clear_log)
        header.addWidget(clear_btn)

        export_btn = PushButton(FluentIcon.SAVE, "导出")
        export_btn.setFixedHeight(34)
        export_btn.clicked.connect(self._export_log)
        header.addWidget(export_btn)

        layout.addLayout(header)

        # 日志区域
        self.log_text = TextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setLineWrapMode(TextEdit.LineWrapMode.NoWrap)
        self.log_text.setFont(QFont("Cascadia Code", 11))
        layout.addWidget(self.log_text)

    def append_log(self, message: str, level: str = "info"):
        timestamp = datetime.now().strftime('%H:%M:%S')
        colors = {
            'info': '#374151',
            'success': '#10B981',
            'warning': '#F59E0B',
            'error': '#EF4444',
            'debug': '#9CA3AF'
        }
        color = colors.get(level, '#374151')
        html = f'<span style="color:#9CA3AF;">[{timestamp}]</span> '
        html += f'<span style="color:{color};">{message}</span>'
        self._append_html(message, level, timestamp)
        scrollbar = self.log_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        # 自动持久化（每 10 条保存一次以提高性能）
        if not hasattr(self, '_log_count'):
            self._log_count = 0
        self._log_count += 1
        if self._log_count % 10 == 0:
            self._save_persisted_log()

    def _append_html(self, message: str, level: str = "info", timestamp: str = None):
        """内部方法：添加 HTML 格式的日志行（供持久化加载使用）"""
        if timestamp is None:
            timestamp = datetime.now().strftime('%H:%M:%S')
        colors = {
            'info': '#374151',
            'success': '#10B981',
            'warning': '#F59E0B',
            'error': '#EF4444',
            'debug': '#9CA3AF'
        }
        color = colors.get(level, '#374151')
        html = f'<span style="color:#9CA3AF;">[{timestamp}]</span> '
        html += f'<span style="color:{color};">{message}</span>'
        self.log_text.append(html)
        scrollbar = self.log_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _clear_log(self):
        self.log_text.clear()
        self._save_persisted_log()  # 同步清空持久化文件
        InfoBar.info(
            title="已清空", content="日志已清空",
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP, duration=1500,
            parent=self.window()
        )

    def _export_log(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self, "导出日志",
            f"sync_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
            "文本文件 (*.txt)"
        )
        if filepath:
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(self.log_text.toPlainText())
            InfoBar.success(
                title="导出成功", content=f"已保存到: {filepath}",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self.window()
            )


# ============================================================
# 主窗口
# ============================================================
class MainWindow(FluentWindow):
    """主窗口 - 基于 FluentWindow"""

    def __init__(self):
        super().__init__()
        self.engine = SyncEngine(self)
        self.config = ConfigManager()

        self._setup_window()
        self._setup_pages()
        self._setup_tray()
        self._connect_signals()
        self._setup_scheduler()
        
        # 启动 1 秒后自动测试连接
        QTimer.singleShot(1000, self._auto_test_connection)
        
        # 启动时恢复监控状态（如果上次是开启的）
        if self.config.is_monitoring_enabled():
            QTimer.singleShot(1500, self._auto_start_monitoring)

        # 启动时从云端拉取配置（延迟 3s，等 WebDAV 连接测试完成）
        QTimer.singleShot(3000, self._pull_config_on_startup)

    def _setup_window(self):
        self.setWindowTitle("WebDAV Sync")
        self.setMinimumSize(960, 680)
        self.resize(1100, 760)

        icon_path = get_icon_path()
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))

        # 导航栏宽度
        self.navigationInterface.setMinimumWidth(200)
        
        # 窗口居中显示
        self._center_window()
    
    def _center_window(self):
        """将窗口居中显示在当前屏幕"""
        # 获取当前屏幕（支持多显示器）
        screen = QApplication.screenAt(self.geometry().center())
        if not screen:
            screen = QApplication.primaryScreen()
        
        if screen:
            # 获取屏幕几何信息
            screen_geometry = screen.availableGeometry()
            
            # 计算居中位置
            x = (screen_geometry.width() - self.width()) // 2 + screen_geometry.x()
            y = (screen_geometry.height() - self.height()) // 2 + screen_geometry.y()
            
            # 移动窗口
            self.move(x, y)

    def _setup_pages(self):
        # 创建页面
        self.sync_page = SyncStatusPage(self.engine)
        self.sync_page.setObjectName("sync_page")
        
        self.webdav_page = WebDAVSettingsPage(self.engine)
        self.webdav_page.setObjectName("webdav_page")
        
        self.watch_page = WatchDirPage(self.engine)
        self.watch_page.setObjectName("watch_page")
        
        self.log_page = LogPage()
        self.log_page.setObjectName("log_page")

        # 添加到导航（侧边栏）
        self.addSubInterface(
            self.sync_page, FluentIcon.SYNC, "同步状态"
        )
        self.addSubInterface(
            self.webdav_page, FluentIcon.CLOUD, "WebDAV 设置"
        )
        self.addSubInterface(
            self.watch_page, FluentIcon.FOLDER, "监控目录"
        )

        # 日志页放在底部
        self.addSubInterface(
            self.log_page, FluentIcon.INFO, "运行日志",
            position=NavigationItemPosition.BOTTOM
        )

        # 默认显示同步状态页
        self.switchTo(self.sync_page)

    def _setup_tray(self):
        self.tray_icon = QSystemTrayIcon(self)
        icon_path = get_icon_path()
        if icon_path and os.path.exists(icon_path):
            self.tray_icon.setIcon(QIcon(icon_path))
        else:
            pixmap = self._create_default_icon()
            self.tray_icon.setIcon(QIcon(pixmap))

        self.tray_icon.setToolTip("WebDAV Sync")

        tray_menu = QMenu()
        show_action = QAction("显示主窗口", self)
        show_action.triggered.connect(self.show_and_activate)
        tray_menu.addAction(show_action)

        sync_action = QAction("立即同步", self)
        sync_action.triggered.connect(lambda: self._do_sync('manual'))
        tray_menu.addAction(sync_action)

        tray_menu.addSeparator()

        quit_action = QAction("退出", self)
        quit_action.triggered.connect(self._quit_app)
        tray_menu.addAction(quit_action)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _connect_signals(self):
        self.engine.sync_started.connect(self._on_sync_started)
        self.engine.sync_progress.connect(self._on_sync_progress)
        self.engine.sync_progress_percent.connect(self._on_sync_progress_percent)
        self.engine.sync_scanning.connect(self._on_sync_scanning)
        self.engine.sync_scanning_finished.connect(self._on_sync_scanning_finished)
        self.engine.sync_phase.connect(self._on_sync_phase)
        self.engine.sync_completed.connect(self._on_sync_completed)
        self.engine.sync_error.connect(self._on_sync_error)
        self.engine.config_imported.connect(self._on_config_imported)
        self.webdav_page.connection_tested.connect(self._on_connection_tested)

        self.sync_page.sync_requested.connect(lambda: self._do_sync('manual'))
        self.sync_page.monitor_toggle_requested.connect(self._toggle_monitor)

    def _setup_scheduler(self):
        self._scheduler_timer = QTimer(self)
        self._scheduler_timer.timeout.connect(self._check_schedule)
        self._scheduler_timer.start(60000)

    def _check_schedule(self):
        if not self.config.is_schedule_enabled():
            return
        now = datetime.now()
        current_time = now.strftime('%H:%M')
        schedule_times = self.config.get_schedule_times()
        if current_time in schedule_times:
            self.log_page.append_log(
                f"定时同步触发 ({current_time})", "info"
            )
            self._do_sync('scheduled')

    def _do_sync(self, action: str):
        self.engine.sync_now(action=action)

    def _toggle_monitor(self):
        """切换监控状态"""
        # 基于引擎的实际状态来判断，而不是UI状态
        current_state = self.engine.monitor.is_running
        
        if current_state:
            # 当前正在监控，需要停止
            self.engine.stop_monitoring()
            self.sync_page.set_monitoring(False)
            self.config.set_monitoring_enabled(False)
            self.log_page.append_log("文件监控已停止", "info")
        else:
            # 当前未监控，需要启动
            self.engine.start_monitoring()
            self.sync_page.set_monitoring(True)
            self.config.set_monitoring_enabled(True)
            self.log_page.append_log("文件监控已启动", "success")

    def _on_sync_started(self, message: str):
        self.log_page.append_log(message, "info")
        self.sync_page.sync_btn.setEnabled(False)
        self.sync_page.show_progress(True)

    def _on_sync_scanning(self, dir_name: str, scanned: int):
        """扫描目录进度"""
        self.sync_page.start_scanning(dir_name)
        self.log_page.append_log(f"扫描目录: {dir_name}", "debug")

    def _on_sync_scanning_finished(self, dir_name: str, total_files: int):
        """扫描完成，进入上传阶段"""
        self.sync_page.finish_scanning(dir_name, total_files)
        self.log_page.append_log(
            f"扫描完成: {dir_name} (共 {total_files} 个文件)", "info"
        )

    def _on_sync_phase(self, phase: str):
        """同步阶段切换（压缩模式）"""
        self.sync_page.set_sync_phase(phase)
        self.log_page.append_log(f"进入阶段: {phase}", "debug")

    def _auto_test_connection(self):
        """启动时自动测试 WebDAV 连接"""
        cfg = self.config.get_webdav_config()
        if cfg.get('url') and cfg.get('username'):
            self.webdav_page._test_connection()

    def _auto_start_monitoring(self):
        """启动时自动恢复文件监控"""
        self.engine.start_monitoring()
        self.sync_page.set_monitoring(True)
        self.log_page.append_log("文件监控已自动恢复", "info")

    def _on_sync_progress(self, message: str):
        self.log_page.append_log(message, "debug")

    def _on_sync_progress_percent(self, percent: int, filename: str):
        """更新同步进度"""
        self.sync_page.update_progress(percent, filename)

    def _on_sync_completed(self, record: SyncRecord):
        self.sync_page.add_history_record(record.to_dict())
        self.sync_page.update_last_sync(record.end_time, record.action)
        self.sync_page.sync_btn.setEnabled(True)

        action_labels = {'manual': '手动', 'scheduled': '定时', 'auto': '自动'}
        action_label = action_labels.get(record.action, record.action)

        # 手动/定时同步：所有文件均未变更时给出提示
        if record.action in ('manual', 'scheduled') and \
           record.unchanged_count > 0 and record.file_count == 0 and \
           record.status == 'success':
            self.sync_page.update_file_count(self.config.get_last_sync_file_count())
            dir_name = record.dir_name or os.path.basename(record.local_path)
            self.log_page.append_log(
                f"[{action_label}] ✅ {dir_name}: 没有需要更新的内容，{record.unchanged_count}个文件已是最新",
                "success"
            )
            InfoBar.info(
                title=f"无需更新 — {dir_name}",
                content=f"所有文件已是最新（{record.unchanged_count}个文件未变更）",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self
            )
            QTimer.singleShot(2000, self.sync_page.hide_progress)
            return

        self.sync_page.update_file_count(self.config.get_last_sync_file_count())

        # 更新热力图数据（手动 + 定时同步）
        if record.action in ('manual', 'scheduled') and record.end_time and record.file_count > 0:
            dir_name = record.dir_name or os.path.basename(record.local_path)
            changes = [{
                "directory": dir_name,
                "time": record.end_time,
                "count": record.file_count,
                "action": record.action
            }]
            self.sync_page.update_heatmap(changes)

        if record.status == 'success':
            dir_name = record.dir_name or os.path.basename(record.local_path)
            self.log_page.append_log(
                f"[{action_label}] {dir_name}: 同步完成 {record.file_count}个文件, 耗时{record.duration:.1f}秒",
                "success"
            )
            InfoBar.success(
                title=f"同步完成 — {dir_name}",
                content=f"{record.file_count} 个文件已同步",
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self
            )
            # 2秒后自动隐藏进度条（完成动画播放完后）
            QTimer.singleShot(2500, self.sync_page.hide_progress)
        else:
            self.log_page.append_log(
                f"[{action_label}] 同步部分完成: {record.file_count}个文件, {len(record.errors)}个错误",
                "warning"
            )
            self.sync_page.smooth_progress.set_error(
                f"{len(record.errors)} 个文件上传失败"
            )
            QTimer.singleShot(4000, self.sync_page.hide_progress)

    def _on_sync_error(self, message: str):
        self.log_page.append_log(message, "error")
        self.sync_page.sync_btn.setEnabled(True)
        self.sync_page.smooth_progress.set_error(message)
        InfoBar.error(
            title="同步失败", content=message,
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP, duration=5000,
            parent=self
        )
        QTimer.singleShot(4000, self.sync_page.hide_progress)

    def _on_connection_tested(self, success: bool, message: str):
        level = "success" if success else "error"
        self.log_page.append_log(f"连接测试: {message}", level)
        self.sync_page.update_connection_status(success)

    def _on_config_imported(self, success: bool, message: str):
        """配置导入结果处理"""
        if success:
            # 刷新所有页面的 UI
            self.webdav_page._load_config()
            self.watch_page._refresh_list()
            self.log_page.append_log(f"配置导入: {message}", "success")

            # 收集导入后的配置摘要
            dirs = self.config.get_watch_dirs()
            enabled_dirs = [d for d in dirs if d.get('enabled', True)]
            times = self.config.get_schedule_times()
            detail_parts = [f"监控目录: {len(enabled_dirs)} 个已启用"]
            if times:
                detail_parts.append(f"定时同步: {', '.join(times)}")
            detail_parts.append(message)

            InfoBar.success(
                title="配置导入成功",
                content="\n".join(detail_parts),
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=self
            )
        else:
            self.log_page.append_log(f"配置导入失败: {message}", "warning")
            InfoBar.warning(
                title="导入失败", content=message,
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=4000,
                parent=self
            )

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible():
                self.hide()
            else:
                self.show_and_activate()

    def show_and_activate(self):
        self.show()
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _quit_app(self):
        """退出应用"""
        # 停止监控
        self.engine.stop_monitoring()
        
        # 持久化日志
        try:
            self.log_page._save_persisted_log()
        except Exception:
            pass

        # 退出前上传配置到云端
        self.engine.sync_config_to_cloud()
        
        # 如果正在同步，等待同步完成（最多等待5秒）
        if self.engine.is_syncing():
            from PyQt6.QtWidgets import QMessageBox
            reply = QMessageBox.question(
                self, "确认退出",
                "正在同步中，确定要退出吗？\n未完成的同步任务可能会丢失。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.No:
                return
        
        # 隐藏托盘图标
        self.tray_icon.hide()
        
        # 退出应用
        QApplication.quit()

    def closeEvent(self, event):
        if self.tray_icon.isVisible():
            self.hide()
            self.tray_icon.showMessage(
                "WebDAV Sync",
                "程序已最小化到系统托盘",
                QSystemTrayIcon.MessageIcon.Information,
                2000
            )
            event.ignore()
        else:
            self._quit_app()
            event.accept()

    def _pull_config_on_startup(self):
        """启动时从云端静默拉取配置"""
        ok = self.engine.pull_config_from_cloud()
        if ok:
            self.watch_page._refresh_list()

    @staticmethod
    def _create_default_icon() -> QPixmap:
        """创建默认图标（蓝色圆形 + 白色云朵）"""
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 蓝色圆形背景
        painter.setBrush(QColor("#0078D4"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(2, 2, 60, 60)

        # 白色云朵
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(16, 28, 20, 16)
        painter.drawEllipse(24, 20, 22, 18)
        painter.drawEllipse(32, 28, 18, 14)
        painter.drawRect(18, 34, 30, 10)

        # 向上箭头
        painter.setPen(QColor("#0078D4"))
        painter.setBrush(QColor("#0078D4"))
        from PyQt6.QtCore import QPoint
        from PyQt6.QtGui import QPolygon
        arrow = QPolygon([
            QPoint(33, 22), QPoint(38, 28), QPoint(35, 28),
            QPoint(35, 36), QPoint(31, 36), QPoint(31, 28),
            QPoint(28, 28)
        ])
        painter.drawPolygon(arrow)

        painter.end()
        return pixmap
