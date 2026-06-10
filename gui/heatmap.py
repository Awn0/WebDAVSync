"""
数据变更热点图组件
类似 GitHub 贡献图的日历热力图，悬停显示日期、变更目录和详细信息
"""
from datetime import datetime, timedelta
from collections import defaultdict

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QToolTip,
    QDialog, QTreeWidget, QTreeWidgetItem, QDialogButtonBox,
    QHeaderView
)
from PyQt6.QtCore import Qt, QRectF, QSize, pyqtSignal
from PyQt6.QtGui import (
    QPainter, QColor, QFont, QPen, QBrush,
    QLinearGradient, QPaintEvent, QMouseEvent, QHelpEvent
)

from qfluentwidgets import CaptionLabel, BodyLabel, StrongBodyLabel
from qfluentwidgets import PushButton, TransparentToolButton, FluentIcon as FI
from gui.styles import Colors, QSS


class ChangeRecord:
    """变更记录"""
    def __init__(self, time: datetime, directory: str, count: int = 1, action: str = 'manual'):
        self.time = time
        self.directory = directory
        self.count = count
        self.action = action  # 'manual' | 'scheduled' | 'auto'


class HeatmapCell:
    """热力图单元格数据"""
    def __init__(self, date: datetime):
        self.date = date
        self.total_count = 0
        self.changes: list[ChangeRecord] = []  # 当天的所有变更记录
        self.rect = QRectF()  # 绘制后设置


class CalendarHeatmap(QWidget):
    """
    日历热力图组件：26 周视图，支持翻页查看历史
    """

    CELL_SIZE = 14; CELL_GAP = 3; HEADER_HEIGHT = 32  # 加高给年份行
    WEEKDAY_LABEL_WIDTH = 28; LEFT_MARGIN = 4; TOP_MARGIN = 4
    WEEKS = 26  # 每页显示26周

    cell_clicked = pyqtSignal(object)  # 发射 HeatmapCell

    COLORS = [
        "#EBEDF0", "#9BE9A8", "#40C463", "#30A14E", "#216E39"
    ]
    WEEKDAY_LABELS = ["一", "三", "五"]
    MONTH_LABELS = ["1月","2月","3月","4月","5月","6月","7月","8月","9月","10月","11月","12月"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cells: list[list[HeatmapCell]] = []
        self._hovered_cell: HeatmapCell | None = None
        self._week_offset = 0  # 0=当前周, 26=往前26周, 52=往前52周...
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._all_records: list[dict] = []
        self._build_size()
        self._build_grid()

    def _build_size(self):
        total_w = (self.LEFT_MARGIN + self.WEEKDAY_LABEL_WIDTH
                   + self.WEEKS * (self.CELL_SIZE + self.CELL_GAP))
        total_h = (self.TOP_MARGIN + self.HEADER_HEIGHT
                   + 7 * (self.CELL_SIZE + self.CELL_GAP) + 24)
        self.setMinimumSize(int(total_w), int(total_h))
        self.setMaximumHeight(int(total_h))

    def _build_grid(self):
        """构建日期网格 并应用已有数据"""
        self._cells = []
        today = datetime.now().date()
        days_since_sunday = (today.weekday() + 1) % 7
        current_sunday = today - timedelta(days=days_since_sunday)
        start_date = current_sunday - timedelta(weeks=self.WEEKS - 1 + self._week_offset)
        for week in range(self.WEEKS):
            week_cells = []
            for day in range(7):
                d = start_date + timedelta(weeks=week, days=day)
                week_cells.append(HeatmapCell(datetime(d.year, d.month, d.day)))
            self._cells.append(week_cells)
        self._apply_records()
        # 计算显示的年份范围
        end_date = start_date + timedelta(weeks=self.WEEKS, days=6)
        self._display_year = f"{start_date.year}" if start_date.year == end_date.year else f"{start_date.year}-{end_date.year}"

    def load_records(self, records: list[dict]):
        self._all_records = list(records)  # 复制一份
        self._apply_records()
        self.update()

    def _apply_records(self):
        """将 _all_records 应用到当前网格（每次重建网格时清除旧数据）"""
        # 清除所有单元格的旧数据
        for week_cells in self._cells:
            for cell in week_cells:
                cell.changes.clear()
                cell.total_count = 0
        # 重新填充
        for rec in self._all_records:
            try:
                t = datetime.strptime(rec.get('time', ''), '%Y-%m-%d %H:%M:%S')
                cell = self._get_cell_by_date(t)
                if cell:
                    cell.changes.append(ChangeRecord(
                        t, rec.get('directory', ''), rec.get('count', 1),
                        rec.get('action', 'manual')
                    ))
                    cell.total_count += rec.get('count', 1)
            except (ValueError, KeyError):
                continue

    def navigate(self, direction: int):
        if direction == 0:
            self._week_offset = 0
        else:
            self._week_offset = max(0, self._week_offset + direction * self.WEEKS)
        self._build_grid()
        self.update()

    def _get_cell_by_date(self, date: datetime) -> HeatmapCell | None:
        """根据日期获取单元格"""
        date_key = date.strftime("%Y-%m-%d")
        for week_cells in self._cells:
            for cell in week_cells:
                if cell.date.strftime("%Y-%m-%d") == date_key:
                    return cell
        return None

    def add_change(self, directory: str, time: datetime | None = None, count: int = 1, action: str = 'manual'):
        """
        添加一条变更记录
        directory: 变更的目录名称
        time: 变更时间（默认当前时间）
        count: 变更次数
        action: 同步类型 'manual' | 'scheduled' | 'auto'
        """
        if time is None:
            time = datetime.now()
        
        cell = self._get_cell_by_date(time)
        if cell:
            record = ChangeRecord(time, directory, count, action)
            cell.changes.append(record)
            cell.total_count += count
            self.update()

    def add_changes_batch(self, changes: list[dict]):
        """
        批量添加变更记录
        changes: [{"directory": "xxx", "time": datetime, "count": 1, "action": "manual"}, ...]
        """
        for change in changes:
            directory = change.get("directory", "未知")
            time = change.get("time", datetime.now())
            count = change.get("count", 1)
            action = change.get("action", "manual")
            self.add_change(directory, time, count, action)

    def get_total_changes(self) -> int:
        total = 0
        for week_cells in self._cells:
            for cell in week_cells:
                total += cell.total_count
        return total

    def get_active_days(self) -> int:
        count = 0
        for week_cells in self._cells:
            for cell in week_cells:
                if cell.total_count > 0:
                    count += 1
        return count

    def get_max_day(self) -> int:
        max_count = 0
        for week_cells in self._cells:
            for cell in week_cells:
                if cell.total_count > max_count:
                    max_count = cell.total_count
        return max_count

    def _get_color(self, count: int) -> QColor:
        if count <= 0:
            return QColor(self.COLORS[0])
        elif count <= 2:
            return QColor(self.COLORS[1])
        elif count <= 5:
            return QColor(self.COLORS[2])
        elif count <= 10:
            return QColor(self.COLORS[3])
        else:
            return QColor(self.COLORS[4])

    def _cell_at(self, pos) -> HeatmapCell | None:
        """根据鼠标位置找到对应的单元格"""
        for week_cells in self._cells:
            for cell in week_cells:
                if cell.rect.contains(pos):
                    return cell
        return None

    def paintEvent(self, event: QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        x_start = self.LEFT_MARGIN + self.WEEKDAY_LABEL_WIDTH
        y_start = self.TOP_MARGIN + self.HEADER_HEIGHT

        # ---- 绘制年份（精确居中）----
        if hasattr(self, '_display_year'):
            painter.setPen(QColor("#0078D4"))
            bold_font = QFont("Microsoft YaHei UI", 10)
            bold_font.setBold(True)
            painter.setFont(bold_font)
            total_w = self.WEEKS * (self.CELL_SIZE + self.CELL_GAP)
            fm = painter.fontMetrics()
            text_w = fm.horizontalAdvance(self._display_year)
            year_x = x_start + (total_w - text_w) // 2
            painter.drawText(int(year_x), int(self.TOP_MARGIN + 12), self._display_year)

        # ---- 绘制月份标签 ----
        painter.setPen(QColor("#6B7280"))
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        last_month = -1
        for week_idx, week_cells in enumerate(self._cells):
            first_day = week_cells[0].date
            month = first_day.month
            if month != last_month:
                x = x_start + week_idx * (self.CELL_SIZE + self.CELL_GAP)
                label = self.MONTH_LABELS[month - 1]
                painter.drawText(int(x), int(self.TOP_MARGIN + 26), label)
                last_month = month

        # ---- 绘制星期标签 ----
        painter.setPen(QColor("#9CA3AF"))
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        weekday_map = {1: 0, 3: 1, 5: 2}  # 周一=0, 周三=1, 周五=2
        for day_idx in range(7):
            if day_idx in weekday_map:
                y = y_start + day_idx * (self.CELL_SIZE + self.CELL_GAP)
                label = self.WEEKDAY_LABELS[weekday_map[day_idx]]
                painter.drawText(
                    self.LEFT_MARGIN, int(y + self.CELL_SIZE - 2), label
                )

        # ---- 绘制单元格 ----
        for week_idx, week_cells in enumerate(self._cells):
            for day_idx, cell in enumerate(week_cells):
                x = x_start + week_idx * (self.CELL_SIZE + self.CELL_GAP)
                y = y_start + day_idx * (self.CELL_SIZE + self.CELL_GAP)
                rect = QRectF(x, y, self.CELL_SIZE, self.CELL_SIZE)
                cell.rect = rect

                color = self._get_color(cell.total_count)

                # 悬停高亮
                if cell is self._hovered_cell:
                    painter.setPen(QPen(QColor("#0078D4"), 2))
                    painter.setBrush(color)
                    painter.drawRoundedRect(rect, 3, 3)
                else:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(color)
                    painter.drawRoundedRect(rect, 2, 2)

        # ---- 绘制图例 ----
        legend_x = x_start + self.WEEKS * (self.CELL_SIZE + self.CELL_GAP) + 8
        legend_y = y_start + 7 * (self.CELL_SIZE + self.CELL_GAP) + 2

        painter.setPen(QColor("#9CA3AF"))
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        painter.drawText(int(legend_x - 30), int(legend_y + 11), "少")

        for i, c in enumerate(self.COLORS):
            lx = legend_x + i * (self.CELL_SIZE + 2)
            r = QRectF(lx, legend_y, self.CELL_SIZE, self.CELL_SIZE)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c))
            painter.drawRoundedRect(r, 2, 2)

        lx_end = legend_x + len(self.COLORS) * (self.CELL_SIZE + 2) + 4
        painter.drawText(int(lx_end), int(legend_y + 11), "多")

        painter.end()

    def mouseMoveEvent(self, event: QMouseEvent):
        cell = self._cell_at(event.position())
        if cell is not self._hovered_cell:
            self._hovered_cell = cell
            self.update()

            if cell and cell.total_count > 0:
                # 构建详细的悬停提示
                date_str = cell.date.strftime("%Y年%m月%d日")
                weekday_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
                weekday = weekday_names[cell.date.weekday()]
                
                # 按目录+操作类型分组统计
                dir_stats: dict[str, int] = defaultdict(int)
                dir_times: dict[str, list[str]] = defaultdict(list)
                dir_actions: dict[str, set[str]] = defaultdict(set)
                for record in cell.changes:
                    dir_stats[record.directory] += record.count
                    time_label = record.time.strftime("%H:%M:%S")
                    if record.action == 'scheduled':
                        time_label += " [定时]"
                    elif record.action == 'manual':
                        time_label += " [手动]"
                    elif record.action == 'auto':
                        time_label += " [自动]"
                    dir_times[record.directory].append(time_label)
                    dir_actions[record.directory].add(record.action)
                
                # 构建提示文本
                lines = [f"<b>{date_str} {weekday}</b>", 
                         f"共变更 <b>{cell.total_count}</b> 次", ""]
                
                for directory, count in dir_stats.items():
                    times = ", ".join(dir_times[directory][:5])  # 最多显示5个时间
                    if len(dir_times[directory]) > 5:
                        times += "..."
                    lines.append(f"📁 <b>{directory}</b>: {count} 次")
                    lines.append(f"   ⏰ {times}")
                
                tip_text = "<br>".join(lines)
                QToolTip.showText(event.globalPosition().toPoint(), tip_text)
            else:
                QToolTip.hideText()

    def leaveEvent(self, event):
        if self._hovered_cell:
            self._hovered_cell = None
            self.update()
            QToolTip.hideText()

    def mouseReleaseEvent(self, event: QMouseEvent):
        """点击单元格弹出详情"""
        if event.button() == Qt.MouseButton.LeftButton:
            cell = self._cell_at(event.position())
            if cell and cell.total_count > 0:
                self.cell_clicked.emit(cell)

    def sizeHint(self) -> QSize:
        return self.minimumSize()


class HeatmapStatsCard(QWidget):
    """
    热点图统计卡片
    包含标题、统计摘要和热力图
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        from qfluentwidgets import HeaderCardWidget

        self._card = HeaderCardWidget(self)
        self._card.setTitle("数据变更热点图")

        # 使用辅助函数创建内容容器
        from gui.main_window import create_card_content
        content = create_card_content(self._card)
        layout = QVBoxLayout(content)
        layout.setSpacing(8)

        # 统计摘要行
        stats_row = QHBoxLayout()
        stats_row.setSpacing(24)

        self._total_label = self._make_stat("总变更", "0", "#0078D4")
        self._active_label = self._make_stat("活跃天数", "0", "#10B981")
        self._max_label = self._make_stat("单日最高", "0", "#F59E0B")
        self._streak_label = self._make_stat("连续活跃", "0 天", "#8B5CF6")

        for w in [self._total_label, self._active_label,
                  self._max_label, self._streak_label]:
            stats_row.addWidget(w)
        stats_row.addStretch()
        layout.addLayout(stats_row)

        # 热力图
        self.heatmap = CalendarHeatmap()
        layout.addWidget(self.heatmap)

        # 翻页按钮（左=往前看更早，右=回到最近）
        nav_row = QHBoxLayout()
        nav_row.setSpacing(8)
        prev_btn = TransparentToolButton(FI.CARE_LEFT_SOLID)
        prev_btn.setToolTip("往前翻（更早日期）")
        prev_btn.clicked.connect(lambda: (self.heatmap.navigate(1), self.update_stats()))
        nav_row.addWidget(prev_btn)
        now_btn = PushButton("回到当前")
        now_btn.setFixedWidth(80)
        now_btn.clicked.connect(lambda: (self.heatmap.navigate(0), self.update_stats()))
        nav_row.addWidget(now_btn)
        next_btn = TransparentToolButton(FI.CARE_RIGHT_SOLID)
        next_btn.setToolTip("往后翻（回到最近）")
        next_btn.clicked.connect(lambda: (self.heatmap.navigate(-1), self.update_stats()))
        nav_row.addWidget(next_btn)
        nav_row.addStretch()
        layout.addLayout(nav_row)

        # 外层布局
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._card)

    def _make_stat(self, title: str, value: str, color: str) -> QWidget:
        w = QWidget()
        w.setFixedHeight(44)
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)

        tl = CaptionLabel(title)
        tl.setStyleSheet(QSS.CARD_TITLE)
        hl.addWidget(tl)

        vl = StrongBodyLabel(value)
        vl.setStyleSheet(QSS.card_value(color))
        vl.setObjectName(f"stat_{title}")
        hl.addWidget(vl)

        return w

    def _set_stat_value(self, widget: QWidget, value: str):
        label = widget.findChild(StrongBodyLabel)
        if label:
            label.setText(value)

    def _calc_streak(self) -> int:
        """计算连续活跃天数"""
        streak = 0
        today = datetime.now().date()
        for i in range(365):
            d = today - timedelta(days=i)
            cell = self.heatmap._get_cell_by_date(datetime(d.year, d.month, d.day))
            if cell and cell.total_count > 0:
                streak += 1
            else:
                break
        return streak

    def update_stats(self):
        """更新统计信息"""
        total = self.heatmap.get_total_changes()
        active = self.heatmap.get_active_days()
        max_day = self.heatmap.get_max_day()
        streak = self._calc_streak()

        self._set_stat_value(self._total_label, str(total))
        self._set_stat_value(self._active_label, str(active))
        self._set_stat_value(self._max_label, str(max_day))
        self._set_stat_value(self._streak_label, f"{streak} 天")

    def add_change(self, directory: str, time: datetime | None = None, count: int = 1, action: str = 'manual'):
        """添加变更记录并更新统计"""
        self.heatmap.add_change(directory, time, count, action)
        self.update_stats()

    def add_changes_batch(self, changes: list[dict]):
        """批量添加变更记录并更新统计"""
        self.heatmap.add_changes_batch(changes)
        self.update_stats()


# ============================================================
# 热力图点击详情弹窗
# ============================================================
class HeatmapDetailDialog(QDialog):
    """
    热力图点击详情弹窗
    以树形结构显示：目录 → 子目录 → 文件 → 变更时间
    """

    def __init__(self, cell: HeatmapCell, parent=None):
        super().__init__(parent)
        self.setWindowTitle(
            f"变更详情 - {cell.date.strftime('%Y年%m月%d日')}"
        )
        self.setMinimumSize(500, 400)
        self.resize(560, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)

        # 标题行
        title = QLabel(
            f"{cell.date.strftime('%Y年%m月%d日')}  共 {cell.total_count} 次变更"
        )
        title.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {Colors.PRIMARY};")
        layout.addWidget(title)

        # 树形控件
        tree = QTreeWidget()
        tree.setHeaderLabels(["路径 / 时间", "次数"])
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        tree.setAlternatingRowColors(True)
        tree.setRootIsDecorated(True)
        tree.setAnimated(True)

        self._populate_tree(tree, cell.changes)
        tree.expandAll()
        layout.addWidget(tree)

        # 按钮
        btn_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        btn_box.accepted.connect(self.accept)
        layout.addWidget(btn_box)

    def _populate_tree(self, tree: QTreeWidget, changes: list[ChangeRecord]):
        """
        按目录层级构建树形结构
        每个 ChangeRecord 的 directory 字段包含完整路径，如 "srcbb" 或 "project/sub"
        """
        # 按目录分组
        dir_groups: dict[str, list[ChangeRecord]] = {}
        for record in changes:
            dir_name = record.directory.strip('/') or '/'
            if dir_name not in dir_groups:
                dir_groups[dir_name] = []
            dir_groups[dir_name].append(record)

        for dir_name, records in dir_groups.items():
            # 按路径层级拆分
            parts = dir_name.split('/')
            
            # 找到或创建根节点
            root_text = parts[0] if parts[0] else '/'
            root_item = self._find_or_create_child(tree, None, root_text)

            # 逐层创建子节点
            current_parent = root_item
            for part in parts[1:]:
                if part:
                    current_parent = self._find_or_create_child(
                        tree, current_parent, part
                    )

            # 在叶子节点下添加时间条目
            for record in records:
                time_str = record.time.strftime("%H:%M:%S")
                full_time_str = record.time.strftime("%Y-%m-%d %H:%M:%S")
                action_label = {'manual': '📋手动上传', 'scheduled': '⏰定时上传', 'auto': '🔄自动上传'}.get(record.action, '')
                time_item = QTreeWidgetItem(current_parent)
                time_item.setText(0, f"⏰ {time_str}  {action_label}")
                time_item.setText(1, str(record.count))
                time_item.setToolTip(0, f"{full_time_str}  {action_label}")  # 悬停显示完整日期时间

    def _find_or_create_child(
        self, tree: QTreeWidget, parent: QTreeWidgetItem | None, text: str
    ) -> QTreeWidgetItem:
        """在父节点下查找或创建子节点"""
        items = (
            tree.invisibleRootItem() if parent is None else parent
        )
        for i in range(items.childCount()):
            child = items.child(i)
            if child.text(0) == f"📁 {text}":
                return child
        
        item = QTreeWidgetItem(items)
        item.setText(0, f"📁 {text}")
        return item
