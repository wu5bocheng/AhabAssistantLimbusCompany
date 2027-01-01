"""Luxcavation navigation regressions without game or input dependencies."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

from module.lux_run import MIN_THREAD_LEVEL

SOURCE = Path(__file__).resolve().parents[1] / "tasks/daily/luxcavation.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))


class FakeAuto:
    screenshot = SimpleNamespace(size=(1280, 720))

    def __init__(self, can_enter):
        self.can_enter = can_enter
        self.entered = False
        self.escapes = 0
        self.frames = 0

    def take_screenshot(self):
        self.frames += 1
        return object()

    def find_element(self, name, **kwargs):
        if name == "teams/identify_assets.png":
            return self.entered
        return name in ("home/first_prompt_assets.png", "home/back_assets.png")

    def click_element(self, name):
        if name == "luxcavation/thread_assets.png" and self.can_enter:
            self.entered = True
            return True
        return False

    def key_press(self, key):
        self.escapes += 1


class DefaultPageAuto:
    """Only clicks can advance from the default stage list to team selection."""

    screenshot = SimpleNamespace(size=(1280, 720), width=1280)

    def __init__(self, kind, *, stage_click_works=True, missing_highest=False):
        self.screen = kind
        self.clicks = []
        self.hovering = False
        self.enter_reads = 0
        self.stage_click_works = stage_click_works
        self.missing_highest = missing_highest

    def take_screenshot(self):
        return self.screenshot

    def find_element(self, name, **kwargs):
        if name == "teams/identify_assets.png":
            return self.screen == "team"
        if self.screen == "EXP" and name == "luxcavation/exp_enter.png":
            points = [(374, 480), (1057, 479), (716, 479)]
            return points if kwargs.get("find_type") == "image_with_multiple_targets" else points[0]
        if self.screen == "thread":
            if name == "luxcavation/thread_scroll_bar.png":
                raise AssertionError("Check the outer Enter before looking for the level list")
            if name == "luxcavation/thread_enter_up80_assets.png":
                return (488, 446)
            if name == "luxcavation/thread_enter_assets.png":
                self.enter_reads += 1
                return None if self.enter_reads == 1 else (433, 491)
        if self.screen == "thread levels" and name == "luxcavation/thread_consume.png":
            points = [(807, 422), (807, 319)]
            if not self.hovering and not self.missing_highest:
                points.append((807, 524))
            return points
        return None

    def mouse_click(self, x, y):
        self.clicks.append((x, y))
        if self.screen == "thread":
            self.screen = "thread levels"
            self.hovering = True
        elif self.stage_click_works:
            self.screen = "team"

    def mouse_to_blank(self):
        self.hovering = False


class NavigationTests(unittest.TestCase):
    def run_navigation(self, auto, name, levels=None, ocr_entries=None):
        nodes = [node for node in TREE.body if isinstance(node, ast.FunctionDef)]
        ns = {
            "auto": auto, "sleep": lambda _: None, "cannotOperateGameError": RuntimeError,
            "cfg": SimpleNamespace(set_win_size=1440), "log": SimpleNamespace(debug=lambda _: None),
            "MIN_THREAD_LEVEL": MIN_THREAD_LEVEL,
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), ns)
        ns["_thread_ocr_entries"] = ocr_entries or (lambda: [])
        if levels is not None:
            ns["_selected_level"] = lambda kind, pos: levels(kind, pos) if callable(levels) else levels[kind, pos]
        return ns[name]()

    def test_exp_enters_rightmost_stage_without_moving_default_page(self):
        auto = DefaultPageAuto("EXP")
        levels = {("EXP", (374, 480)): 48, ("EXP", (716, 479)): 53, ("EXP", (1057, 479)): 58}
        self.assertEqual(self.run_navigation(auto, "EXP_luxcavation", levels), 58)
        self.assertEqual(auto.clicks, [(1057, 479)])

    def test_thread_enters_bottom_stage_without_moving_default_list(self):
        auto = DefaultPageAuto("thread")
        levels = {("thread", (807, 319)): 40, ("thread", (807, 422)): 50, ("thread", (807, 524)): 60}
        self.assertEqual(self.run_navigation(auto, "thread_luxcavation", levels), 60)
        self.assertEqual(auto.clicks, [(462, 491), (817, 488)])

    def test_thread_tab_beats_generic_escape(self):
        auto = FakeAuto(True)
        with self.assertRaisesRegex(RuntimeError, "没有已核实"):
            self.run_navigation(auto, "thread_luxcavation")
        self.assertTrue(auto.entered)
        self.assertEqual(auto.escapes, 0)

    def test_escape_loop_is_bounded_for_both_modes(self):
        for name in ("EXP_luxcavation", "thread_luxcavation"):
            with self.subTest(name=name):
                auto = FakeAuto(False)
                with self.assertRaisesRegex(RuntimeError, "重试超限"):
                    self.run_navigation(auto, name)
                self.assertEqual(auto.frames, 60)
                self.assertEqual(auto.escapes, 60)

    def test_thread_never_clicks_lv50_if_highest_missing(self):
        auto = DefaultPageAuto("thread", missing_highest=True)
        levels = {("thread", (807, 319)): 40, ("thread", (807, 422)): 50}
        with self.assertRaisesRegex(RuntimeError, "拒绝降级"):
            self.run_navigation(auto, "thread_luxcavation", levels)
        self.assertEqual(auto.clicks, [(462, 491)])

    def test_thread_ocr_recovers_missing_highest_cost_icon(self):
        auto = DefaultPageAuto("thread", missing_highest=True)
        levels = {("thread", (807, 319)): 40, ("thread", (807, 422)): 50, ("thread", (808, 524)): 60}
        self.assertEqual(self.run_navigation(auto, "thread_luxcavation", levels, lambda: [(808, 524)]), 60)
        self.assertEqual(auto.clicks, [(462, 491), (818, 488)])

    def test_thread_ocr_pairs_enter_only_with_same_row(self):
        node = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "_thread_ocr_entries")
        def box(x, y):
            # Local coordinates after the 2x crop of a 1280x720 frame.
            x, y = 2 * (x - 410), 2 * (y - 230)
            return [(x-8,y-8),(x+8,y-8),(x+8,y+8),(x-8,y+8)]
        result = SimpleNamespace(
            txts=["Difficulty Lv40", "Enter", "Difficulty Lv50", "Enter", "Difficulty Lv6O", "Enter", "Enter"],
            boxes=[box(x,y) for x,y in [(565,261),(818,261),(565,364),(818,364),(565,466),(818,466),(818,530)]],
            scores=[.99]*7,
        )
        crop = SimpleNamespace(width=465, height=300, resize=lambda _: None)
        auto = SimpleNamespace(screenshot=SimpleNamespace(size=(1280,720), crop=lambda _: crop))
        from module.lux_run import read_lux_level
        ns = {"auto":auto, "ocr":SimpleNamespace(run=lambda _: result), "read_lux_level":read_lux_level,
              "log":SimpleNamespace(debug=lambda *a, **kw: None)}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), ns)
        self.assertEqual(ns["_thread_ocr_entries"](), [(808,297),(808,400),(808,502)])

    def test_thread_highest_disappears_after_failed_click(self):
        class LostHighestAuto(DefaultPageAuto):
            def mouse_click(self, x, y):
                super().mouse_click(x, y)
                if self.screen == "thread levels" and len(self.clicks) == 2:
                    self.missing_highest = True

        auto = LostHighestAuto("thread", stage_click_works=False)
        levels = {("thread", (807, 319)): 40, ("thread", (807, 422)): 50, ("thread", (807, 524)): 60}
        with self.assertRaisesRegex(RuntimeError, "拒绝降级"):
            self.run_navigation(auto, "thread_luxcavation", levels)
        self.assertEqual(auto.clicks, [(462, 491), (817, 488)])

    def test_thread_failed_highest_click_retries_only_highest(self):
        auto = DefaultPageAuto("thread", stage_click_works=False)
        levels = {("thread", (807, 319)): 40, ("thread", (807, 422)): 50, ("thread", (807, 524)): 60}
        with self.assertRaisesRegex(RuntimeError, "拒绝降级"):
            self.run_navigation(auto, "thread_luxcavation", levels)
        self.assertEqual(auto.clicks, [(462, 491)] + [(817, 488)] * 3)

    def test_thread_unknown_bottom_level_never_clicks(self):
        auto = DefaultPageAuto("thread")
        levels = {("thread", (807, 319)): 40, ("thread", (807, 422)): 50, ("thread", (807, 524)): None}
        with self.assertRaisesRegex(RuntimeError, "拒绝降级"):
            self.run_navigation(auto, "thread_luxcavation", levels)
        self.assertEqual(auto.clicks, [(462, 491)])

    def test_thread_transient_ocr_retries_until_two_agree(self):
        auto = DefaultPageAuto("thread")
        bottom = iter([None, 50, 65, 65])
        def levels(kind, pos):
            return next(bottom) if pos[1] == 524 else {319: 40, 422: 50}[pos[1]]
        self.assertEqual(self.run_navigation(auto, "thread_luxcavation", levels), 65)
        self.assertEqual(auto.clicks, [(462, 491), (817, 488)])

    def test_thread_does_not_click_inconsistent_highest_row(self):
        auto = DefaultPageAuto("thread")
        levels = {("thread", (807, 319)): 40, ("thread", (807, 422)): 65, ("thread", (807, 524)): 60}
        with self.assertRaisesRegex(RuntimeError, "拒绝降级"):
            self.run_navigation(auto, "thread_luxcavation", levels)
        self.assertEqual(auto.clicks, [(462, 491)])

