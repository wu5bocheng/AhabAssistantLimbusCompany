import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wallet"))
from wallet_report import build_report, describe  # noqa: E402 - standalone deployment test


class WalletReportTest(unittest.TestCase):
    def test_zero_is_not_missing(self):
        before = {"boxes": 0, "modules": 6, "enkephalin": 19, "enkephalin_cap": 125, "lunacy": 125833}
        after = {"boxes": 0, "modules": 7, "enkephalin": 3, "enkephalin_cap": 125, "lunacy": 125833}
        report = build_report(before, after)
        self.assertEqual(report["module_change"], 1)
        self.assertIn("脑啡肽盒：0 → 0", describe(report))
        self.assertIn("饼（模块）：6 → 7", describe(report))
        self.assertIn("未识别", describe(build_report({}, {})))

