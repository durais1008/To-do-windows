"""负责新建、详情编辑、切换及冲突处理，不向其他窗口提交旧快照。"""
from dataclasses import replace
from PyQt6.QtCore import QSignalBlocker
from PyQt6.QtWidgets import QApplication, QMessageBox
from ..window_geometry import fit_window
from .todo_row import EditTodoDialog


class TaskEditing:
    def __init__(self, owner):
        self.owner = owner
        self.service = owner.service
        self.drafts = owner.service.drafts
        self.drafts.failed.connect(owner._notify)
        saved = self.drafts.read('new')
        if saved and isinstance(saved.get('title'), str):
            owner.todo_input.setText(saved['title'])
            owner.new_cat_drop.set_current_text(saved.get('category', '默认'))
            idx = owner.new_prio_drop.find_data(saved.get('priority', 0))
            if idx >= 0:
                owner.new_prio_drop.set_current_index(idx)
        owner.todo_input.textChanged.connect(self._input)
        owner.new_cat_drop.current_changed.connect(self._input)
        owner.new_prio_drop.current_changed.connect(self._input)

    def _input(self, *_):
        w = self.owner
        text = w.todo_input.text()
        self.drafts.stage('new', dict(title=text, category=w.new_cat_drop.current_text(),
                                      priority=w.new_prio_drop.current_data()) if text else None)

    def add(self):
        w = self.owner
        text = w.todo_input.text().strip()
        if text and self.service.add(text, category=w.new_cat_drop.current_text(),
                                     priority=w.new_prio_drop.current_data(), draft_key='new'):
            with QSignalBlocker(w.todo_input):
                w.todo_input.clear()

    def open(self, task_id):
        w = self.owner
        old = w._edit_dialog
        if old and old.isVisible():
            if old._item.id == task_id:
                w._show_window(old)
                return
            if not old.close():
                return
        item = w.db.get_todo(task_id)
        if not item:
            return
        dlg = w._edit_dialog = EditTodoDialog(item, w._palette)
        dlg.bind_service(self.service)
        dlg.saved.connect(lambda *_: self.save(dlg))
        anchor = QApplication.activeWindow() or w
        desired = dlg.geometry()
        desired.moveCenter(anchor.frameGeometry().center())
        dlg.setGeometry(fit_window(dlg, desired, anchor=anchor))
        w._show_window(dlg)

    def save(self, dlg):
        w = self.owner
        if dlg is not w._edit_dialog or dlg._resolved or not dlg.isVisible():
            return
        base = dlg._base
        changes = {key: val for key, val in dlg.fields().items() if val != getattr(base, key)}
        key = 'detail:' + base.uid
        if not changes:
            if self.drafts.clear(key):
                dlg._resolved = True
                dlg.close()
            return
        if self.service.update(base.id, base=base, draft_key=key, **changes):
            dlg._resolved = True
            dlg.close()
            return
        dlg.status_lbl.setText('未保存 · 请重试')
        if not self.service.conflict:
            return
        latest = w.db.get_todo(base.id)
        if not latest or latest.uid != base.uid:
            return
        # 不自动重放写入：确认后仅变更冲突比较基准，再按一次保存才会提交。
        conflicts = [k for k in changes if getattr(latest, k) != getattr(base, k)]
        labels = {'title': '标题', 'note': '备注', 'category': '分类', 'priority': '优先级'}
        msg = '、'.join(labels[k] for k in conflicts)
        if QMessageBox.question(dlg, '同一字段已修改',
                f'{msg}已有更新。保留这里的输入，并在下次点保存时替换这些新值吗？\n选择“否”不会修改任务。',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            dlg._base = replace(base, revision=latest.revision, **{k: getattr(latest,k) for k in conflicts})
            dlg._stage()
            dlg.status_lbl.setText('请再次保存')

    def flush(self):
        return self.drafts.flush()
