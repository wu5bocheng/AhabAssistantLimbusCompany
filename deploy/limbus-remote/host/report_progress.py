#!/usr/bin/env python3
"""AALC log notification bridge for the Linux host."""
import argparse
import ctypes
import datetime as dt
import json
import os
import re
import select
import stat
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from limbus_config import setting

try:
    import wallet_report
except ImportError:
    wallet_report = None

ACCOUNT = setting("AALC_AWS_ACCOUNT_ID", "")
INSTANCE = setting("AALC_INSTANCE_ID", "")
REGION = setting("AWS_REGION", "us-west-2")
HOST = setting("AALC_HOST_LABEL", "Linux · limbus-company")
SILENCE = 600
PROGRESS_TIMEOUT = 1800
MAX_AGE = 86400
STAMP = re.compile(r"^\[[A-Z]+\] (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:[,.](\d{3}))? \[AALC\] [^\n]*?: (.*)$")
MIRROR = re.compile(r"已完成 ([1-9]\d{0,3}) 次镜牢$")
FLOOR = re.compile(r"楼层识别结果[：:]\s*当前为第\s*([1-9]\d?)\s*层")
TASKS = {
    "一次经验本": "经验本", "一次纽本": "纽本", "收取任务及通行证奖励": "任务及通行证奖励",
    "收取邮件奖励": "邮件奖励", "狂气换体": "狂气换饼", "狂气换饼": "狂气换饼",
}
PROBLEMS = {
    "workflow-error": "AALC 报告脚本启动或执行失败。",
    "network-retry": "游戏服务器错误反复重试，暂未恢复。",
    "capture": "持续无法获取游戏窗口或截图。",
    "device": "持续无法连接安卓设备。",
    "silence": "运行中已 10 分钟没有新日志，可能卡住了。",
    "no-progress": "仍有新日志，但 30 分钟没有识别到任务进度，可能卡住了。",
}
DISCORD_USER = re.compile(r"[1-9][0-9]{16,19}")



# AALC unified farm watchdog v2
def farm_watchdog_owns(run):
    """Fresh root heartbeat transfers stall alerts to the shared watchdog."""
    if not run:
        return False
    farm = run.get("farm") or run.get("phase") == "mirror"
    try:
        path = Path("/run/aalc-farm-watchdog/heartbeat" if farm else
                    "/run/aalc-farm-watchdog/daily-heartbeat")
        beat = path.stat()
        fresh = (stat.S_ISREG(beat.st_mode) and beat.st_uid == 0 and not beat.st_mode & 0o022
                 and 0 <= time.time() - beat.st_mtime <= 60)
        return bool(fresh and (farm or path.read_text(encoding="ascii") == str(run["id"])))
    except (OSError, ValueError, KeyError):
        return False



# AALC farm recovery checkpoint v3
FARM_BUDGET = re.compile(r"AALC_MIRROR_BUDGET_V1 ([0-9]{1,4}) ([0-9]{1,4})")
FARM_RESUME = re.compile(r"AALC_MIRROR_RESUME_V1 ([1-9][0-9]{0,3})")


def note_farm_budget(run, completed, remaining):
    """Return whether a new, consistent budget checkpoint was recorded."""
    previous = run.get("budget")
    total = completed + remaining
    if run.get("budget_invalid"):
        return False
    if previous is not None and previous == [completed, remaining]:
        return False
    correct = (
        run.get("count", 0) <= completed and 1 <= total <= 9999
        and (completed == 0 if previous is None else completed == previous[0] + 1 and total == sum(previous))
        and (run.get("resume_limit") is None or total <= run["resume_limit"])
    )
    if not correct:
        run["budget_invalid"] = True
        run.pop("budget", None)
        return False
    run["budget"] = [completed, remaining]
    if completed:
        run["settling"] = False
    return True


def parse(line):
    match = STAMP.match(line)
    if not match:
        return None
    stamp, ms, message = match.groups()
    try:
        timestamp = int(dt.datetime.fromisoformat(stamp).timestamp()) * 1000 + int(ms or 0)
    except (ValueError, OverflowError, OSError):
        return None
    return timestamp, message


class Progress:
    def __init__(self, data=None):
        self.data = data if data is not None else {"run": None, "outbox": [], "cursor": None}
        self.activity = self.data.get("activity", 0.0)
        self.changed = False

    @property
    def run(self):
        return self.data["run"]

    def enqueue(self, key, at, title, details, emit):
        if not emit:
            return
        pending = self.data["outbox"]
        if any(event["id"] == key for event in pending):
            return
        pending.append({"id": key, "at": at, "content": f"**{title}｜{HOST}**\n{details}"})
        self.changed = True

    def clear(self):
        if self.run is not None:
            self.data["run"] = None
            self.changed = True

    def note_activity(self, written):
        if written > self.activity:
            self.activity = written
            if written - self.data.get("activity", 0) >= 15:
                self.data["activity"] = written
                self.changed = True
            if self.run and self.run["silence"]:
                self.run["silence"] = False
                self.changed = True

    def progress(self, at, **values):
        self.run.pop("battle_failed", None)
        self.run.update(values, progress=at, problem=None, issue_sent=None, no_progress=False)
        self.changed = True

    def alert(self, reason, at, emit):
        run = self.run
        info = [PROBLEMS[reason], f"发现时间：<t:{at}:t>"]
        if run:
            if run["floor"]:
                info.append(f"最后识别：镜牢第 {run['floor']} 层")
            if run["count"]:
                info.append(f"已完成 {run['count']} 次镜牢")
            info.append(f"上次识别到进度：<t:{run['progress']}:t>")
        self.enqueue(f"alert:{reason}:{at}", at, "⚠️ AALC 需要检查", "\n".join(info), emit)

    def consume(self, stamp, msg, emit=True):
        at = stamp // 1000
        if msg == "开始进行所有任务":
            self.data.pop("farm_failure", None)
            if self.run and self.run["id"] == stamp:
                return
            self.data["run"] = dict(id=stamp, start=at, progress=at, count=0, floor=None,
                                    phase=None, paused=False, silence=False, problem=None, issue_sent=None)
            self.changed = True
            self.enqueue(f"start:{stamp}", at, "▶️ AALC 已开始", f"开始时间：<t:{at}:t>", emit)
            return

        run = self.run
        if msg.startswith(("启动脚本失败", "脚本线程执行失败")):
            if run and not run["paused"] and (run.get("farm") or run.get("phase") == "mirror") and stamp >= run["id"]:
                self.data["farm_failure"] = {"run": run.copy(), "at": at}
                self.changed = True
                if not farm_watchdog_owns(run):
                    self.alert("workflow-error", at, emit)
            else:
                self.alert("workflow-error", at, emit)
            self.clear()
            return
        if msg.startswith(("正在终止脚本线程", "脚本任务已经完成")) and self.data.pop("farm_failure", None):
            self.changed = True
        if run is None or stamp < run["id"]:
            return
        if wallet_report is not None and msg.startswith(wallet_report.PREFIX):
            if (report := wallet_report.read_event(msg)) is not None:
                run["wallet"] = report
                self.changed = True
            return
        if msg.startswith("配置文件已加载"):
            # A new AALC process initialized during an unfinished farm. Preserve
            # the last verified budget for the independent watchdog instead of
            # silently forgetting the interrupted run. An explicit stop or
            # completion clears it first, and paused runs are not resumed.
            if not run["paused"] and (run.get("farm") or run.get("phase") == "mirror"):
                self.data["farm_failure"] = {"run": run.copy(), "at": at}
                self.changed = True
                if emit:
                    self.alert("workflow-error", at, emit)
            self.clear()
            return
        if msg.startswith("正在终止脚本线程"):
            self.clear()
            return
        if msg == "脚本任务已经完成":
            elapsed = max(0, at - run["start"])
            parts = [f"结束时间：<t:{at}:t>", f"已完成 {run['count']} 次镜牢",
                     f"用时 {elapsed // 60} 分 {elapsed % 60} 秒"]
            details = " · ".join(parts)
            if wallet_report is not None and "wallet" in run:
                details += "\n" + wallet_report.describe(run["wallet"])
            self.enqueue(f"finish:{run['id']}", at, "✅ AALC 已完成", details, emit)
            self.clear()
            return
        if msg.startswith(("操作将在下一次点击时暂停", "AALC 已暂停")):
            run["paused"] = True
            self.changed = True
        elif msg == "继续操作":
            self.progress(at, paused=False, silence=False)
        elif (match := FARM_RESUME.fullmatch(msg)) and "resume_limit" not in run:
            self.progress(at, farm=True, resume_limit=int(match[1]))
        elif match := FARM_BUDGET.fullmatch(msg):
            if note_farm_budget(run, int(match[1]), int(match[2])):
                self.progress(at, farm=True)
            self.changed = True
        elif msg == "开始执行 一次镜牢" and (run["phase"] != "mirror" or not run.get("farm")):
            self.progress(at, phase="mirror", farm=True)
        elif msg.startswith(("镜牢退出原因=battle-recognition-exhausted", "镜牢退出原因=battle-timeout")) and (
            run.get("farm") or run["phase"] == "mirror"
        ):
            # The battle decorator logs "end" even on recognition failure.
            old = run["problem"]
            first = old["first"] if old and old["kind"] == "battle-recognition" and at - old["last"] <= 180 else at
            run["problem"] = dict(kind="battle-recognition", first=first, last=at)
            run["battle_failed"] = True
            self.changed = True
        elif msg == "结束执行 一次战斗" and (run.get("farm") or run["phase"] == "mirror"):
            if run.pop("battle_failed", False):
                self.changed = True
            else:
                self.progress(at, farm=True)
        elif (match := MIRROR.fullmatch(msg)) and int(match[1]) > run["count"]:
            count = int(match[1])
            self.progress(at, count=count, floor=None, phase=None, farm=True)
            self.enqueue(f"mirror:{run['id']}:{count}", at, f"✅ 镜牢第 {count} 次完成", f"完成时间：<t:{at}:t>", emit)
        elif (match := FLOOR.fullmatch(msg)) and run["floor"] != int(match[1]):
            self.progress(at, floor=int(match[1]), phase="mirror", farm=True)
        elif msg.startswith("结束执行 ") and (task := TASKS.get(msg.removeprefix("结束执行 ").strip())):
            self.progress(at)
            self.enqueue(f"task:{stamp}:{task}", at, f"📋 {task}任务结束", f"结束时间：<t:{at}:t>", emit)
        elif msg.startswith("开始进行镜牢奖励领取"):
            if not run.get("settling"):
                run["settling"] = True
                self.changed = True
            if run["phase"] != "rewards" or not run.get("farm"):
                self.progress(at, phase="rewards", farm=True)
        elif msg.startswith("正在领取通行证奖励"):
            if run["phase"] != "rewards":
                self.progress(at, phase="rewards")
        elif msg.startswith("服务器错误弹窗已消失，恢复业务点击"):
            self.progress(at)
        elif not run["paused"]:
            reason = next((kind for prefix, kind in (
                ("检测到服务器错误弹窗，监控线程已点击重试", "network-retry"),
                ("截图失败", "capture"), ("后台截图报错", "capture"),
                ("未能获取到游戏窗口", "capture"), ("模拟器启动等待超时", "device"),
                ("无法连接到模拟器设备", "device"), ("设备已离线", "device"),
            ) if msg.startswith(prefix)), None)
            managed_farm = farm_watchdog_owns(run)
            if not reason or (not managed_farm and run["issue_sent"] == reason):
                return
            old = run["problem"]
            first = old["first"] if old and old["kind"] == reason and at - old["last"] <= 45 else at
            run["problem"] = dict(kind=reason, first=first, last=at)
            if not managed_farm and at - first >= 90:
                self.alert(reason, at, emit)
                run["issue_sent"] = reason
                self.changed = True

    def due(self):
        run = self.run
        if not run or run["paused"] or run["silence"]:
            return None
        if farm_watchdog_owns(run):
            return time.time() + 30  # Recheck ownership even in the absence of new log lines.
        silence = max(run["start"], self.activity) + SILENCE
        if run.get("no_progress") or run.get("issue_sent"):
            return silence
        return min(silence, run["progress"] + PROGRESS_TIMEOUT)

    def check_silence(self, now):
        deadline = self.due()
        if deadline is not None and now >= deadline:
            run = self.run
            run["no_progress"] = True
            if now >= max(run["start"], self.activity) + SILENCE:
                run["silence"] = True
                self.alert("silence", int(now), True)
            else:
                self.alert("no-progress", int(now), True)
            self.changed = True


class LogEvents:
    # Watch writes and rotation on the directory, without polling the file.
    MASK = 0x2 | 0x4 | 0x8 | 0x40 | 0x80 | 0x100 | 0x200 | 0x400 | 0x800
    EVENT = struct.Struct("=iIII")

    def __init__(self, path):
        c = ctypes.CDLL(None, use_errno=True)
        self.fd = c.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.name = os.fsencode(path.name)
        if c.inotify_add_watch(self.fd, os.fsencode(path.parent), self.MASK) < 0:
            err = ctypes.get_errno()
            os.close(self.fd)
            raise OSError(err, "inotify_add_watch")

    def wait(self, timeout):
        if not select.select([self.fd], [], [], timeout)[0]:
            return False
        data = os.read(self.fd, 65536)
        valid = False
        pos = 0
        while pos + self.EVENT.size <= len(data):
            _, mask, _, length = self.EVENT.unpack_from(data, pos)
            pos += self.EVENT.size
            name = data[pos:pos + length].split(b"\0", 1)[0]
            pos += length
            if mask & (0x400 | 0x800 | 0x8000):
                raise OSError("Log directory replaced")
            valid |= name == self.name or bool(mask & 0x4000)
        return valid


def open_regular(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("AALC log is not a regular file")
    return os.fdopen(fd, "rb")


class Tail:
    def __init__(self, path, progress, boot):
        self.path, self.progress, self.boot = path, progress, boot
        self.file = None

    def drain(self, stream, emit, after=0):
        info = os.fstat(stream.fileno())
        if stream.tell() > info.st_size:
            stream.seek(0)
        while True:
            start = stream.tell()
            line = stream.readline()
            if not line:
                break
            if not line.endswith(b"\n"):
                stream.seek(start)
                break
            marker = parse(line.decode("utf-8", "replace").rstrip("\r\n"))
            if marker is not None and marker[0] > after and self.boot <= marker[0] / 1000 <= time.time() + 120:
                self.progress.consume(*marker, emit=emit)
                self.progress.data["last_stamp"] = max(marker[0], self.progress.data.get("last_stamp", 0))
        return {"dev": info.st_dev, "ino": info.st_ino, "pos": stream.tell()}

    @staticmethod
    def identity(file):
        info = os.fstat(file.fileno())
        return info.st_dev, info.st_ino

    def rotations(self):
        found = []
        for path in self.path.parent.glob(self.path.name + ".*"):
            suffix = path.name.removeprefix(self.path.name + ".")
            if suffix.isdecimal():
                found.append((int(suffix), path))
        return [path for _, path in sorted(found, reverse=True)]

    def update(self, bootstrap=False):
        newer = open_regular(self.path)
        progress = self.progress
        cursor = progress.data["cursor"]
        if self.file and newer and self.identity(self.file) == self.identity(newer):
            newer.close()
            newer = self.file
        elif self.file:
            self.drain(self.file, emit=True)
            self.file.close()
            self.file = None

        if newer is None:
            return False
        fresh = newer is not self.file
        self.file = newer
        progress.note_activity(os.fstat(newer.fileno()).st_mtime)
        emit = not bootstrap
        replay_after = 0
        if fresh and bootstrap:
            if cursor and self.identity(newer) == (cursor["dev"], cursor["ino"]):
                newer.seek(cursor["pos"])
                emit = True
            else:
                rotated = self.rotations()
                if cursor:
                    # Preserve new events when the checkpoint has rotated but still exists.
                    for path in rotated:
                        try:
                            older = open_regular(path)
                        except PermissionError:
                            continue
                        if older is None:
                            continue
                        with older:
                            if self.identity(older) == (cursor["dev"], cursor["ino"]):
                                older.seek(cursor["pos"])
                                emit = True
                            if emit:
                                self.drain(older, emit=True)
                if not emit:
                    # With no usable checkpoint, reconstruct state from retained history
                    # without notifying on older events.
                    # If the old cursor vanished, retain a same-boot active
                    # farm checkpoint and replay only newer records. A service
                    # restart/log rotation must not silently erase its budget.
                    run = progress.run
                    if run and (run.get("farm") or run.get("phase") == "mirror"):
                        replay_after = progress.data.get("last_stamp", run["progress"] * 1000)
                    else:
                        progress.clear()
                    for path in rotated:
                        try:
                            older = open_regular(path)
                        except PermissionError:
                            continue
                        if older is not None:
                            with older:
                                self.drain(older, emit=False, after=replay_after)
        progress.data["cursor"] = self.drain(newer, emit=emit, after=replay_after)
        return True


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def ec2_identity():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    root = "http://169.254.169.254/latest"
    req = urllib.request.Request(root + "/api/token", method="PUT",
                                 headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
    with opener.open(req, timeout=3) as response:
        token = response.read(4096).decode("ascii")
    req = urllib.request.Request(root + "/dynamic/instance-identity/document",
                                 headers={"X-aws-ec2-metadata-token": token})
    with opener.open(req, timeout=3) as response:
        doc = json.load(response)
    if (doc["accountId"], doc["instanceId"], doc["region"]) != (ACCOUNT, INSTANCE, REGION):
        raise RuntimeError("Wrong AWS host")


class DiscordDelivery:
    def __init__(self):
        import boto3
        from botocore.config import Config
        self.client = boto3.client("lambda", region_name=REGION, config=Config(connect_timeout=4, read_timeout=24, retries={"max_attempts": 1}))
        self.ready = False
        self.log_channel = setting("AALC_LOG_CHANNEL_ID", "")
        if not DISCORD_USER.fullmatch(self.log_channel):
            raise RuntimeError("Invalid Discord log destination")
        self.stall_recipient = setting("AALC_STALL_DISCORD_USER", "")
        if self.stall_recipient and not DISCORD_USER.fullmatch(self.stall_recipient):
            raise RuntimeError("Invalid stall notification recipient")

    def invoke(self, payload):
        response = self.client.invoke(FunctionName=setting("AALC_LOG_ROUTER_FUNCTION", "limbus-discord-log-router"),
            InvocationType="RequestResponse",
            Payload=json.dumps({"instanceId": INSTANCE, **payload}, ensure_ascii=False).encode("utf-8"))
        result = json.loads(response["Payload"].read())
        if response.get("FunctionError") or not isinstance(result, dict) or not result.get("ready"):
            raise RuntimeError("Private Discord route did not confirm delivery")
        return result

    def verify(self):
        if not self.ready:
            result = self.invoke({"kind": "verify"})
            if not result.get("log"):
                raise RuntimeError("Private Discord channels not verified")
            self.ready = True

    def post(self, content, event_id):
        import hashlib
        self.verify()
        important = event_id.startswith("alert:")
        stable_id = event_id if important else "report:" + hashlib.sha256(event_id.encode("utf-8")).hexdigest()
        result = self.invoke({"kind": "report", "eventId": stable_id,
            "content": content, "recipient": self.stall_recipient})
        expected = self.log_channel
        if not result.get("delivered") or result.get("channel") != expected:
            raise RuntimeError("Wrong Discord delivery acknowledgement")


def save(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


def boot_info():
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    with open("/proc/stat", encoding="ascii") as stats:
        return boot_id, next(int(line.split()[1]) for line in stats if line.startswith("btime "))


def restore(path, boot_id):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "boot": boot_id, "run": None, "outbox": [], "cursor": None}
    if data.get("version") != 1:
        raise RuntimeError("Invalid progress checkpoint")
    if data["boot"] != boot_id:
        data.update(boot=boot_id, run=None, cursor=None, activity=0)
        data.pop("last_stamp", None)
        data.pop("farm_failure", None)
    return data


def run_bridge(log, state, delivery):
    boot_id, boot = boot_info()
    progress = Progress(restore(state, boot_id))
    watch = LogEvents(log)
    tail = Tail(log, progress, boot)
    reading_retry = 0.0
    bootstrapped = False

    def refresh():
        nonlocal reading_retry, bootstrapped
        try:
            found = tail.update(bootstrap=not bootstrapped)
        except PermissionError:
            if not reading_retry:
                print("AALC log temporarily unreadable; will retry", flush=True)
            reading_retry = time.monotonic() + 15
            return
        if reading_retry:
            print("AALC log reading recovered", flush=True)
        reading_retry = 0.0
        bootstrapped = bootstrapped or found

    refresh()
    save(state, progress.data)
    print("AALC log event watcher ready", flush=True)
    retry = 0.0
    delay = 3
    while True:
        if not reading_retry:
            progress.check_silence(time.time())
        if progress.changed:
            save(state, progress.data)
            progress.changed = False
        pending = progress.data["outbox"]
        if pending and time.monotonic() >= retry:
            event = pending[0]
            sent = False
            if time.time() - event["at"] > MAX_AGE:
                print("Expired an unsent progress event", flush=True)
                sent = True
            else:
                try:
                    delivery.post(event["content"], event["id"])
                    print(f"Delivered {event['id'].split(':', 1)[0]} notification to Discord", flush=True)
                    sent = True
                except Exception as err:
                    code = f" HTTP {err.code}" if isinstance(err, urllib.error.HTTPError) else ""
                    print(f"Discord delivery deferred ({type(err).__name__}{code})", flush=True)
                    retry = time.monotonic() + delay
                    delay = min(60, delay * 2)
            if sent:
                pending.pop(0)
                save(state, progress.data)
                delay, retry = 3, 0
                if pending:
                    if not reading_retry:
                        refresh()
                    continue
        waits = []
        deadline = progress.due() if not reading_retry else None
        if deadline is not None:
            waits.append(deadline - time.time())
        if reading_retry:
            waits.append(reading_retry - time.monotonic())
        if pending:
            waits.append(retry - time.monotonic())
        changed = watch.wait(max(0, min(waits)) if waits else None)
        if reading_retry:
            if time.monotonic() >= reading_retry:
                refresh()
        elif changed or (deadline is not None and time.time() >= deadline):
            # Check for a pending write before declaring a missed deadline.
            refresh()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--log", type=Path, default=Path("/opt/aalc-lab/source/logs/debugLog.log"))
    parser.add_argument("--state", type=Path, default=Path("/var/lib/aalc-discord-progress/state.json"))
    args = parser.parse_args()
    try:
        ec2_identity()
        delivery = DiscordDelivery()
        if args.verify:
            delivery.verify()
            print("Private Discord log and alert destinations verified", flush=True)
        else:
            # A transient Discord outage must not stop collecting AALC progress.
            # Each delivery still verifies the destination before the first POST.
            run_bridge(args.log, args.state, delivery)
    except Exception as err:
        code = f" HTTP {err.code}" if isinstance(err, urllib.error.HTTPError) else ""
        # Exceptions from HTTP and AWS libraries can contain URLs or credentials.
        print(f"Progress bridge stopped ({type(err).__name__}{code})", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())


