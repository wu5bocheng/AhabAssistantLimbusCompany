"""The level-cap announcement is optional and must not accept unrelated prompts."""
import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


class LevelCapPopupTests(unittest.TestCase):
    def setUp(self):
        self.auto = Mock()
        self.auto.screenshot = SimpleNamespace(size=(1280, 720))
        self.auto.find_element.return_value = (605, 535)
        self.log = Mock()
        nodes = [node for node in ast.parse(
            (ROOT / "tasks/base/retry.py").read_text()).body
                 if isinstance(node, ast.FunctionDef) and node.name == "dismiss_level_cap_popup"]
        ns = dict(auto=self.auto, re=re, log=self.log, sleep=lambda _: None)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "retry.py", "exec"), ns)
        self.dismiss = ns["dismiss_level_cap_popup"]

    def test_absent_skips_without_click_or_ocr(self):
        self.auto.find_element.return_value = None
        self.assertFalse(self.dismiss())
        self.auto.get_text_from_screenshot.assert_not_called()
        self.auto.mouse_click.assert_not_called()

    def test_unrelated_confirm_skipped(self):
        self.auto.get_text_from_screenshot.return_value = ["Confirm Purchase"]
        self.assertFalse(self.dismiss())
        self.auto.mouse_click.assert_not_called()

    def test_announcement_dismissed(self):
        self.auto.get_text_from_screenshot.return_value = ["60 > 65", "Identity Max Lv. Expanded"]
        self.assertTrue(self.dismiss())
        self.auto.mouse_click.assert_called_once_with(605, 535)

    def test_observed_ocr_v_read_as_u(self):
        self.auto.get_text_from_screenshot.return_value = ["60~65", "Identity Max Lu. Expanded"]
        self.assertTrue(self.dismiss())
        self.auto.mouse_click.assert_called_once_with(605, 535)


if __name__ == "__main__":
    unittest.main()
