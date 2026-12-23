#!/usr/bin/env python3
"""Watch an active AALC Mirror Dungeon run independently of the GUI."""

import argparse
import json
import os
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

INTERVAL = 15
LOW_CPU = 50
LOW_WINDOW = 600
SILENCE_WINDOW = 600
PROGRESS_WINDOW = 1800
ERROR_WINDOW = 300
ERROR_FRESH = 60
FAILURE_FRESH = 240
RECOVERY_TIMEOUT = 300
APP = "aalc-lab-app.service"
REPORTER = "aalc-discord-progress.service"
ROOT = Path("/opt/aalc-lab/source")
REPORT = Path("/var/lib/aalc-discord-progress/state.json")
LEDGER = Path("/var/lib/aalc-farm-watchdog/state.json")
HEARTBEAT = Path("/run/aalc-farm-watchdog/heartbeat")
LOG = ROOT / "logs/debugLog.log"
PYTHON = ROOT / ".venv/bin/python"
UNKNOWN = object()


@dataclass(frozen=True)
class Run:
    id: int
    start: int
    progress: int
    count: int
    floor: int | None
    phase: str | None
    paused: bool
    activity: float = 0
    farm: bool = False
    problem: tuple[str, int, int] | None = None
    budget: tuple[int, int] | None = None
    settling: bool = False
    resume_limit: int | None = None
    failed_at: int | None = None

    @property
    def farming(self):
        return self.farm or self.phase == "mirror"

    @property
    def key(self):
        return (self.id, self.progress, self.count, self.floor, self.phase, self.farming, self.paused,
                self.budget, self.settling, self.resume_limit, self.failed_at)

    def request(self, bounded_start_supported):
        if not self.farming or self.paused:
            return None
        if self.budget is not None and not self.settling:
            completed, remaining = self.budget
            if remaining == 0:
                return None
            if bounded_start_supported and self.count <= completed and 1 <= remaining <= 9999:
                return f"resume-mirror|{remaining}".encode("ascii"), remaining
        # If a checkpoint is unavailable, use the configured farm count. The
        # new command still blocks other tasks and clamps to the saved count.
        return (b"resume-mirror|9999", 9999) if bounded_start_supported else (b"start", None)


@dataclass(frozen=True)
class Stall:
    signals: tuple[str, ...]
    cpu: float | None = None

    def describe(self):
        labels = {
            "low-cpu": f"CPU 连续 10 分钟低于 50%（最新 {self.cpu or 0:.1f}%），且没有进度。",
            "no-logs": "10 分钟没有新日志，同时没有刷牢进度。",
            "no-progress": "30 分钟没有识别到刷牢进度。",
            "capture": "持续 5 分钟无法获取游戏窗口或截图，同时没有刷牢进度。",
            "network-retry": "持续 5 分钟出现游戏网络错误，同时没有刷牢进度。",
            "device": "持续 5 分钟无法连接游戏设备，同时没有刷牢进度。",
            "workflow-error": "AALC 的镜牢任务异常退出，未收到正常结束。",
        }
        return "\n".join(labels[signal] for signal in self.signals)


def classify(run, wall, low_cpu=None):
    if not isinstance(run, Run) or run.paused or not run.farming:
        return None
    if run.failed_at is not None:
        return Stall(("workflow-error",)) if 0 <= wall - run.failed_at <= FAILURE_FRESH else None
    age = wall - run.progress
    signals = []
    if low_cpu is not None and low_cpu < LOW_CPU and age >= LOW_WINDOW:
        signals.append("low-cpu")
    if age >= SILENCE_WINDOW and wall - max(run.start, run.activity) >= SILENCE_WINDOW:
        signals.append("no-logs")
    if age >= PROGRESS_WINDOW:
        signals.append("no-progress")
    if run.problem and age >= ERROR_WINDOW:
        kind, first, last = run.problem
        if kind in {"capture", "network-retry", "device"} and last - first >= ERROR_WINDOW and 0 <= wall - last <= ERROR_FRESH:
            signals.append(kind)
    return Stall(tuple(signals), low_cpu) if signals else None


def read_run(path, boot):
    try:
        with path.open("rb") as stream:
            data = json.loads(stream.read(131072))
        if data["boot"] != boot:
            return UNKNOWN
        raw = data["run"]
        failed_at = None
        if raw is None and isinstance(failure := data.get("farm_failure"), dict):
            raw = failure["run"]
            failed_at = failure["at"]
        if raw is None:
            return None
        if not all(type(raw[k]) is int for k in ("id", "start", "progress", "count")):
            return UNKNOWN
        if not (0 < raw["start"] <= raw["progress"] and raw["id"] // 1000 == raw["start"] and raw["count"] >= 0):
            return UNKNOWN
        if failed_at is not None and (type(failed_at) is not int or failed_at < raw["progress"]):
            return UNKNOWN
        if type(raw["paused"]) is not bool or (raw["floor"] is not None and type(raw["floor"]) is not int):
            return UNKNOWN
        activity = data["activity"]
        farm = raw.get("farm", False)
        settling = raw.get("settling", raw["phase"] == "rewards" and farm)
        resume_limit = raw.get("resume_limit")
        if (type(activity) not in (int, float) or type(farm) is not bool or type(settling) is not bool
                or resume_limit is not None and (type(resume_limit) is not int or not 1 <= resume_limit <= 9999)):
            return UNKNOWN
        problem = None
        if isinstance(row := raw.get("problem"), dict):
            kind, first, last = (row.get(key) for key in ("kind", "first", "last"))
            if isinstance(kind, str) and type(first) is int and type(last) is int and raw["start"] <= first <= last:
                problem = (kind, first, last)
        budget = None
        if not raw.get("budget_invalid") and isinstance(plan := raw.get("budget"), list) and len(plan) == 2:
            if all(type(value) is int and value >= 0 for value in plan) and 1 <= sum(plan) <= 9999:
                budget = tuple(plan)
        return Run(
            **{key: raw[key] for key in ("id", "start", "progress", "count", "floor", "phase", "paused")},
            activity=activity, farm=farm, problem=problem,
            budget=budget, settling=settling, resume_limit=resume_limit, failed_at=failed_at,
        )
    except (OSError, ValueError, TypeError, KeyError):
        return UNKNOWN


def cpu_ticks():
    try:
        with open("/proc/stat", encoding="ascii") as stream:
            row = stream.readline().split()
        if row[0] == "cpu" and len(row) >= 9:
            return tuple(map(int, row[1:9]))
    except (OSError, ValueError, IndexError):
        pass
    return None


def utilization(previous, current):
    if previous is None or current is None:
        return None
    delta = [b - a for a, b in zip(previous, current, strict=True)]
    total = sum(delta)
    if min(delta) < 0 or total <= 0:
        return None
    return 100 * (total - delta[3] - delta[4]) / total


class LowCpuStreak:
    def __init__(self):
        self.last = None
        self.since = None
        self.key = None

    def observe(self, now, wall, ticks, run):
        prev, self.last = self.last, (now, ticks)
        key = run.key if run and run.farming and not run.paused else None
        elapsed = now - prev[0] if prev else 0
        percent = utilization(prev[1], ticks) if prev else None
        if key is None or key != self.key or not 0 < elapsed <= 2 * INTERVAL:
            self.key, self.since = key, None
            return None
        if percent is None or percent >= LOW_CPU:
            self.since = None
            return None
        if self.since is None:
            self.since = prev[0]
        if now - self.since >= LOW_WINDOW and wall - run.progress >= LOW_WINDOW:
            return percent
        return None


CHECK_PROFILE = """
import sys
from ruamel.yaml import YAML
with open(sys.argv[1], encoding="utf-8") as cfg:
    profile = YAML(typ="safe").load(cfg)
assert profile.get("mirror") is True
assert profile.get("simulator", False) is False
assert all(profile.get(x) is False for x in ("daily_task", "get_reward", "buy_enkephalin"))
assert profile.get("skip_enkephalin") is True
"""

STOP_GAME = """
import importlib.util
import sys
import logging
s = importlib.util.spec_from_file_location("proton_session", sys.argv[1])
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
assert m.ProtonSession("1973530", "LimbusCompany.exe").stop(logging.getLogger("farm-recovery"))
"""


def execute(*args, timeout=20):
    return subprocess.run(args, check=False, capture_output=True, text=True, timeout=timeout)


def app_python(code, path):
    return execute(
        "/usr/sbin/runuser", "-u", "aalclab", "--", "/usr/bin/env",
        "HOME=/home/aalclab", "PYTHONDONTWRITEBYTECODE=1", "PYTHONNOUSERSITE=1",
        str(PYTHON), "-c", code, str(path), timeout=24,
    ).returncode == 0


def unit_active(unit):
    return execute("/usr/bin/systemctl", "is-active", "--quiet", unit, timeout=6).returncode == 0


def owns_ipc():
    listeners = execute("/usr/bin/ss", "-lntHp", "sport = :62333", timeout=6)
    pids = re.findall(r"pid=(\d+)", listeners.stdout) if listeners.returncode == 0 else []
    if len(pids) != 1 or "127.0.0.1:62333" not in listeners.stdout:
        return False
    try:
        return f"/system.slice/{APP}" in Path(f"/proc/{pids[0]}/cgroup").read_text()
    except OSError:
        return False


def recent_user_stop(since, parse):
    """An explicit stop or completion takes precedence over recovery actions."""
    for path in (LOG, LOG.with_suffix(".log.1")):
        try:
            with path.open("rb") as stream:
                stream.seek(max(0, os.fstat(stream.fileno()).st_size - 3_000_000))
                for line in stream:
                    marker = parse(line.decode("utf-8", "replace").rstrip())
                    if marker and marker[0] / 1000 >= since and marker[1].startswith(
                        ("正在终止脚本线程", "脚本任务已经完成", "操作将在下一次点击时暂停", "AALC 已暂停")
                    ):
                        return True
        except FileNotFoundError:
            continue
        except OSError:
            return True
    return False


def report_readiness(ready):
    if not ready:
        HEARTBEAT.unlink(missing_ok=True)
        return
    if not HEARTBEAT.exists():
        HEARTBEAT.touch(mode=0o644)
        HEARTBEAT.chmod(0o644)
    else:
        os.utime(HEARTBEAT)


class Watchdog:
    def __init__(self, boot, reporter, *, recover=True):
        self.boot = boot
        self.reporter = reporter
        self.delivery = reporter.DiscordDelivery()
        self.recover = recover
        self.streak = LowCpuStreak()
        self.acted = None
        self.suspect = None
        try:
            with LEDGER.open("rb") as stream:
                state = json.load(stream)
            self.recovery_used = state.get("boot") == boot and state.get("used") is True
        except (ValueError, OSError):
            self.recovery_used = False

    def snapshot(self):
        return read_run(REPORT, self.boot) if unit_active(REPORTER) else UNKNOWN

    def notify(self, text):
        print(text, flush=True)
        for attempt in range(2):
            try:
                self.delivery.post(text, f"alert:no-progress:{int(time.time())}")
                return True
            except Exception as exc:
                print(f"Discord delivery failed ({type(exc).__name__}, attempt {attempt + 1})", flush=True)
        return False

    def eligible(self, run):
        return (
            self.recover and not self.recovery_used and self.resume_request(run) is not None
            and unit_active(APP) and owns_ipc()
            and app_python(CHECK_PROFILE, ROOT / "config.yaml")
        )

    @staticmethod
    def resume_request(run):
        return run.request((ROOT / "module/mirror_resume.py").is_file())

    def persist_attempt(self):
        temp = LEDGER.with_suffix(".next")
        temp.write_text(json.dumps({"boot": self.boot, "used": True}), encoding="utf-8")
        temp.replace(LEDGER)
        self.recovery_used = True

    def recovery(self, old):
        started = time.time()
        request = self.resume_request(old)
        if request is None:
            return "interrupted", started, None
        payload, expected_limit = request
        stopping = execute("/usr/bin/systemctl", "stop", APP, timeout=32).returncode == 0
        if not stopping:
            return "interrupted", started, None
        try:
            cleared = app_python(STOP_GAME, ROOT / "module/game_and_screen/proton_session.py")
        finally:
            execute("/usr/bin/systemctl", "start", APP, timeout=32)
        if not cleared:
            return "failed", started, None
        end = time.monotonic() + RECOVERY_TIMEOUT
        sent = None
        accepted = None
        while time.monotonic() < end:
            current = self.snapshot()
            report_readiness(current is not UNKNOWN)
            if current is UNKNOWN:
                return "interrupted", started, accepted
            if current and (current.paused or current.id != old.id and (
                not sent or not int(sent) <= current.start <= int(sent) + 25
                or accepted is not None and current.id != accepted
            )):
                return "interrupted", started, accepted
            if recent_user_stop(started, self.reporter.parse):
                return "interrupted", started, accepted
            if current and current.id != old.id:
                if expected_limit is not None and current.resume_limit != expected_limit:
                    if current.resume_limit is not None or current.farming or current.failed_at is not None:
                        return "interrupted", started, accepted
                else:
                    accepted = current.id
                    if current.failed_at is not None:
                        return "failed", started, accepted
                    if current.phase == "mirror" and current.floor is not None and current.progress > current.start:
                        return "resumed", started, accepted
            idle = current is None or (current.id == old.id and current.failed_at is not None)
            if sent is None and unit_active(APP) and owns_ipc() and idle:
                if not app_python(CHECK_PROFILE, ROOT / "config.yaml"):
                    return "interrupted", started, accepted
                with socket.create_connection(("127.0.0.1", 62333), timeout=2) as conn:
                    sent = time.time()
                    conn.sendall(payload)
            time.sleep(5)
        return "failed", started, accepted

    def shutdown(self, message, guard):
        self.notify(message)
        if not guard():
            print("Shutdown canceled: the run changed after the alert.", flush=True)
            return False
        # This EC2 instance is configured to stop on guest shutdown.
        result = execute("/usr/bin/systemctl", "--no-block", "poweroff", timeout=10)
        if result.returncode:
            raise RuntimeError("Guest shutdown request failed")
        return True

    def still_stalled(self, run, stall, started):
        fresh = self.snapshot()
        if not isinstance(fresh, Run) or fresh.key != run.key or recent_user_stop(started, self.reporter.parse):
            return False
        low_cpu = None
        if "low-cpu" in stall.signals and self.streak.last is not None:
            at, ticks = self.streak.last
            age = time.monotonic() - at
            if age < 3:
                low_cpu = stall.cpu
            elif age <= 2 * INTERVAL:
                low_cpu = utilization(ticks, cpu_ticks())
        return classify(fresh, time.time(), low_cpu) is not None

    def act(self, run, stall):
        key = run.key
        started = time.time()
        if self.acted == key or not self.still_stalled(run, stall, started):
            return
        reason = (
            f"⚠️ **镜牢刷取停滞｜Linux**\n"
            f"{stall.describe()}"
            f"\n楼层：{run.floor or '未识别'} · 已完成：{run.count} 次 · 最后进度：<t:{run.progress}:t>"
        )

        def still_active():
            return self.still_stalled(run, stall, started)

        if not self.eligible(run):
            if self.shutdown(reason + "\n未满足安全重跑条件，将停止 EC2 实例。", still_active):
                self.acted = key
            return
        request = self.resume_request(run)
        limit = request[1] if request else None
        exact = run.budget is not None and not run.settling and limit == run.budget[1]
        scope = f"（最多剩余 {limit} 局）" if exact else "（按当前刷牢配置）"
        self.notify(reason + f"\n将尝试一次重启 AALC 和 Limbus、恢复刷牢{scope}。")
        if not still_active() or not self.eligible(run):
            print("Recovery canceled: the run or profile changed.", flush=True)
            return
        self.persist_attempt()
        self.acted = key
        started = time.time()
        accepted = None
        try:
            outcome, started, accepted = self.recovery(run)
        except (OSError, subprocess.SubprocessError):
            outcome = "failed"
        if outcome == "resumed":
            self.notify("✅ **镜牢自动恢复｜Linux**\n已确认新的刷牢进度，不关闭实例。")
        elif outcome == "interrupted":
            self.notify("⚠️ **镜牢恢复停止｜Linux**\n检测到任务状态变更，保留实例供手动处理。")
        else:
            def no_takeover():
                if not unit_active(REPORTER) or recent_user_stop(started, self.reporter.parse):
                    return False
                current = self.snapshot()
                return current is None or (
                    current is not UNKNOWN and not current.paused and current.id in (run.id, accepted)
                )

            self.shutdown("❌ **镜牢自动恢复失败｜Linux**\n未等到新的刷牢进度，将停止 EC2 实例。", no_takeover)

    def step(self):
        run = self.snapshot()
        report_readiness(run is not UNKNOWN)
        if run is UNKNOWN:
            run = None
        wall = time.time()
        percent = self.streak.observe(time.monotonic(), wall, cpu_ticks(), run)
        stall = classify(run, wall, percent)
        key = run.key if stall else None
        previous, self.suspect = self.suspect, key
        if stall and previous == key:
            self.act(run, stall)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    import sys
    sys.path.insert(0, "/opt/aalc-discord-progress")
    import report_progress

    report_progress.ec2_identity()
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    watchdog = Watchdog(boot, report_progress, recover=os.environ.get("AALC_FARM_AUTO_RECOVER", "1") == "1")
    if args.verify:
        watchdog.delivery.verify()
        run = watchdog.snapshot()
        assert cpu_ticks() is not None
        assert run is not UNKNOWN
        profile = app_python(CHECK_PROFILE, ROOT / "config.yaml")
        print(f"Preflight OK; mirror_active={bool(run and run.farming and not run.paused)}; "
              f"mirror_only_profile={profile}; service_owns_socket={owns_ipc()}; no alert sent.")
        return
    print("Farm watchdog started; unified CPU, silence, progress and persistent error recovery.",
          flush=True)
    while True:
        try:
            watchdog.step()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"Watchdog could not act ({type(exc).__name__})", flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
