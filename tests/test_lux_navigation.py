"""Luxcavation navigation regressions without game or input dependencies."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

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

    def __init__(self, kind):
        self.screen = kind
        self.clicks = []
        self.hovering = False
        self.enter_reads = 0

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
            if not self.hovering:
                points.append((807, 524))
            return points
        return None

    def mouse_click(self, x, y):
        self.clicks.append((x, y))
        if self.screen == "thread":
            self.screen = "thread levels"
            self.hovering = True
        else:
            self.screen = "team"

    def mouse_to_blank(self):
        self.hovering = False


class NavigationTests(unittest.TestCase):
    def run_navigation(self, auto, name, levels=None):
        nodes = [node for node in TREE.body if isinstance(node, ast.FunctionDef)]
        ns = {
            "auto": auto, "sleep": lambda _: None, "cannotOperateGameError": RuntimeError,
            "cfg": SimpleNamespace(set_win_size=1440), "log": SimpleNamespace(debug=lambda _: None),
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), ns)
        if levels is not None:
            ns["_selected_level"] = lambda kind, pos: levels[kind, pos]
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
