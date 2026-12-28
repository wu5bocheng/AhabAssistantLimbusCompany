import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

source = Path(__file__).resolve().parents[1] / "tasks/mirror/mirror.py"
tree = ast.parse(source.read_text())
parse = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "parse_lobby_toggle")
mirror = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Mirror")
ensure = next(n for n in mirror.body if isinstance(n, ast.FunctionDef) and n.name == "ensure_standard_lobby")

class LobbyTests(unittest.TestCase):
    def test_ocr_only_explicit_state(self):
        ns = {"re": re}
        exec(compile(ast.Module(body=[parse], type_ignores=[]), str(source), "exec"), ns)
        f = ns["parse_lobby_toggle"]
        self.assertEqual(f(["平行叠加模式：ON"]), "on")
        self.assertEqual(f(["OFF"]), "off")
        self.assertIsNone(f(["unknown"]))
        self.assertIsNone(f(["ON", "OFF"]))

    def test_switch_once_and_confirm(self):
        clicks = []
        states = iter(["on", "off"])
        auto = SimpleNamespace(take_screenshot=lambda: True, click_element=lambda x: clicks.append(x) or True)
        ns = dict(auto=auto, sleep=lambda _: None, log=SimpleNamespace(info=lambda _: None),
                  cannotOperateGameError=RuntimeError)
        exec(compile(ast.Module(body=[ensure], type_ignores=[]), str(source), "exec"), ns)
        ns["ensure_standard_lobby"](SimpleNamespace(hard_mode=True, lobby_toggle_state=lambda: next(states)))
        self.assertEqual(len(clicks), 1)

    def test_hard_run_keeps_infinity_off(self):
        clicks = []
        auto = SimpleNamespace(take_screenshot=lambda: True, click_element=lambda x: clicks.append(x) or True)
        ns = dict(auto=auto, sleep=lambda _: None, log=SimpleNamespace(info=lambda _: None),
                  cannotOperateGameError=RuntimeError)
        exec(compile(ast.Module(body=[ensure], type_ignores=[]), str(source), "exec"), ns)
        ns["ensure_standard_lobby"](SimpleNamespace(hard_mode=True, lobby_toggle_state=lambda: "off"))
        self.assertEqual(clicks, [])

    def test_unknown_does_not_toggle(self):
        clicks = []
        auto = SimpleNamespace(take_screenshot=lambda: True, click_element=lambda x: clicks.append(x) or True)
        ns = dict(auto=auto, sleep=lambda _: None, log=SimpleNamespace(info=lambda _: None),
                  cannotOperateGameError=RuntimeError)
        exec(compile(ast.Module(body=[ensure], type_ignores=[]), str(source), "exec"), ns)
        with self.assertRaises(RuntimeError):
            ns["ensure_standard_lobby"](SimpleNamespace(hard_mode=False, lobby_toggle_state=lambda: None))
        self.assertEqual(clicks, [])

if __name__ == "__main__":
    unittest.main()
