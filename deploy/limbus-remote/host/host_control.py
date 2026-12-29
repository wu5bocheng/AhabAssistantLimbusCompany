#!/usr/bin/env python3
"""Fixed Linux guest operations for the Limbus Discord controller."""
import contextlib
import fcntl
import json
import os
import pwd
import stat
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from limbus_config import setting
from report_progress import SILENCE, ec2_identity, parse

PORT = 6082
TAILNET_NAME = setting("AALC_TAILNET_NAME", "")
IP = setting("AALC_TAILNET_IP", "")
TARGET = "http://127.0.0.1:6080"
LINK = f"http://{TAILNET_NAME}:{PORT}/vnc.html?autoconnect=1&resize=scale&reconnect=1"
SOURCE = Path("/opt/aalc-lab/source")
LOG = SOURCE / "logs/debugLog.log"
STATE = Path("/var/lib/aalc-discord-progress/state.json")
PROFILE = "aalc-lab-auto-run"


def call(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=8, check=False)
    if result.returncode:
        raise RuntimeError(f"{args[0]} returned {result.returncode}")
    return result.stdout


def desktop_ready():
    try:
        with urlopen(TARGET + "/vnc.html", timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def serve_state():
    config = json.loads(call("/usr/bin/tailscale", "serve", "status", "--json"))
    entry = f"{TAILNET_NAME}:{PORT}"
    if config.get("AllowFunnel", {}).get(entry, False):
        raise RuntimeError("Screen port has an unexpected public route")
    proxy = config.get("Web", {}).get(entry, {}).get("Handlers", {}).get("/", {}).get("Proxy")
    tcp = config.get("TCP", {}).get(str(PORT))
    if not tcp and not proxy:
        return False
    if (proxy or "").rstrip("/") != TARGET or not (tcp and tcp.get("HTTP")):
        raise RuntimeError("Screen port belongs to another service")
    return True


def unit_state(unit):
    return call("/usr/bin/systemctl", "show", unit, "-p", "ActiveState", "--value").strip()


def checked_run():
    try:
        data = json.loads(STATE.read_text())
        if data.get("boot") != Path("/proc/sys/kernel/random/boot_id").read_text().strip():
            return None
        value = data["run"]
        if value is None and isinstance(failure := data.get("farm_failure"), dict):
            value = failure.get("run")
            if isinstance(value, dict):
                value = {**value, "interrupted": True}
        return value if isinstance(value, dict) and isinstance(value.get("start"), int) else None
    except (OSError, KeyError, TypeError, ValueError):
        return None


def finished_log_event():
    try:
        with LOG.open("rb") as log:
            log.seek(max(0, LOG.stat().st_size - 1024 * 1024))
            lines = log.read().decode("utf-8", "replace").splitlines()
    except FileNotFoundError:
        return None
    for line in reversed(lines):
        marker = parse(line)
        if marker is None:
            continue
        at, message = marker
        if message == "脚本任务已经完成":
            return {"stage": "finished", "at": at // 1000}
        if message.startswith(("配置文件已加载", "开始进行所有任务", "正在终止脚本线程",
                               "脚本线程执行失败", "启动脚本失败")):
            break
    return None


def aalc_app_open():
    if unit_state("aalc-lab-app") == "active":
        return True
    # A desktop launch belongs to the display service, not the AALC systemd unit.
    uid = pwd.getpwnam("aalclab").pw_uid
    entries = {SOURCE / "main.py", SOURCE / "main_dev.py"}
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            if proc.stat().st_uid != uid or (proc / "cwd").resolve(strict=True) != SOURCE:
                continue
            if not (proc / "exe").readlink().name.startswith("python"):
                continue
            with (proc / "cmdline").open("rb") as cmdline:
                args = cmdline.read(4096).split(b"\0")
            if len(args) > 2 and args[1] and SOURCE / os.fsdecode(args[1]) in entries:
                return True
        except OSError:  # A process can exit while we inspect it.
            continue
    return False


def aalc_status():
    opened = aalc_app_open()
    flow = "idle" if opened else "stopped"
    run = checked_run()
    progress = None
    if run:
        if not opened or run.get("interrupted"):
            flow = "needs-attention"
        elif run.get("paused"):
            flow = "paused"
        else:
            flow = "running"
            try:
                silent = time.time() - LOG.stat().st_mtime >= SILENCE
            except OSError:
                silent = False
            if silent or run.get("no_progress") or run.get("issue_sent"):
                flow = "needs-attention"
        at = int(run.get("progress") or run["start"])
        if run.get("floor"):
            progress = {"stage": "mirror-floor", "at": at, "floor": int(run["floor"])}
            if run.get("count"):
                progress["runs"] = int(run["count"])
        elif run.get("count"):
            progress = {"stage": "mirror-completed", "at": at, "runs": int(run["count"])}
        else:
            progress = {"stage": "starting", "at": int(run["start"])}
    elif opened:
        progress = finished_log_event()
        if progress:
            flow = "completed"
    return flow, progress


def control_screen(operation):
    current = json.loads(call("/usr/bin/tailscale", "status", "--json"))
    peer = current.get("Self") or {}
    if peer.get("DNSName", "").rstrip(".") != TAILNET_NAME or IP not in peer.get("TailscaleIPs", []):
        raise RuntimeError("Wrong Tailnet node")
    lock_dir = Path("/run/limbus-discord-control")
    lock_dir.mkdir(mode=0o700, exist_ok=True)
    info = lock_dir.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
        raise RuntimeError("Screen lock directory is not private")
    fd = os.open(lock_dir / "screen.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        active = serve_state()
        ready = desktop_ready()
        if operation == "open" and not active:
            if not ready:
                raise RuntimeError("Linux desktop is not ready")
            call("/usr/bin/tailscale", "serve", "--bg", "--yes", f"--http={PORT}", TARGET)
            active = serve_state()
        if operation == "close" and active:
            call("/usr/bin/tailscale", "serve", f"--http={PORT}", "off")
            active = serve_state()
        return active, ready


def main(operation):
    if operation not in ("status", "open", "close"):
        raise ValueError("Unsupported operation")
    ec2_identity()
    screen_error = False
    try:
        active, ready = control_screen(operation)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        if operation != "status":
            raise
        # A desktop error should not prevent reporting the AALC process.
        active = ready = False
        screen_error = True
    flow, progress = aalc_status()
    boot = unit_state(PROFILE)
    print(json.dumps({"mode": "linux", "active": active and ready, "desktopReady": ready,
                      "screenError": screen_error, "boot": boot, "flow": flow,
                      "progress": progress, "url": LINK if active and ready else None}))


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("Expected one operation")
        main(sys.argv[1])
    except Exception as err:
        # The SSM command should not include HTTP responses or raw activity logs.
        with contextlib.suppress(Exception):
            print(f"Linux guest helper failed: {type(err).__name__}: {err}", file=sys.stderr)
        sys.exit(1)
