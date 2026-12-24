import ast
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("daily_lux_ledger", ROOT / "module/daily_lux_ledger.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
DailyLuxLedger, server_day = module.DailyLuxLedger, module.server_day


class DailyLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "daily.sqlite3"
        self.today = "2026-12-24"
        self.ledger = DailyLuxLedger(self.path, lambda: self.today)

    def test_reset_at_06_kst(self):
        self.assertEqual(server_day(datetime(2026, 12, 24, 20, 59, tzinfo=timezone.utc)), "2026-12-24")
        self.assertEqual(server_day(datetime(2026, 12, 24, 21, tzinfo=timezone.utc)), "2026-12-25")

    def test_restart_and_pending(self):
        exp = self.ledger.reserve("EXP", 1)
        self.ledger.confirm(exp, "EXP")
        self.ledger.confirm(exp, "EXP")
        self.ledger.reserve("thread", 3)  # interrupted after starting
        reopened = DailyLuxLedger(self.path, lambda: self.today)
        self.assertIsNone(reopened.reserve("EXP", 1))
        self.assertEqual(reopened.progress("thread"), (0, 1))
        reopened.reconcile_existing("thread")
        for _ in range(2):
            token = reopened.reserve("thread", 3)
            reopened.confirm(token, "thread")
        self.assertIsNone(reopened.reserve("thread", 3))
        self.assertEqual(reopened.progress("thread"), (3, 0))
        self.today = "2026-12-25"
        self.assertEqual(reopened.progress("EXP"), (0, 0))
        self.assertIsNotNone(reopened.reserve("EXP", 1))

    def test_atomic_reservation_and_failure(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            tokens = list(pool.map(lambda _: self.ledger.reserve("thread", 3), range(8)))
        self.assertEqual(sum(t is not None for t in tokens), 3)
        self.assertEqual(self.ledger.progress("thread"), (0, 3))
        with self.assertRaises(ValueError):
            self.ledger.confirm(next(t for t in tokens if t), "EXP")
        self.assertIsNone(self.ledger.reserve("thread", 3))

    def test_settlement_commits_before_cleanup_and_unknown_is_reserved(self):
        path = ROOT / "tasks/base/script_task_scheme.py"
        tree = ast.parse(path.read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "onetime_EXP_process")
        node.decorator_list = []
        class Failure(Exception):
            pass
        def cleanup_fail():
            raise Failure("menu")
        def fight(**kwargs):
            kwargs["on_lux_settlement"](None)
        ns = dict(cfg=SimpleNamespace(targeted_teaming_EXP=False, daily_teams=1),
                  EXP_luxcavation=lambda *_: None, select_battle_team=lambda *_: True,
                  back_init_menu=cleanup_fail, make_enkephalin_module=lambda: None,
                  log=SimpleNamespace(info=lambda *_: None),
                  cannotOperateGameError=Failure, unableToFindTeamError=Failure,
                  battle=SimpleNamespace(to_battle=lambda: True, fight=fight))
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), ns)
        with self.assertRaisesRegex(Failure, "menu"):
            ns["onetime_EXP_process"](ledger=self.ledger, target=1)
        self.assertEqual(self.ledger.progress("EXP"), (1, 0))
        self.today = "2026-12-25"
        ns["battle"].fight = lambda **kwargs: None
        with self.assertRaises(Failure):
            ns["onetime_EXP_process"](ledger=self.ledger, target=1)
        self.assertEqual(self.ledger.progress("EXP"), (0, 1))
        self.assertIsNone(self.ledger.reserve("EXP", 1))
        self.today = "2026-12-26"
        ns["battle"].fight = lambda **kwargs: kwargs["on_lux_settlement"]("thread")
        with self.assertRaises(Failure):
            ns["onetime_EXP_process"](ledger=self.ledger, target=1)
        self.assertEqual(self.ledger.progress("EXP"), (0, 1))

    def test_wrapper_runs_only_remaining(self):
        path = ROOT / "tasks/base/script_task_scheme.py"
        tree = ast.parse(path.read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "Daily_task_wrapper")
        calls = []

        def process(kind):
            def run(count, *, ledger, target):
                self.assertEqual(count, 1)
                token = ledger.reserve(kind, target)
                ledger.confirm(token, kind)
                calls.append(kind)
                return True
            return run

        ns = dict(cfg=SimpleNamespace(set_EXP_count=1, set_thread_count=3),
                  back_init_menu=lambda: None, make_enkephalin_module=lambda: None,
                  log=SimpleNamespace(info=lambda *_: None),
                  onetime_EXP_process=process("EXP"), onetime_thread_process=process("thread"))
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), ns)
        wrapper = ns["Daily_task_wrapper"]
        self.ledger.reserve("thread", 3)
        wrapper(ledger=self.ledger)()
        wrapper(ledger=self.ledger)()
        self.assertEqual(calls, ["EXP", "thread", "thread"])
        self.assertEqual(self.ledger.progress("thread"), (2, 1))


if __name__ == "__main__":
    unittest.main()
