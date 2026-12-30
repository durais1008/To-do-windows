"""设置的预览与持久化。先校验，再提交有变化的字段；失败时把界面恢复到已保存值。"""
from dataclasses import replace
from .diagnostics import report


class Preferences:
    def __init__(self, db, settings):
        self.db = db
        self.saved = replace(settings)

    def delta(self, settings):
        return {key: value for key, value in vars(settings).items() if getattr(self.saved, key) != value}

    def commit(self, settings, startup):
        changes = self.delta(settings)
        if not changes:
            return True, ''
        startup_changed = 'launch_at_startup' in changes
        if startup_changed and not startup(settings.launch_at_startup):
            report('startup_setting')
            return False, '系统未允许修改开机启动，设置已还原。'
        try:
            self.db.save_settings_patch(changes)
        except Exception as exc:
            report('settings', exc)
            if startup_changed and not startup(self.saved.launch_at_startup):
                report('startup_setting')
                return False, '设置未保存，系统启动项也未能还原，请在 Windows 启动应用中检查。'
            return False, '未能保存设置，已恢复原值。请检查磁盘和目录权限后重试。'
        self.saved = replace(settings)
        return True, ''
