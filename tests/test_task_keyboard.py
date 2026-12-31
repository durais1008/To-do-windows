"""Keyboard and pointer regressions using Qt offscreen and an in-memory task store."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QInputMethodEvent, QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit, QPushButton, QVBoxLayout, QWidget

from src.controllers import NoteSession, ReviewController
from src.controllers.task_editing import TaskEditing
from src.database import TodoDatabase
from src.task_service import TaskService
from src.theme import get_palette
from src.widgets.custom_controls import AppleDropdownButton
from src.widgets.review_panel import ReviewContentWidget
from src.widgets.todo_row import ACTION_ICON_SIZE, TodoRowWidget


class _Owner(QWidget):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.service = TaskService(db)
        self._palette = get_palette('light')
        self._edit_dialog = None
        self._rows = {}
        self.layout_box = QVBoxLayout(self)
        self.todo_input = QLineEdit(self)
        self.new_cat_drop = AppleDropdownButton(self)
        self.new_cat_drop.add_item('默认')
        self.new_prio_drop = AppleDropdownButton(self)
        self.new_prio_drop.add_item('普通', 0)
        self.add_button = QPushButton('+', self)
        for widget in (self.todo_input, self.new_cat_drop, self.new_prio_drop, self.add_button):
            self.layout_box.addWidget(widget)
        self.editing = TaskEditing(self)
        self.add_button.clicked.connect(self.editing.add)

    def _notify(self, _):
        pass

    def _show_window(self, window):
        window.show()
        window.activateWindow()

    def put_row(self, item):
        old = self._rows.get(item.id)
        if old:
            old.hide()
            old.deleteLater()
        row = TodoRowWidget(item, self._palette, parent=self)
        row.bind_service(self.service)
        row.edit_requested.connect(self.editing.open)
        self._rows[item.id] = row
        self.layout_box.addWidget(row)
        row.show()
        return row


class TestTaskKeyboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() != 'offscreen':
            raise unittest.SkipTest('requires Qt offscreen')
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.db = TodoDatabase(':memory:')
        self.owner = _Owner(self.db)
        self.owner.resize(360, 240)
        self.owner.show()
        self.owner.activateWindow()
        self.app.processEvents()

    def tearDown(self):
        if self.owner._edit_dialog:
            self.owner._edit_dialog.hide()
            self.owner._edit_dialog.deleteLater()
        self.owner.editing.flush()
        self.owner.close()
        self.owner.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.db.close()

    def _activate_row(self, row):
        row.setFocus()
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), row)

    def _open(self, row):
        self._activate_row(row)
        row.edit_requested.emit(row.item.id)
        self.app.processEvents()
        dialog = self.owner._edit_dialog
        self.assertIs(self.app.focusWidget(), dialog.title_input)
        return dialog

    def test_add_returns_focus_only_after_success(self):
        owner = self.owner
        owner.todo_input.setText('待提交')
        owner.add_button.setFocus()
        with patch.object(owner.service, 'add', return_value=None):
            QTest.mouseClick(owner.add_button, Qt.MouseButton.LeftButton)
        self.assertIs(self.app.focusWidget(), owner.add_button)
        self.assertEqual(owner.todo_input.text(), '待提交')
        self.assertEqual(owner.service.drafts.read('new')['title'], '待提交')
        QTest.mouseClick(owner.add_button, Qt.MouseButton.LeftButton)
        self.assertIs(self.app.focusWidget(), owner.todo_input)
        self.assertEqual(owner.todo_input.text(), '')
        self.assertIsNone(owner.service.drafts.read('new'))
        self.assertEqual(self.db.get_todo(1).title, '待提交')

    def test_detail_esc_keeps_draft_and_ctrl_enter_focuses_rebuilt_row(self):
        owner = self.owner
        item = owner.service.add('原标题')
        original = owner.put_row(item)
        dialog = self._open(original)
        dialog.note_edit.setFocus()
        QTest.keyClicks(dialog.note_edit, 'line one')
        QTest.keyClick(dialog.note_edit, Qt.Key.Key_Return)
        QTest.keyClicks(dialog.note_edit, 'line two')
        self.assertEqual(dialog.note_edit.toPlainText(), 'line one\nline two')
        QTest.keyClick(dialog.note_edit, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.db.get_todo(item.id).note, '')
        self.assertIs(self.app.focusWidget(), original)

        dialog = self._open(original)
        self.assertEqual(dialog.note_edit.toPlainText(), 'line one\nline two')
        owner.service.changed.connect(lambda action, task_id: owner.put_row(self.db.get_todo(task_id)))
        dialog.note_edit.setFocus()
        QTest.keyClick(dialog.note_edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.db.get_todo(item.id).note, 'line one\nline two')
        replacement = owner._rows[item.id]
        self.assertIsNot(replacement, original)
        self.assertIs(self.app.focusWidget(), replacement)

    def test_detail_returns_to_reviews_rebuilt_row_or_filter(self):
        owner = self.owner
        item = owner.service.add('复盘事项')
        owner.put_row(item)  # 在两处都有同 UID 时，详情必须返回复盘来源而非主清单。
        controller = ReviewController(self.db, owner.service, NoteSession(self.db))
        review = ReviewContentWidget(controller, owner._palette, parent=owner)
        owner.layout_box.addWidget(review)
        owner.review_panels = lambda: (review,)
        review.edit_todo_requested.connect(owner.editing.open)
        review.show()
        review.refresh()
        row = review.list_container.findChild(TodoRowWidget)
        dialog = self._open(row)
        review.refresh()
        replacement = review.list_container.findChild(TodoRowWidget)
        self.assertIsNot(replacement, row)
        QTest.keyClick(dialog.title_input, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), replacement)
        dialog = self._open(replacement)
        review.release_rows()
        QTest.keyClick(dialog.title_input, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), review.status_drop)

    def test_detail_ime_and_failed_draft_flush_do_not_close(self):
        owner = self.owner
        row = owner.put_row(owner.service.add('标题'))
        dialog = self._open(row)
        dialog.title_input.setText('写了一半')
        self.app.sendEvent(dialog.title_input, QInputMethodEvent('预编辑', []))
        QTest.keyClick(dialog.title_input, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(dialog.title_input, Qt.Key.Key_Escape)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.db.get_todo(row.item.id).title, '标题')
        self.app.sendEvent(dialog.title_input, QInputMethodEvent('', []))
        with patch.object(owner.service.drafts, 'flush', return_value=False):
            QTest.keyClick(dialog.title_input, Qt.Key.Key_Escape)
            self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertIs(self.app.focusWidget(), dialog.title_input)
        row.hide()
        QTest.keyClick(dialog.title_input, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertIs(self.app.focusWidget(), owner.todo_input)

    def test_row_f2_menu_and_guarded_space(self):
        row = self.owner.put_row(self.owner.service.add('任务'))
        toggles = []
        row.toggle_requested.connect(toggles.append)
        row.check_btn.setFocus()  # 主列表重建后沿用原先的勾选按钮回焦入口。
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), row)
        with patch.object(row, '_show_context_menu') as menu:
            QTest.keyClick(row, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
            menu.assert_called_once()
        QTest.keyPress(row, Qt.Key.Key_Space)
        for event_type in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            self.app.sendEvent(row, QKeyEvent(event_type, Qt.Key.Key_Space,
                                             Qt.KeyboardModifier.NoModifier, ' ', True))
        self.assertEqual(toggles, [])
        QTest.keyRelease(row, Qt.Key.Key_Space)
        self.assertEqual(toggles, [row.item.id])
        QTest.keyClick(row, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
        QTest.keyPress(row, Qt.Key.Key_Space)
        self.owner.todo_input.setFocus()
        QTest.keyRelease(row, Qt.Key.Key_Space)
        self.assertEqual(toggles, [row.item.id])
        self._activate_row(row)
        QTest.keyClick(row, Qt.Key.Key_F2)
        self.assertIs(self.app.focusWidget(), row.inline_edit)
        self.assertEqual(row.inline_edit.selectedText(), '任务')
        QTest.keyClick(row.inline_edit, Qt.Key.Key_Space)
        self.assertEqual(row.inline_edit.text(), ' ')
        self.assertEqual(toggles, [row.item.id])
        QTest.keyClick(row.inline_edit, Qt.Key.Key_Escape)
        self.assertIs(self.app.focusWidget(), row)

    def test_action_bar_press_and_release_must_share_visible_cell(self):
        row = self.owner.put_row(self.owner.service.add('条目'))
        bar = row.action_bar
        seen = []
        bar.triggered.connect(seen.append)
        bar.reveal(True)
        left = Qt.MouseButton.LeftButton
        first, second = QPoint(5, 5), QPoint(ACTION_ICON_SIZE + 5, 5)
        gap = QPoint(ACTION_ICON_SIZE, 5)
        below = QPoint(5, ACTION_ICON_SIZE)
        for start, end in ((first, below), (below, first), (first, second), (gap, first)):
            QTest.mousePress(bar, left, pos=start)
            QTest.mouseRelease(bar, left, pos=end)
        self.assertEqual(seen, [])
        QTest.mousePress(bar, left, pos=first)
        bar.reveal(False)
        QTest.mouseRelease(bar, left, pos=first)
        self.assertEqual(seen, [])
        bar.reveal(True)
        QTest.mouseClick(bar, left, pos=first)
        self.assertEqual(seen, ['edit'])

    def test_dropdown_keyboard_and_popup_hit_area(self):
        drop = self.owner.new_prio_drop
        drop.add_item('重要', 1)
        drop.add_item('紧急', 2)
        drop.setFocus()
        QTest.keyClick(drop, Qt.Key.Key_Return)
        self.app.processEvents()
        popup = drop._popup
        self.assertIs(self.app.focusWidget(), popup)
        QTest.keyClick(popup, Qt.Key.Key_Down)
        QTest.keyClick(popup, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertFalse(popup.isVisible())
        self.assertEqual(drop.current_data(), 1)
        self.assertIs(self.app.focusWidget(), drop)
        QTest.keyClick(drop, Qt.Key.Key_Down)
        QTest.keyClick(popup, Qt.Key.Key_End)
        QTest.keyClick(popup, Qt.Key.Key_Escape)
        self.assertEqual(drop.current_data(), 1)

        QTest.keyClick(drop, Qt.Key.Key_Space)
        self.assertTrue(popup.isVisible())
        left = Qt.MouseButton.LeftButton
        inside = QPoint(popup.PAD + 2, popup.PAD + 2)
        side = QPoint(popup.PAD - 1, popup.PAD + 2)
        next_row = inside + QPoint(0, popup.ROW_H)
        for start, end in ((inside, side), (side, inside), (inside, next_row)):
            QTest.mousePress(popup, left, pos=start)
            QTest.mouseRelease(popup, left, pos=end)
        self.assertTrue(popup.isVisible())
        self.assertEqual(drop.current_data(), 1)
        QTest.mouseClick(popup, left, pos=inside)
        self.assertFalse(popup.isVisible())
        self.assertEqual(drop.current_data(), 0)


if __name__ == '__main__':
    unittest.main()
