"""Profiles for the installed AALC desktop, invoked through a fixed SSM document."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

os.chdir("/opt/aalc-lab/source")
sys.path.insert(0, os.getcwd())
sys.path.insert(0, "/opt/aalc-discord-progress")


def configure(mode=None):
    from module.config import cfg

    # The app checkout must include the weekly policy. Never mutate its code.
    if mode == "farm" and not Path("tasks/mirror/weekly_policy.py").is_file():
        raise RuntimeError("Install the tested weekly-policy-capable AALC release before farm")
    commit = subprocess.run(
        ["git", "rev-parse", "--short=12", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    startup_log(f"AALC release {commit.stdout.strip() if commit.returncode == 0 else 'unknown'}; mode={mode}")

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
        "set_lunacy_to_enkephalin": 3,
        "no_weekly_bonuses": 2,
        "Dr_Grandet_mode": False,
        "mirror_use_external_2x": False,
        "skip_enkephalin": False,
    }
    if mode == "farm":
        slots.update(auto_hard_mirror=True, auto_hard_mirror_once=True,
                     save_rewards=False, hard_mirror_single_bonuses=False,
                     floor_3_exit=False)
        order = [3, 0, 2, 4, 0, 5, 0, 1, 0, 0, 0, 0]
        for team in cfg.config.teams.values():
            for key, value in {
                "team_number": 1, "sinner_order": order.copy(),
                "chosen_sinners": [int(n > 0) for n in order],
                "sinners_be_select": 5, "use_team_code": False,
                "fixed_team_use": False, "normal_to_hard_floor": 0,
            }.items():
                cfg.set_value(key, value, config_obj=team)
        if not cfg.config.teams:
            raise RuntimeError("No mirror teams configured")
        print("Mirror roster: Ishmael, Don Quixote, Yi Sang, Ryoshu, Hong Lu", flush=True)
    for key, value in slots.items():
        cfg.set_value(key, value)
        if cfg.get_value(key) != value:
            raise RuntimeError(f"AALC did not accept {key}")
    cfg.save(instant=True)


def startup_log(message):
    # Keep boot-stage errors available after EC2 shutdown, even if journald
    # did not retain the previous boot.
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {message}"
    print(line, flush=True)
    try:
        path = Path("logs/managed-start.log")
        with path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    except OSError:
        pass


def ready_game(auto_run):
    startup_log("Waiting for AALC IPC")
    auto_run.wait_for(auto_run.socket_ready, 75, "AALC IPC")
    startup_log("Waiting for Steam")
    auto_run.wait_for(lambda: auto_run.command("pgrep", "-x", "steamwebhelper").returncode == 0, 100, "Steam")
    # A stale game process is not equivalent to a visible game window.
    # Retry the Steam URI once before any gameplay profile is dispatched.
    if not auto_run.game_window():
        startup_log("Opening Limbus Company")
        auto_run.open_uri("steam://rungameid/1973530")
    try:
        windows = auto_run.wait_for(auto_run.game_window, 180, "Limbus Company")
    except SystemExit:
        if not auto_run.game_window():
            startup_log("Game window not ready; retrying Steam launch once")
            auto_run.open_uri("steam://rungameid/1973530")
        windows = auto_run.wait_for(auto_run.game_window, 120, "Limbus Company retry")
    wid = windows[-1]
    if auto_run.command("wmctrl", "-i", "-a", hex(int(wid))).returncode != 0:
        raise RuntimeError("Could not activate the Limbus window")
    startup_log("Waiting for rendered game window")
    auto_run.wait_for(lambda: auto_run.rendered(wid), 60, "Limbus image")
    startup_log("Game window ready")


def run(mode):
    import auto_run

    try:
        ready_game(auto_run)
    except (Exception, SystemExit) as exc:
        startup_log(f"Startup failed: {type(exc).__name__}: {exc}")
        raise
    path = Path("logs/debugLog.log")
    pos = path.stat().st_size if path.is_file() else 0
    ino = path.stat().st_ino if path.is_file() else None
    profile = "autodaily" if mode == "daily" else "autodaily2"
    startup_log(f"Dispatching profile {profile}")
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
        configure(sys.argv[2] if len(sys.argv) > 2 else None)
    elif action in {"daily", "farm"}:
        try:
            run(action)
        finally:
            if action == "daily":
                publish_wallet()
    else:
        raise SystemExit("Invalid action")
