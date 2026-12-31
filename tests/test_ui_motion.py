"""界面令牌与动效规范回归。

这一组测试锁的是「设计约束」，不是像素外观：
- 全项目只有一条缓动曲线，时长只有三档；
- 颜色、字号、圆角从令牌取，不再散落在控件里；
- 系统关闭动画时，过渡必须退化成瞬时，不能残留中间态。
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from src import theme
from src.ui import colors, motion, tokens


class TokenSanity(unittest.TestCase):
    def test_duration_ladder_is_ordered(self):
        self.assertLess(motion.INSTANT, motion.STANDARD)
        self.assertLess(motion.STANDARD, motion.MOVE)
        # 参考规范：绝大多数动效 ≤ 300ms，没有 400ms 以上的入场动画。
        self.assertLessEqual(motion.MOVE, 300)

    def test_single_curve(self):
        self.assertEqual(motion.CURVE, QEasingCurve.Type.OutQuint)

    def test_ms_honours_reduced_motion(self):
        original = motion.motion_enabled()
        try:
            motion.motion_enabled(force=False)
            self.assertEqual(motion.ms(motion.MOVE), 0)
            self.assertEqual(motion.ms(motion.STANDARD), 0)
            motion.motion_enabled(force=True)
            self.assertEqual(motion.ms(motion.MOVE), motion.MOVE)
        finally:
            motion.motion_enabled(force=original)

    def test_type_scale_is_monotonic(self):
        sizes = [tokens.TYPO.micro, tokens.TYPO.caption, tokens.TYPO.subhead,
                 tokens.TYPO.callout, tokens.TYPO.body, tokens.TYPO.headline,
                 tokens.TYPO.title, tokens.TYPO.large_title]
        self.assertEqual(sizes, sorted(sizes))
        self.assertEqual(len(set(sizes)), len(sizes))

    def test_px_formats_integers_without_trailing_zero(self):
        self.assertEqual(tokens.px(12), '12px')
        self.assertEqual(tokens.px(11.5), '11.5px')

    def test_palettes_share_the_same_field_set(self):
        self.assertEqual(
            set(vars(theme.LIGHT_PALETTE)), set(vars(theme.DARK_PALETTE))
        )

    def test_both_palettes_produce_a_stylesheet(self):
        for palette in (theme.LIGHT_PALETTE, theme.DARK_PALETTE):
            sheet = theme.build_stylesheet(palette)
            self.assertIn('QPushButton#PrimaryBtn', sheet)
            # 所有按钮都要有按下反馈，这是手感的关键。
            self.assertIn(':pressed', sheet)
            self.assertIn(palette.accent, sheet)

    def test_color_parser_handles_tokens(self):
        rgba = colors.parse('rgba(60, 60, 67, 0.14)')
        self.assertTrue(rgba.isValid())
        self.assertEqual((rgba.red(), rgba.green(), rgba.blue()), (60, 60, 67))
        self.assertAlmostEqual(rgba.alphaF(), 0.14, places=2)
        hex_color = colors.parse('#007AFF')
        self.assertEqual(hex_color.red(), 0)
        self.assertEqual(hex_color.blue(), 255)
        self.assertTrue(colors.parse('not-a-color').isValid())


class StylesheetHygiene(unittest.TestCase):
    """字号、圆角必须来自令牌，不能再写死数字。"""

    def _sources(self):
        return [
            ROOT / 'src' / 'theme.py',
            ROOT / 'src' / 'widgets' / 'custom_controls.py',
            ROOT / 'src' / 'widgets' / 'todo_row.py',
            ROOT / 'src' / 'widgets' / 'todo_list.py',
            ROOT / 'src' / 'widgets' / 'input_shell.py',
            ROOT / 'src' / 'widgets' / 'review_panel.py',
            ROOT / 'src' / 'widgets' / 'settings_panel.py',
            ROOT / 'src' / 'widgets' / 'apple_calendar.py',
            ROOT / 'src' / 'widgets' / 'sheets.py',
        ]

    def test_no_hardcoded_animation_durations(self):
        pattern = re.compile(r'setDuration\(\s*\d')
        offenders = [
            f'{path.name}: {line.strip()}'
            for path in self._sources()
            for line in path.read_text(encoding='utf-8').splitlines()
            if pattern.search(line)
        ]
        self.assertEqual(offenders, [], f'动画时长应引用 motion 档位: {offenders}')

    def test_no_hardcoded_easing_curves(self):
        pattern = re.compile(r'QEasingCurve\.Type\.(?!OutQuint)')
        offenders = [
            f'{path.name}: {line.strip()}'
            for path in self._sources()
            for line in path.read_text(encoding='utf-8').splitlines()
            if pattern.search(line)
        ]
        self.assertEqual(offenders, [], f'缓动曲线应统一用 motion.CURVE: {offenders}')

    def test_no_hardcoded_font_sizes(self):
        pattern = re.compile(r'font-size:\s*[0-9]')
        offenders = [
            f'{path.name}: {line.strip()}'
            for path in self._sources()
            for line in path.read_text(encoding='utf-8').splitlines()
            if pattern.search(line)
        ]
        self.assertEqual(offenders, [], f'字号应引用 TYPO 令牌: {offenders}')

    def test_no_point_sized_painted_text(self):
        pattern = re.compile(r'setPointSizeF?\(')
        offenders = [
            f'{path.name}: {line.strip()}'
            for path in self._sources()
            for line in path.read_text(encoding='utf-8').splitlines()
            if pattern.search(line)
        ]
        self.assertEqual(offenders, [], f'自绘文字应使用像素字号令牌: {offenders}')

    def test_font_stack_puts_cjk_face_before_latin(self):
        from src.theme import FONT_FAMILY, FONT_STACK

        # 雅黑必须排在 Segoe 前面，否则同一行里数字和汉字两种字号/基线。
        self.assertLess(FONT_STACK.index('Microsoft YaHei UI'), FONT_STACK.index('Segoe UI'))
        self.assertEqual(FONT_STACK[0], 'Microsoft YaHei UI')
        self.assertIn('Microsoft YaHei UI', FONT_FAMILY)

    def test_no_bounce_curve_anywhere(self):
        pattern = re.compile(r'OutBack|OutBounce|OutElastic')
        offenders = [
            f'{path.name}: {line.strip()}'
            for path in self._sources()
            for line in path.read_text(encoding='utf-8').splitlines()
            if pattern.search(line)
        ]
        self.assertEqual(offenders, [], f'规范明确要求不做回弹: {offenders}')


class ControlMotion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # 系统若关闭了动画，过渡会退化成 0ms；这些用例验证的是动画本身。
        motion.motion_enabled(force=True)

    def tearDown(self):
        motion.motion_enabled(force=True)

    def test_segment_indicator_animates_to_target(self):
        from src.widgets.custom_controls import AppleSegmentedControl

        seg = AppleSegmentedControl(['a', 'b', 'c'])
        seg.set_palette(theme.LIGHT_PALETTE)
        seg.resize(240, 32)
        seg.show()
        seg.set_current_index(2, animate=True)
        QTest.qWait(motion.MOVE + 120)
        self.assertAlmostEqual(seg.indicatorPos, 2.0, places=2)
        self.assertEqual(seg.current_index(), 2)
        seg.deleteLater()

    def test_segment_snaps_when_motion_is_disabled(self):
        from src.widgets.custom_controls import AppleSegmentedControl

        motion.motion_enabled(force=False)
        seg = AppleSegmentedControl(['a', 'b', 'c'])
        seg.set_palette(theme.LIGHT_PALETTE)
        seg.resize(240, 32)
        seg.set_current_index(1, animate=True)
        QTest.qWait(20)
        self.assertAlmostEqual(seg.indicatorPos, 1.0, places=2)
        seg.deleteLater()

    def test_check_button_uses_the_shared_curve(self):
        from src.widgets.custom_controls import AppleCheckButton

        btn = AppleCheckButton(checked=False, priority=0)
        animations = btn.findChildren(QPropertyAnimation)
        self.assertTrue(animations)
        for anim in animations:
            self.assertEqual(anim.easingCurve().type(), motion.CURVE)
            self.assertLessEqual(anim.duration(), motion.MOVE)

    def test_row_action_bar_reveals_and_hides(self):
        from src.models import TodoItem, now_str
        from src.widgets.todo_row import TodoRowWidget

        item = TodoItem(id=1, title='检查行内操作条', created_at=now_str())
        row = TodoRowWidget(item, theme.LIGHT_PALETTE)
        self.addCleanup(row.deleteLater)
        row.resize(340, 60)
        row.show()
        row._reveal_actions(True)
        QTest.qWait(motion.STANDARD + 80)
        self.assertGreater(row.action_bar.progress, 0.99)
        self.assertFalse(row.action_bar.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        row._reveal_actions(False)
        QTest.qWait(motion.STANDARD + 80)
        self.assertLess(row.action_bar.progress, 0.01)
        self.assertTrue(row.action_bar.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))

    def test_row_action_icons_are_vector_and_clear(self):
        from src.widgets.icons import _SVG, render_icon

        from src.widgets.todo_row import ACTION_GLYPH_SIZE

        self.assertEqual(set(_SVG), {'edit', 'archive', 'restore', 'delete'})
        for kind in _SVG:
            pix = render_icon(kind, theme.LIGHT_PALETTE.text_secondary, ACTION_GLYPH_SIZE, 1.0)
            self.assertIsNotNone(pix, kind)
            self.assertFalse(pix.isNull())
            self.assertEqual(pix.width(), ACTION_GLYPH_SIZE)
        # 高 DPI 下按 2 倍像素渲染，逻辑尺寸不变
        hi = render_icon('edit', theme.LIGHT_PALETTE.text_secondary, ACTION_GLYPH_SIZE, 2.0)
        self.assertEqual(hi.width(), ACTION_GLYPH_SIZE * 2)
        self.assertEqual(hi.devicePixelRatio(), 2.0)

    def test_row_action_bar_tooltips_follow_hover(self):
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QMouseEvent
        from src.widgets.todo_row import (
            ACTION_GLYPH_SIZE, ACTION_ICON_GAP, ACTION_ICON_SIZE, RowActionBar,
        )

        bar = RowActionBar(theme.LIGHT_PALETTE)
        self.addCleanup(bar.deleteLater)
        self.assertEqual(bar.width(), 3 * ACTION_ICON_SIZE + 2 * ACTION_ICON_GAP)
        self.assertGreaterEqual(ACTION_GLYPH_SIZE, 14)
        step = ACTION_ICON_SIZE + ACTION_ICON_GAP
        for idx, tip in enumerate(('编辑内容与备注', '归档到数据库', '移至回收站')):
            ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(idx * step + 8, 8),
                             QPointF(100, 100), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                             Qt.KeyboardModifier.NoModifier)
            bar.mouseMoveEvent(ev)
            self.assertEqual(bar.toolTip(), tip)

    def test_row_flash_decays_to_zero(self):
        from src.models import TodoItem, now_str
        from src.widgets.todo_row import FLASH_MS, TodoRowWidget

        item = TodoItem(id=1, title='检查闪现', created_at=now_str())
        row = TodoRowWidget(item, theme.LIGHT_PALETTE)
        self.addCleanup(row.deleteLater)
        self.assertEqual(row.pulse, 0.0)
        row.flash_change()
        self.assertGreater(row.pulse, 0.99)
        QTest.qWait(motion.ms(FLASH_MS) + 120)
        self.assertLess(row.pulse, 0.01)


class RowHierarchy(unittest.TestCase):
    """重要/紧急与普通待办要一眼可分，但只对进行中的事项强调。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _row(self, **kw):
        from src.models import TodoItem, now_str
        from src.widgets.todo_row import TodoRowWidget

        created = kw.pop('created_at', now_str())
        item = TodoItem(id=kw.pop('id', 1), title='检查优先级层级', created_at=created, **kw)
        row = TodoRowWidget(item, theme.LIGHT_PALETTE)
        self.addCleanup(row.deleteLater)
        return row

    def test_priority_emphasis_title_weight_and_completed_demotion(self):
        from PyQt6.QtGui import QColor
        from src.models import now_str
        from src.widgets.todo_row import TITLE_WEIGHTS

        urgent = self._row(priority=2)
        important = self._row(priority=1)
        normal = self._row(priority=0)
        done = self._row(priority=2, status='completed', completed_at=now_str())
        self.assertEqual(urgent._emphasis_color().name(), QColor(theme.LIGHT_PALETTE.red).name())
        self.assertEqual(important._emphasis_color().name(), QColor(theme.LIGHT_PALETTE.orange).name())
        self.assertIsNone(normal._emphasis_color())
        self.assertIsNone(done._emphasis_color())
        weights = [int(row.title_label.font().weight()) for row in (urgent, important, normal)]
        self.assertEqual(weights, [TITLE_WEIGHTS[2], TITLE_WEIGHTS[1], TITLE_WEIGHTS[0]])
        self.assertGreater(weights[0], weights[2])

    def test_priority_row_paints_left_accent_bar(self):
        from PyQt6.QtCore import QSize
        from PyQt6.QtGui import QColor, QPixmap

        urgent = self._row(priority=2)
        normal = self._row(priority=0)
        for row in (urgent, normal):
            row.resize(340, 56)
        pix_u = QPixmap(QSize(340, 56))
        pix_u.fill(QColor('#FFFFFF'))
        urgent.render(pix_u)
        pix_n = QPixmap(QSize(340, 56))
        pix_n.fill(QColor('#FFFFFF'))
        normal.render(pix_n)
        bar = pix_u.toImage().pixelColor(6, 28)
        plain = pix_n.toImage().pixelColor(6, 28)
        self.assertGreater(bar.red(), 220)
        self.assertLess(bar.green(), 120)  # 红色条
        # 普通行同一位置没有色条，是中性灰底。
        self.assertEqual(plain.red(), plain.green())
        self.assertEqual(plain.green(), plain.blue())

    def test_meta_time_text_demotes_low_value_timestamps(self):
        from datetime import date
        from src.models import TodoItem
        from src.widgets.todo_row import meta_time_text

        today = date(2026, 12, 31)
        self.assertEqual(meta_time_text(TodoItem(1, 't', created_at='2026-12-31 09:30:00'), today), '')
        self.assertEqual(meta_time_text(TodoItem(2, 't', created_at='2026-12-30 09:30:00'), today), '昨天记录')
        self.assertEqual(meta_time_text(TodoItem(3, 't', created_at='2026-12-27 09:30:00'), today), '4 天前记录')
        self.assertEqual(meta_time_text(TodoItem(4, 't', created_at='2026-11-02 09:30:00'), today), '记录于 11-02 09:30')
        quick = TodoItem(5, 't', status='completed', created_at='2026-12-31 09:30:00',
                         completed_at='2026-12-31 09:30:30')
        self.assertEqual(meta_time_text(quick, today), '完成 09:30')
        slow = TodoItem(6, 't', status='completed', created_at='2026-12-31 09:00:00',
                        completed_at='2026-12-31 10:30:00')
        self.assertEqual(meta_time_text(slow, today), '完成 10:30 · 用时 1小时30分')
        archived = TodoItem(7, 't', status='archived', created_at='2026-12-30 09:00:00',
                           archived_at='2026-12-30 18:05:00')
        self.assertEqual(meta_time_text(archived, today), '归档 12-30 18:05')

    def test_plain_today_row_hides_meta_line(self):
        from datetime import date, timedelta
        from src.models import now_str

        plain = self._row()
        self.assertIsNone(plain.time_label)
        tagged = self._row(category='工作')
        self.assertIsNone(tagged.time_label)  # 今天新建：只有分类徽标，不显示"记录 15:40"
        yesterday = (date.today() - timedelta(days=1)).strftime('%Y-%m-%d 09:00:00')
        older = self._row(created_at=yesterday)
        self.assertEqual(older.time_label.text(), '昨天记录')

    def test_review_priority_sort_headers_follow_sort(self):
        from src.controllers.note_session import NoteSession
        from src.controllers.review_controller import ReviewController
        from src.database import TodoDatabase
        from src.task_service import TaskService
        from src.widgets.review_panel import ReviewContentWidget

        db = TodoDatabase(':memory:')
        self.addCleanup(db.close)
        service = TaskService(db)
        notes = NoteSession(db)
        panel = ReviewContentWidget(ReviewController(db, service, notes), theme.LIGHT_PALETTE)
        self.addCleanup(panel.deleteLater)
        db.add_todo('普通任务', category='工作')
        urgent = db.add_todo('紧急任务', category='工作')
        service.update(urgent.id, priority=2)
        panel.refresh()
        self.assertEqual(panel.sort_drop.current_data(), 'timeline')
        self.assertEqual(panel.sort_drop._fixed_prefix, '排序')
        self.assertEqual(panel.status_drop._fixed_prefix, '状态')
        self.assertEqual(panel.cat_drop._fixed_prefix, '分类')
        self.assertFalse(hasattr(panel, 'progress'))
        panel.sort_drop.set_current_text('按优先级', emit_signal=True)
        self.assertEqual(panel.sort_drop._fixed_prefix, '优先级')
        self.assertEqual([(day, [i.title for i in items]) for day, items in panel._groups],
                         [('紧急', ['紧急任务']), ('普通', ['普通任务'])])
        self.assertEqual(panel.list_layout.itemAt(0).widget().text(), '紧急  (1)')
        # 选中筛选值后按钮上直接显示该值；导出与日历筛选不夹带排序字段。
        panel.status_drop.set_current_text('进行中', emit_signal=True)
        self.assertEqual(panel.status_drop._fixed_prefix, '进行中')
        panel.cat_drop.set_current_text('工作', emit_signal=True)
        self.assertEqual(panel.cat_drop._fixed_prefix, '工作')
        self.assertNotIn('sort', panel._filters())


if __name__ == '__main__':
    unittest.main()
