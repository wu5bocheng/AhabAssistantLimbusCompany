import importlib
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
wd = importlib.import_module("farm_watchdog")
host = importlib.import_module("host_control")
rp = importlib.import_module("report_progress")


class RecoveryStateTest(unittest.TestCase):
    def farm(self):
        p = rp.Progress()
        p.consume(1000000, "开始进行所有任务", emit=False)
        p.consume(1001000, "AALC_MIRROR_BUDGET_V1 0 10", emit=False)
        p.consume(1002000, "AALC_MIRROR_BUDGET_V1 1 9", emit=False)
        p.consume(1003000, "已完成 1 次镜牢", emit=False)
        p.consume(1004000, "楼层识别结果：当前为第4层", emit=False)
        return p

    def test_repeated_battle_recognition_failure_is_not_progress(self):
        p = self.farm()
        for at in (1010, 1071, 1132):
            p.consume(at * 1000, "镜牢退出原因=battle-recognition-exhausted 楼层=4", emit=False)
            p.consume(at * 1000 + 1, "结束执行 一次战斗", emit=False)
            self.assertEqual(p.run["progress"], 1004)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            p.data.update(boot="boot", activity=1132)
            path.write_text(json.dumps(p.data))
            run = wd.read_run(path, "boot")
            self.assertIsNone(wd.classify(run, 1131))
            self.assertIn("battle-recognition", wd.classify(run, 1132, low_cpu=95).signals)
            self.assertIsNone(wd.classify(run, 1253, low_cpu=95))
            p.consume(1140000, "结束执行 一次战斗", emit=False)
            self.assertIsNone(p.run["problem"])
            self.assertEqual(p.run["progress"], 1140)
            path.write_text(json.dumps(p.data))
            self.assertIsNone(wd.classify(wd.read_run(path, "boot"), 1141))

    def test_restart_keeps_exact_remaining_rounds(self):
        p = self.farm()
        p.consume(1005000, "配置文件已加载，版本号：dev", emit=False)
        self.assertIsNone(p.run)
        self.assertEqual(p.data["farm_failure"]["run"]["budget"], [1, 9])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            p.data["boot"] = "boot"
            p.data["activity"] = 1004
            path.write_text(json.dumps(p.data))
            run = wd.read_run(path, "boot")
            self.assertEqual(run.request(True), (b"resume-mirror|9", 9))
            self.assertIn("workflow-error", wd.classify(run, 1006).signals)
        p.consume(1006000, "开始进行所有任务", emit=False)
        self.assertNotIn("farm_failure", p.data)

    def test_intentional_stop_does_not_create_recovery(self):
        p = self.farm()
        p.consume(1005000, "正在终止脚本线程", emit=False)
        p.consume(1006000, "配置文件已加载", emit=False)
        self.assertIsNone(p.run)
        self.assertNotIn("farm_failure", p.data)

    def test_paused_and_completed_runs_do_not_recover(self):
        for msg in ("操作将在下一次点击时暂停", "脚本任务已经完成"):
            p = self.farm()
            p.consume(1005000, msg, emit=False)
            p.consume(1006000, "配置文件已加载", emit=False)
            self.assertNotIn("farm_failure", p.data)

    def test_dashboard_distinguishes_idle_interrupted_and_active(self):
        p = self.farm()
        with patch.object(host, "aalc_app_open", return_value=True), patch.object(host, "checked_run", return_value=None), patch.object(host, "finished_log_event", return_value=None):
            self.assertEqual(host.aalc_status(), ("idle", None))
        with patch.object(host, "aalc_app_open", return_value=True), patch.object(host, "checked_run", return_value={**p.run, "interrupted": True}):
            self.assertEqual(host.aalc_status()[0], "needs-attention")

    def test_recovery_does_not_abort_when_reporter_restarts(self):
        now = int(time.time())
        old = wd.Run((now-100)*1000, now-100, now-10, 1, 4, "mirror", False, farm=True, budget=(1,9))
        resumed = wd.Run(now*1000, now, now+1, 0, 1, "mirror", False, farm=True, resume_limit=9)
        w = object.__new__(wd.Watchdog)
        w.reporter = Mock()
        w.resume_request = Mock(return_value=(b"resume-mirror|9",9))
        w.snapshot = Mock(side_effect=[wd.UNKNOWN, None, resumed])
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        with patch.object(wd, "execute", return_value=Mock(returncode=0)), patch.object(wd,"app_python",return_value=True), patch.object(wd,"recent_user_stop",return_value=False), patch.object(wd,"report_readiness"), patch.object(wd,"unit_active",return_value=True), patch.object(wd,"owns_ipc",return_value=True), patch.object(wd.time,"sleep"), patch.object(wd.socket,"create_connection",return_value=connection):
            outcome, _, accepted = w.recovery(old)
        self.assertEqual(outcome, "resumed")
        self.assertEqual(accepted, resumed.id)
        connection.sendall.assert_called_once_with(b"resume-mirror|9")


if __name__ == "__main__":
    unittest.main()
