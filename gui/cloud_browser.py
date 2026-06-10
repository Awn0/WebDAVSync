"""
云端目录浏览与选择性下载对话框
"""
import os
from urllib.parse import unquote
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QDialog, QPushButton,
    QFileDialog, QProgressBar, QTreeWidgetItem
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from qfluentwidgets import (
    TreeWidget, PrimaryPushButton, PushButton,
    InfoBar, InfoBarPosition, BodyLabel, CaptionLabel
)
from gui.styles import Colors
from config_manager import ConfigManager


class CloudBrowserDialog(QDialog):
    """云端目录浏览 + 选择性下载"""

    def __init__(self, webdav_client, parent=None):
        super().__init__(parent)
        self.webdav_client = webdav_client
        self.setWindowTitle("云端文件浏览")
        self.setMinimumSize(600, 480)
        self.resize(650, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)

        # 标题
        layout.addWidget(BodyLabel("选择要下载到本地的文件/文件夹"))

        # 树形控件
        self.tree = TreeWidget()
        self.tree.setHeaderLabels(["名称", "大小"])
        self.tree.setColumnWidth(0, 420)
        self.tree.setRootIsDecorated(True)
        self.tree.setAnimated(True)
        self.tree.setAlternatingRowColors(True)
        layout.addWidget(self.tree)

        # 进度条
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        # 底部按钮
        btn_layout = QHBoxLayout()

        self.refresh_btn = PushButton("刷新")
        self.refresh_btn.clicked.connect(self._load_root)
        btn_layout.addWidget(self.refresh_btn)

        btn_layout.addStretch()

        self.download_path_label = CaptionLabel("下载到: 下载")
        btn_layout.addWidget(self.download_path_label)

        browse_btn = PushButton("选择路径")
        browse_btn.clicked.connect(self._browse_download_path)
        btn_layout.addWidget(browse_btn)

        self.download_btn = PrimaryPushButton("下载选中")
        self.download_btn.clicked.connect(self._download_selected)
        btn_layout.addWidget(self.download_btn)

        layout.addLayout(btn_layout)

        # 加载持久化的下载路径（优先上次选择的，其次默认 Downloads）
        config = ConfigManager()
        saved_dir = config.get_last_download_dir()
        if saved_dir and os.path.isdir(saved_dir):
            self._download_root = saved_dir
        else:
            self._download_root = os.path.join(os.path.expanduser("~"), "Downloads")
        self.download_path_label.setText(f"下载到: {self._download_root}")
        self._items = {}  # path → item

        # 加载根目录（捕获异常防止闪退）
        try:
            self._load_root()
        except Exception as e:
            import traceback, logging
            logger = logging.getLogger('WebDAVSync')
            logger.error(f"加载云端目录失败: {e}\n{traceback.format_exc()}")
            # 添加错误提示项
            error_item = QTreeWidgetItem(self.tree)
            error_item.setText(0, f"加载失败: {str(e)[:100]}")
            self._items['/'] = error_item

    def _browse_download_path(self):
        path = QFileDialog.getExistingDirectory(self, "选择下载目录")
        if path:
            self._download_root = path
            self.download_path_label.setText(f"下载到: {path}")
            ConfigManager().set_last_download_dir(path)

    def _load_root(self):
        self.tree.clear()
        self._items.clear()
        # 只连接一次 itemExpanded 信号，避免重复触发
        try:
            self.tree.itemExpanded.disconnect(self._on_item_expanded)
        except TypeError:
            pass
        self.tree.itemExpanded.connect(self._on_item_expanded)
        self._load_dir("/", None)

    def _load_dir(self, path: str, parent: QTreeWidgetItem | None = None):
        files = self.webdav_client.list_remote(path)
        if not files:
            return

        # 当前目录名的最后一段，用于过滤自引用条目（PROPFIND 返回自身）
        path_last = path.rstrip('/').rsplit('/', 1)[-1]

        for f in sorted(files):
            # 用原始条目是否以 / 结尾判断目录（坚果云 list_remote 返回目录带 /）
            is_dir = f.endswith('/')
            name = f.rstrip('/')
            if not name or name == '..':
                continue
            # 跳过自引用条目（目录列出自身）
            if name == path_last:
                continue
            # 显示名 URL 解码（坚果云返回 URL 编码的中文名）
            display_name = unquote(name)
            full_path = f"{path.rstrip('/')}/{name}"
            full_path = full_path.replace('//', '/')

            item = QTreeWidgetItem(parent or self.tree)
            item.setText(0, f"📁 {display_name}" if is_dir else f"📄 {display_name}")
            item.setData(0, Qt.ItemDataRole.UserRole, full_path)
            item.setData(0, Qt.ItemDataRole.UserRole + 1, is_dir)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Unchecked)

            if is_dir:
                placeholder = QTreeWidgetItem(item)
                placeholder.setText(0, "加载中...")
            self._items[full_path] = item

    def _on_item_expanded(self, item: QTreeWidgetItem):
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path:
            return
        # 清除占位并加载子目录
        while item.childCount():
            item.removeChild(item.child(0))
        self._load_dir(path, item)

    def _collect_checked(self, item: QTreeWidgetItem, items: list):
        """递归收集所有勾选的路径 (path, is_dir)"""
        if item.checkState(0) == Qt.CheckState.Checked:
            path = item.data(0, Qt.ItemDataRole.UserRole)
            is_dir = item.data(0, Qt.ItemDataRole.UserRole + 1)
            if path:
                items.append((path, is_dir))
        for i in range(item.childCount()):
            self._collect_checked(item.child(i), items)

    def _download_selected(self):
        checked_items = []
        for i in range(self.tree.topLevelItemCount()):
            self._collect_checked(self.tree.topLevelItem(i), checked_items)

        if not checked_items:
            InfoBar.warning(title="提示", content="请选择要下载的文件", parent=self)
            return

        self.download_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setMaximum(len(checked_items))
        success = 0

        for i, (path, is_dir) in enumerate(checked_items):
            self.progress.setValue(i)
            name = unquote(os.path.basename(path.rstrip('/')))
            local = os.path.join(self._download_root, name)
            try:
                if is_dir:
                    self._download_dir(path, local)
                else:
                    if self.webdav_client.download_file(path, local):
                        success += 1
                success += 1
            except Exception:
                pass

        self.progress.setValue(len(checked_items))
        self.progress.setVisible(False)
        self.download_btn.setEnabled(True)

        InfoBar.success(
            title="下载完成", content=f"{success}/{len(checked_items)} 个项目已下载",
            parent=self
        )

    def _download_dir(self, remote_path: str, local_path: str):
        """递归下载目录"""
        os.makedirs(local_path, exist_ok=True)
        files = self.webdav_client.list_remote(remote_path)
        for f in files:
            is_dir = f.endswith('/')
            name = f.rstrip('/')
            if not name:
                continue
            rp = f"{remote_path.rstrip('/')}/{name}"
            lp = os.path.join(local_path, unquote(name))
            if is_dir:
                self._download_dir(rp, lp)
            else:
                self.webdav_client.download_file(rp, lp)
