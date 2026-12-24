import importlib.util
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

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

    def test_legacy_successes_are_unverified_without_refunding_slots(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE attempts (id TEXT PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL,
                          confirmed INTEGER NOT NULL DEFAULT 0,
                          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("INSERT INTO attempts (id,day,kind,confirmed) VALUES ('legacy',?,'thread',1)", (self.today,))
        self.assertEqual(self.ledger.tally("thread"), (0, 0, 1))
        self.assertIsNone(self.ledger.reserve("thread", 1))

    def test_defeat_consumes_a_slot_but_cannot_become_a_win(self):
        token = self.ledger.reserve("thread", 1)
        self.ledger.record(token, "thread", "defeat")
        self.assertEqual(self.ledger.tally("thread"), (0, 1, 0))
        self.assertIsNone(self.ledger.reserve("thread", 1))
        with self.assertRaises(ValueError):
            self.ledger.confirm(token, "thread")


if __name__ == "__main__":
    unittest.main()
