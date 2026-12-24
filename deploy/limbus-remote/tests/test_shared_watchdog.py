import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

# Private infrastructure and public AALC deployment use the same watchdog.
root = Path(__file__).resolve().parents[1]
for candidate in (root / "host/runtime/watchdog", root / "host"):
    if (candidate / "farm_watchdog.py").exists():
        sys.path.insert(0, str(candidate))
        break
import farm_watchdog as wd  # noqa: E402


class SharedWatchdogTest(unittest.TestCase):
    def run_state(self, farm=False, paused=False):
        return wd.Run(id=1000000, start=1000, progress=1000, count=0, floor=None,
                      phase=None, paused=paused, activity=1000, farm=farm)

    def test_daily_uses_same_stall_thresholds_only_when_owned(self):
        r = self.run_state()
        self.assertIsNone(wd.classify(r, 1600))
        self.assertIn("no-logs", wd.classify(r, 1600, managed_daily=True).signals)
        self.assertIn("no-logs", wd.classify(self.run_state(farm=True), 1600).signals)
        self.assertIsNone(wd.classify(self.run_state(paused=True), 1600, managed_daily=True))

    def test_daily_unit_ownership_rejects_farm_and_old_run(self):
        u = wd.DailyUnit("active", "running", "success", 100_000_000, 0)
        self.assertTrue(u.running)
        self.assertTrue(u.owns(self.run_state(), 1000, 100))
        self.assertFalse(u.owns(self.run_state(farm=True), 1000, 100))
        self.assertFalse(u.owns(self.run_state(), 1010, 100))

    def test_completed_job_does_not_shutdown_new_manual_task(self):
        mono = time.monotonic()
        u = wd.DailyUnit("active", "exited", "success", int((mono-30)*1e6), int((mono-10)*1e6))
        w = object.__new__(wd.Watchdog)
        w.daily_done = None
        w.shutdown = Mock()
        now = int(time.time())
        w.snapshot = Mock(return_value=wd.Run(now*1000, now, now, 0, None, None, False))
        with patch.object(wd, "daily_unit", return_value=u):
            self.assertFalse(w.handle_daily_terminal(u, None))
        w.shutdown.assert_not_called()

    def test_success_requests_local_poweroff(self):
        mono = time.monotonic()
        u = wd.DailyUnit("active", "exited", "success", int((mono-30)*1e6), int((mono-10)*1e6))
        w = object.__new__(wd.Watchdog)
        w.daily_done = None
        w.snapshot = Mock(return_value=None)
        w.shutdown = Mock(return_value=True)
        w.daily_retry = Mock()
        with patch.object(wd, "daily_unit", return_value=u):
            self.assertTrue(w.handle_daily_terminal(u, None))
        w.shutdown.assert_called_once()
        w.daily_retry.assert_not_called()

    def test_retry_rejects_unsafe_daily_profile(self):
        w = object.__new__(wd.Watchdog)
        w.recover = True
        w.reporter = Mock()
        w.daily_retry_available = Mock(return_value=True)
        w.notify = Mock()
        u = wd.DailyUnit("failed", "failed", "exit-code", 1, 2)
        with patch.object(wd, "recent_user_stop", return_value=False), patch.object(wd, "app_python", return_value=False), patch.object(wd, "execute") as execute:
            self.assertFalse(w.daily_retry(u, lambda: True))
        execute.assert_not_called()
        w.notify.assert_not_called()

    def test_failed_job_retries_before_shutdown(self):
        mono = time.monotonic()
        u = wd.DailyUnit("failed", "failed", "exit-code", int((mono-30)*1e6), int((mono-10)*1e6))
        w = object.__new__(wd.Watchdog)
        w.daily_done = None
        w.snapshot = Mock(return_value=None)
        w.shutdown = Mock()
        w.daily_retry = Mock(return_value=True)
        with patch.object(wd, "daily_unit", return_value=u):
            self.assertTrue(w.handle_daily_terminal(u, None))
        w.daily_retry.assert_called_once()
        w.shutdown.assert_not_called()


if __name__ == "__main__":
    unittest.main()
