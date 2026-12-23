#!/usr/bin/env python3
"""Start the existing AALC task profile once per OS boot."""
import argparse
import os
import re
import socket
import subprocess
import time
from pathlib import Path

from PIL import ImageGrab

from module.platform_compat import open_uri

LAUNCH_DIR = Path("/opt/aalc-lab/source")
LOG = LAUNCH_DIR / "logs/debugLog.log"
MARKERS = re.compile("开始进行所有任务|正在终止脚本线程|脚本任务已经完成|脚本线程执行失败|配置文件已加载")


def command(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=5, check=False)


def wait_for(probe, seconds, label):
    expires = time.monotonic() + seconds
    while time.monotonic() < expires:
        if result := probe():
            return result
        time.sleep(2)
    raise SystemExit(f"{label} was not ready before the startup timeout")


def socket_ready():
    try:
        with socket.create_connection(("127.0.0.1", 62333), timeout=1):
            return True
    except OSError:
        return False


def already_running():
    for path in (LOG, *(LOG.with_suffix(f".log.{i}") for i in range(1, 11))):
        try:
            with path.open("rb") as log:
                end = os.fstat(log.fileno()).st_size
                while end:
                    start = max(0, end - 2**20)
                    log.seek(start)
                    markers = MARKERS.findall(log.read(end - start + 128).decode("utf-8", "replace"))
                    if markers:
                        return markers[-1] == "开始进行所有任务"
                    end = start
        except FileNotFoundError:
            continue
    return False


def game_window():
    return command("xdotool", "search", "--onlyvisible", "--name", "^LimbusCompany$").stdout.splitlines()


def rendered(wid):
    if command("xdotool", "getactivewindow").stdout.strip() != wid:
        return False
    shape = dict(re.findall(r"^(X|Y|WIDTH|HEIGHT)=(-?\d+)$",
                            command("xdotool", "getwindowgeometry", "--shell", wid).stdout, re.M))
    if len(shape) != 4:
        return False
    x, y, w, h = (int(shape[name]) for name in ("X", "Y", "WIDTH", "HEIGHT"))
    if w < 64 or h < 64:
        return False
    frame = ImageGrab.grab(bbox=(x + w // 4, y + h // 4, x + 3*w // 4, y + 3*h // 4),
                           xdisplay=os.environ["DISPLAY"]).convert("L")
    low, high = frame.getextrema()
    return high - low >= 8


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    os.chdir(LAUNCH_DIR)
    wait_for(socket_ready, 50, "AALC IPC")
    wait_for(lambda: command("pgrep", "-x", "steamwebhelper").returncode == 0, 65, "Steam")
    if args.check_only:
        print("AALC IPC and Steam are ready; no start was sent.")
        return
    if already_running():
        print("AALC already started a task; skipping duplicate startup.")
        return
    if not game_window() and command("pgrep", "-x", "LimbusCompany.e").returncode != 0:
        open_uri("steam://rungameid/1973530")
    windows = wait_for(game_window, 100, "Limbus Company (Steam login may be required)")
    if already_running():
        print("AALC already started a task while the game was opening.")
        return
    if command("wmctrl", "-i", "-a", hex(int(windows[-1]))).returncode != 0:
        raise SystemExit("Could not activate the game window")
    wait_for(lambda: rendered(windows[-1]), 25, "The rendered game window")
    if already_running():
        print("AALC already started a task while the game was rendering.")
        return
    with socket.create_connection(("127.0.0.1", 62333), timeout=2) as connection:
        connection.sendall(b"start")
    wait_for(already_running, 16, "AALC task")
    print("AALC accepted startup and began the configured workflow.")


if __name__ == "__main__":
    main()
