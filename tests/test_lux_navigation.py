"""Luxcavation navigation regressions without game or input dependencies."""
import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "tasks/daily/luxcavation.py"

class FakeAuto:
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

class NavigationTests(unittest.TestCase):
    def run_navigation(self, auto, name):
        node = next(n for n in ast.parse(SOURCE.read_text()).body
                    if isinstance(n, ast.FunctionDef) and n.name == name)
        ns = {"auto": auto, "sleep": lambda _: None, "cannotOperateGameError": RuntimeError}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), ns)
        ns[name]()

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
