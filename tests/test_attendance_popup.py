import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[1] / "tasks/base/attendance.py"


class AttendanceTests(unittest.TestCase):
    def run_popup(self, texts, size=(1280, 720)):
        clicks = []
        auto = SimpleNamespace(screenshot=SimpleNamespace(size=size),
                               get_text_from_screenshot=lambda region: texts,
                               mouse_click=lambda x, y: clicks.append((x, y)))
        node = next(n for n in ast.parse(SOURCE.read_text()).body if isinstance(n, ast.FunctionDef))
        ns = dict(auto=auto, re=re, log=SimpleNamespace(info=lambda *_: None), sleep=lambda _: None)
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), ns)
        return ns["dismiss_attendance_popup"](), clicks

    def test_recognized_attendance_panel_closes(self):
        found, clicks = self.run_popup(["Christmas Attendance Check Euent",
                                        "Collect more attendance checks during the event"])
        self.assertTrue(found)
        self.assertEqual(clicks, [(1156, 161)])

    def test_does_not_click_unrelated_panel(self):
        for texts in ([], ["Drive", "Luxcavation"], ["You may spend 130 Paid Lunacy"],
                      ["Attendance Check Event"]):
            with self.subTest(texts=texts):
                self.assertEqual(self.run_popup(texts), (False, []))
