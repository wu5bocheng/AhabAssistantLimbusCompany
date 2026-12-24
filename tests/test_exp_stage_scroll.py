"""EXP-only horizontal stage navigation tests (no game or input dependencies)."""
import ast
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

SOURCE = Path(__file__).resolve().parents[1] / "tasks/daily/luxcavation.py"
TREE = ast.parse(SOURCE.read_text())
NAMES = {"_exp_card_signature", "_exp_same_view", "_exp_scroll_to_highest"}


class FakeAuto:
    def __init__(self, pages, start=0, *, screenshot_failure=False, endless=False):
        self.pages, self.index = pages, start
        self.screenshot_failure, self.endless = screenshot_failure, endless
        self.swipes = []
        self.screenshot = self._image()

    def _image(self):
        image = Image.new("L", (1280, 720), 28)
        # Each page's artwork changes; button positions deliberately do not.
        draw = ImageDraw.Draw(image)
        for x in (260, 600, 940):
            draw.rectangle((x, 215, x + 95, 400),
                           fill=50 + (self.index * 53) % 200)
        return image

    def take_screenshot(self):
        if self.screenshot_failure:
            return None
        self.screenshot = self._image()
        return self.screenshot

    def mouse_to_blank(self):
        pass

    def mouse_drag(self, x, y, *, drag_time, dx, move_back):
        self.swipes.append(dx)
        if self.endless:
            self.index += 1
        else:
            self.index = max(0, min(len(self.pages) - 1, self.index + (1 if dx < 0 else -1)))

    def find_element(self, *args, **kwargs):
        return self.pages[self.index]


class StageScrollTests(unittest.TestCase):
    def execute(self, auto):
        ns = {
            "auto": auto, "ImageChops": ImageChops, "sleep": lambda _: None,
            "log": type("Logger", (), {"debug": lambda self, msg: None})(),
            "cannotOperateGameError": RuntimeError,
        }
        nodes = [node for node in TREE.body if (
            isinstance(node, ast.FunctionDef) and node.name in NAMES
        ) or (
            isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id.startswith("_EXP_")
        )]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), ns)
        return ns["_exp_scroll_to_highest"](auto.pages[auto.index])

    def test_scans_past_initial_identical_button_positions(self):
        points = [(374, 480), (1057, 479), (716, 479)]
        auto = FakeAuto([points, points, points])
        self.assertEqual(self.execute(auto), sorted(points, reverse=True))
        self.assertEqual(auto.index, 2)
        self.assertEqual(len(auto.swipes), 4)
        self.assertTrue(all(dx < 0 for dx in auto.swipes))

    def test_already_at_end(self):
        auto = FakeAuto([[(1057, 479)]])
        self.assertEqual(self.execute(auto), [(1057, 479)])
        self.assertEqual(len(auto.swipes), 2)

    def test_backtracks_from_locked_pages(self):
        auto = FakeAuto([[(716, 479)], [(374, 480)], [], []])
        self.assertEqual(self.execute(auto), [(374, 480)])
        self.assertEqual(auto.index, 1)
        self.assertEqual(sum(dx > 0 for dx in auto.swipes), 2)

    def test_screenshot_failure_never_selects(self):
        auto = FakeAuto([[(716, 479)]], screenshot_failure=True)
        with self.assertRaisesRegex(RuntimeError, "截图失败"):
            self.execute(auto)
        self.assertEqual(auto.swipes, [])

    def test_swipe_limit_fails_closed(self):
        auto = FakeAuto([[(716, 479)]], endless=True)
        with self.assertRaisesRegex(RuntimeError, "最右端"):
            self.execute(auto)
        self.assertEqual(len(auto.swipes), 16)


if __name__ == "__main__":
    unittest.main()
