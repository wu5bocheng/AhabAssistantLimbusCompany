import ast
import unittest
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]

def load_functions(path, names, ns):
    nodes = [n for n in ast.parse((ROOT / path).read_text()).body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), ns)
    return ns

class WeeklyHardOnceTests(unittest.TestCase):
    def test_weekly_pending_is_persistent_and_only_success_consumes(self):
        cfg = SimpleNamespace(auto_hard_mirror=True, auto_hard_mirror_once=True,
                              hard_mirror=False, hard_mirror_chance=0)
        snapshots = []
        cfg.set_value = lambda key, value: setattr(cfg, key, value)
        cfg.save = lambda **kw: snapshots.append((cfg.hard_mirror, cfg.hard_mirror_chance))
        reset = [True]
        ns = load_functions("tasks/mirror/weekly_policy.py",
                            {"prepare_auto_hard_mirror", "complete_auto_hard_mirror"},
                            dict(datetime=datetime, check_hard_mirror_time=lambda: reset[0],
                                 log=SimpleNamespace(info=lambda message: None)))
        prepare, complete = ns["prepare_auto_hard_mirror"], ns["complete_auto_hard_mirror"]
        prepare(cfg)
        self.assertEqual(snapshots[-1], (True, 1))
        reset[0] = False
        prepare(cfg) # restart after failure
        self.assertTrue(cfg.hard_mirror)
        complete(cfg)
        self.assertEqual(snapshots[-1], (False, 0))
        prepare(cfg)
        self.assertFalse(cfg.hard_mirror)
        reset[0] = True
        prepare(cfg)
        self.assertEqual(snapshots[-1], (True, 1))

    def test_reset_at_thursday_six_kst(self):
        tz = ZoneInfo("Asia/Seoul")
        real = datetime
        last = real(2026, 12, 23, 8, tzinfo=tz)
        class Clock(real):
            current = real(2026, 12, 24, 5, 59, tzinfo=tz)
            @classmethod
            def now(cls, tz=None):
                return cls.current
        ns = load_functions("utils/utils.py", {"check_hard_mirror_time"},
                            dict(datetime=Clock, time=time, timedelta=timedelta,
                                 ZoneInfo=ZoneInfo, cfg=SimpleNamespace(last_auto_change=last.timestamp())))
        self.assertFalse(ns["check_hard_mirror_time"]())
        Clock.current = real(2026, 12, 24, 6, tzinfo=tz)
        self.assertTrue(ns["check_hard_mirror_time"]())

    def test_rewards_override_for_all_hard_runs(self):
        source = (ROOT / "tasks/mirror/mirror.py").read_text()
        self.assertIn("self.weekly_hard_bonus = bool(self.hard_mode)", source)
        self.assertEqual(source.count("if cfg.no_weekly_bonuses and not self.weekly_hard_bonus:"), 2)
        self.assertEqual(source.count("if cfg.hard_mirror_single_bonuses and not self.weekly_hard_bonus:"), 2)

if __name__ == "__main__":
    unittest.main()
