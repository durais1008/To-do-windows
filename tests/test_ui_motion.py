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


if __name__ == '__main__':
    unittest.main()
