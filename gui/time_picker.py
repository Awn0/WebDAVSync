"""
时间选择器组件
使用 qfluentwidgets 的 TimePicker 实现标准时间选择
≤3个直接展开，>3个出现滚动条
"""
from PyQt6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QScrollArea
from PyQt6.QtCore import Qt, pyqtSignal, QTime
from qfluentwidgets import (
    TimePicker, PrimaryPushButton, TransparentToolButton,
    FluentIcon, BodyLabel, CardWidget, CaptionLabel
)
from gui.styles import Colors, QSS

MAX_VISIBLE = 3  # 超过此数量显示滚动条
ITEM_HEIGHT = 56  # 每个时间卡片的高度（含间距）


class TimeSchedulePicker(QWidget):
    """多个时间点选择器"""

    times_changed = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pickers: list[TimePicker] = []
        self._cards: list[CardWidget] = []
        self._setup_ui()
        self._add_picker("13:00")
        self._add_picker("19:00")

    def _setup_ui(self):
        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(0, 0, 0, 0)
        self._main_layout.setSpacing(8)

        # 滚动区域（动态显示/隐藏）
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(QSS.SCROLL_AREA)
        self._scroll.setVisible(False)

        self._scroll_container = QWidget()
        self._scroll_layout = QVBoxLayout(self._scroll_container)
        self._scroll_layout.setContentsMargins(0, 0, 0, 0)
        self._scroll_layout.setSpacing(8)
        self._scroll_layout.addStretch()

        self._scroll.setWidget(self._scroll_container)
        self._main_layout.addWidget(self._scroll)

        # 直接显示容器（≤3 个时使用，无滚动）
        self._flat_container = QWidget()
        self._flat_layout = QVBoxLayout(self._flat_container)
        self._flat_layout.setContentsMargins(0, 0, 0, 0)
        self._flat_layout.setSpacing(8)
        self._main_layout.addWidget(self._flat_container)

        # 操作按钮
        btn_layout = QHBoxLayout()

        self._add_btn = PrimaryPushButton("添加时间点")
        self._add_btn.setFixedWidth(140)
        self._add_btn.clicked.connect(lambda: self._add_picker("12:00"))
        btn_layout.addWidget(self._add_btn)

        btn_layout.addStretch()
        btn_layout.addWidget(CaptionLabel("每个时间点将在对应时刻自动触发同步"))
        self._main_layout.addLayout(btn_layout)

    def _add_picker(self, default_time: str = "12:00"):
        card = CardWidget()
        card.setFixedHeight(ITEM_HEIGHT - 8)
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(16, 0, 16, 0)
        card_layout.setSpacing(12)

        # 序号 / 时间
        idx = len(self._pickers) + 1
        label = BodyLabel(f"时间 {idx}")
        label.setFixedWidth(60)
        label.setStyleSheet(QSS.CARD_TITLE)
        card_layout.addWidget(label)

        picker = TimePicker()
        picker.setSecondVisible(False)
        parts = default_time.split(':')
        if len(parts) >= 2:
            picker.setTime(QTime(int(parts[0]), int(parts[1]), 0))
        picker.timeChanged.connect(lambda _: self._emit_times())
        card_layout.addWidget(picker)

        del_btn = TransparentToolButton(FluentIcon.DELETE)
        del_btn.setFixedSize(36, 36)
        del_btn.setToolTip("删除此时间点")
        idx_capture = len(self._pickers)  # 捕获索引
        del_btn.clicked.connect(lambda _: self._remove_picker(idx_capture))
        card_layout.addWidget(del_btn)

        self._pickers.append(picker)
        self._cards.append(card)

        # 添加到当前活动的容器
        self._rebuild_ui()

    def _remove_picker(self, index: int):
        if len(self._pickers) <= 1:
            return

        # 移除对应项
        picker = self._pickers.pop(index)
        card = self._cards.pop(index)

        # 从布局中移除并删除
        card.setParent(None)
        card.deleteLater()

        self._rebuild_ui()
        self._emit_times()

    def _rebuild_ui(self):
        """根据当前数量重建 UI（≤3 展开，>3 滚动）"""
        count = len(self._pickers)

        if count <= MAX_VISIBLE:
            # 直接展开模式
            self._scroll.setVisible(False)
            self._flat_container.setVisible(True)

            # 清空并重建 flat 布局
            while self._flat_layout.count():
                item = self._flat_layout.takeAt(0)
                if item.widget():
                    item.widget().setParent(None)

            for i, card in enumerate(self._cards):
                # 更新序号
                label = card.findChild(BodyLabel)
                if label:
                    label.setText(f"时间 {i + 1}")
                self._flat_layout.addWidget(card)
        else:
            # 滚动模式
            self._flat_container.setVisible(False)
            self._scroll.setVisible(True)
            max_h = MAX_VISIBLE * (ITEM_HEIGHT + self._scroll_layout.spacing())
            self._scroll.setMaximumHeight(max_h)

            # 清空并重建 scroll 布局
            self._scroll_layout.takeAt(self._scroll_layout.count() - 1)  # 移除原有 stretch
            while self._scroll_layout.count():
                item = self._scroll_layout.takeAt(0)
                if item.widget():
                    item.widget().setParent(None)

            for i, card in enumerate(self._cards):
                label = card.findChild(BodyLabel)
                if label:
                    label.setText(f"时间 {i + 1}")
                self._scroll_layout.addWidget(card)

            self._scroll_layout.addStretch()

    def _emit_times(self):
        self.times_changed.emit(self.get_times())

    def get_times(self) -> list:
        times = []
        for picker in self._pickers:
            t = picker.time
            times.append(f"{t.hour():02d}:{t.minute():02d}")
        return times

    def set_times(self, times: list):
        # 清除
        for card in self._cards:
            card.setParent(None)
            card.deleteLater()
        self._pickers.clear()
        self._cards.clear()

        for t in times:
            self._add_picker(t)
