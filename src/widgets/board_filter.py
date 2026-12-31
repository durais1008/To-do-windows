"""主清单查找栏。输入防抖只在有文字变化时启动，不影响新建任务的分类。"""
from PyQt6.QtCore import QSignalBlocker, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ..models import CATEGORIES
from ..ui.tokens import SPACE
from .custom_controls import AppleDropdownButton


class BoardFilterBar(QWidget):
    changed = pyqtSignal(dict)
    closed = pyqtSignal()

    def __init__(self, palette, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.xs)
        search_row = QHBoxLayout()
        search_row.setSpacing(SPACE.xs)
        self.search = QLineEdit()
        self.search.setObjectName('BoardSearch')
        self.search.setAccessibleName('搜索待办清单')
        self.search.setPlaceholderText('搜索标题、备注或分类…')
        self.search.setClearButtonEnabled(True)
        search_row.addWidget(self.search, 1)
        clear = QPushButton('清除')
        clear.setObjectName('SoftBtn')
        clear.clicked.connect(self.clear)
        search_row.addWidget(clear)
        close = QPushButton('收起')
        close.setObjectName('SoftBtn')
        close.clicked.connect(self.close_filters)
        search_row.addWidget(close)
        layout.addLayout(search_row)

        filters = QHBoxLayout()
        filters.setSpacing(SPACE.xs)
        self.category = AppleDropdownButton(self)
        self.category.setAccessibleName('筛选任务分类')
        self.category.add_item('全部分类', None)
        for name in CATEGORIES:
            self.category.add_item(name, name)
        self.status = AppleDropdownButton(self)
        self.status.setAccessibleName('筛选任务状态')
        self.status.add_item('全部状态', None)
        self.status.add_item('进行中', 'active')
        self.status.add_item('已完成', 'completed')
        self.result = QLabel()
        self.result.setObjectName('FooterHint')
        filters.addWidget(self.category)
        filters.addWidget(self.status)
        filters.addStretch()
        filters.addWidget(self.result)
        layout.addLayout(filters)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.apply)
        self.search.textChanged.connect(lambda: self.timer.start(160))
        self.search.returnPressed.connect(self.apply)
        self.category.current_changed.connect(self.apply)
        self.status.current_changed.connect(self.apply)
        escape = QShortcut(QKeySequence('Esc'), self)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(self.close_filters)
        self.apply_theme(palette)
        self.hide()

    def apply_theme(self, palette):
        self.category.set_palette(palette)
        self.status.set_palette(palette)

    def reveal(self):
        self.show()
        self.search.setFocus()
        self.search.selectAll()

    def close_filters(self):
        self.hide()
        self.clear()
        self.closed.emit()

    def apply(self, *_):
        self.timer.stop()
        self.changed.emit(dict(search=self.search.text(), category=self.category.current_data(),
                               status=self.status.current_data()))

    def clear(self):
        with QSignalBlocker(self.search):
            self.search.clear()
        self.category.set_current_index(0)
        self.status.set_current_index(0)
        self.apply()
        if self.isVisible():
            self.search.setFocus()

    def set_count(self, count):
        self.result.setText(f'{count} 项')
