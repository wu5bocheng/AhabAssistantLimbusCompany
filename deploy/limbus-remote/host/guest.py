"""Profiles for the installed AALC desktop, invoked through a fixed SSM document."""
import json
import os
import socket
import sys
import time
from pathlib import Path

os.chdir("/opt/aalc-lab/source")
sys.path.insert(0, os.getcwd())
sys.path.insert(0, "/opt/aalc-discord-progress")


def configure():
    from module.config import cfg

    # Fail closed on restored hosts whose app does not implement durable daily budgets.
    if (not Path("module/daily_lux_ledger.py").is_file()
            or "DAILY_LUX_BUDGET_V1 = True" not in Path("tasks/base/script_task_scheme.py").read_text()):
        raise RuntimeError("Install the daily-budget-capable AALC release before enabling the daily preset")
    # AALC's native profile ordering: dailies, rewards, refresh, mirror.
    slots = {
        "autodaily_task": [True, True, True, False],
        "set_EXP_count": 1,
        "set_thread_count": 3,
        "autodaily_task_exit": [False] * 7,
        "autodaily2_task": [False, False, False, True],
        "autodaily2_task_exit": [False, False, False, False, True, False, False],
        "set_mirror_count": 10,
        "infinite_dungeons": False,
        "set_lunacy_to_enkephalin": 2,
        "no_weekly_bonuses": 2,
        "Dr_Grandet_mode": False,
        "mirror_use_external_2x": False,
        "skip_enkephalin": False,
    }
    for key, value in slots.items():
        cfg.set_value(key, value)
        if cfg.get_value(key) != value:
            raise RuntimeError(f"AALC did not accept {key}")
    cfg.save(instant=True)


def run(mode):
    import auto_run

    auto_run.wait_for(auto_run.socket_ready, 75, "AALC IPC")
    auto_run.wait_for(lambda: auto_run.command("pgrep", "-x", "steamwebhelper").returncode == 0, 100, "Steam")
    if not auto_run.game_window() and auto_run.command("pgrep", "-x", "LimbusCompany.e").returncode != 0:
        auto_run.open_uri("steam://rungameid/1973530")
    windows = auto_run.wait_for(auto_run.game_window, 180, "Limbus Company")
    wid = windows[-1]
    if auto_run.command("wmctrl", "-i", "-a", hex(int(wid))).returncode != 0:
        raise RuntimeError("Could not activate the Limbus window")
    auto_run.wait_for(lambda: auto_run.rendered(wid), 25, "Limbus image")
    path = Path("logs/debugLog.log")
    pos = path.stat().st_size if path.is_file() else 0
    ino = path.stat().st_ino if path.is_file() else None
    profile = "autodaily" if mode == "daily" else "autodaily2"
    with socket.create_connection(("127.0.0.1", 62333), timeout=2) as conn:
        conn.sendall(f"start|--exit|{profile}".encode())
    seen = False
    deadline = time.monotonic() + (3600 if mode == "daily" else 60)
    while time.monotonic() < deadline:
        try:
            with path.open("rb") as current:
                stat = os.fstat(current.fileno())
                if stat.st_ino != ino or stat.st_size < pos:
                    ino, pos = stat.st_ino, 0
                current.seek(pos)
                for line in current:
                    if b"\n" not in line:
                        break  # Re-read a partial last line on the next poll.
                    pos += len(line)
                    line = line.decode("utf8", "replace")
                    if "开始进行所有任务" in line:
                        seen = True
                        if mode == "farm":
                            return
                    if seen and ("脚本线程执行失败" in line or "正在终止脚本线程" in line):
                        raise RuntimeError("AALC task stopped without completion")
                    if seen and "脚本任务已经完成" in line:
                        return
        except FileNotFoundError:
            pass
        time.sleep(2)
    raise RuntimeError("AALC did not report a successful start or completion")


def publish_wallet():
    report_path = os.environ.get("LIMBUS_WALLET_REPORT")
    if not report_path:
        return
    try:
        with Path(report_path).open("r", encoding="utf8") as stream:
            report = json.loads(stream.read(2048))
    except (OSError, ValueError):
        report = {"before": {}, "after": {}}
    print("LIMBUS_WALLET_V1 " + json.dumps(report, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "configure":
        configure()
    elif action in {"daily", "farm"}:
        try:
            run(action)
        finally:
            if action == "daily":
                publish_wallet()
    else:
        raise SystemExit("Invalid action")

