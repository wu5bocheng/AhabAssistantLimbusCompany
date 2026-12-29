"""Bounded, read-only diagnostic report for the managed Linux AALC host."""
import datetime as dt
import json
import re
import subprocess
from pathlib import Path

UNITS = ("aalc-lab-app.service", "aalc-discord-progress.service",
         "aalc-farm-watchdog.service", "aalc-managed-daily.service",
         "aalc-lab-auto-run.service", "aalc-lab-deadline.service")
ROOT = Path("/opt/aalc-lab/source")
ERROR = re.compile(r"crash|fatal|segfault|out of memory|oom.kill|killed process|exception|signal|watchdog|stopp(?:ing|ed)|start(?:ing|ed)|deactivated|restart|exit-code|core dump", re.I)

def command(*args):
    try:
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=12, check=False, text=True, errors="replace").stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""

def print_json(name, value):
    print(name + " " + json.dumps(value, ensure_ascii=False), flush=True)

def tail_filtered(path, pattern=ERROR, limit=12):
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 512 * 1024))
            lines = stream.read().decode("utf-8", "replace").splitlines()
        return [line[:220] for line in lines if pattern.search(line)][-limit:]
    except OSError:
        return []

def capture_incident(run_id, floor, count, signals):
    """Store only the game's window locally, and send a bounded diagnostic to
    the already collected watchdog service log. Failure never blocks recovery.
    """
    import os
    folder = Path("/var/lib/aalc-farm-watchdog/diagnostics")
    folder.mkdir(mode=0o700, exist_ok=True)
    name = f"{int(run_id)}-{int(dt.datetime.now().timestamp())}"
    home = Path("/home/aalclab")
    player = home / ".steam/root/steamapps/compatdata/1973530/pfx/drive_c/users/steamuser/AppData/LocalLow"
    games = [p for p in player.glob("*/*/Player.log") if "limbus" in str(p).lower()]
    summary = {"run": run_id, "floor": floor, "completed": count, "signals": list(signals),
               "game_pid": command("pgrep", "-x", "LimbusCompany.e").strip(),
               "unity": [{"mtime": p.stat().st_mtime, "errors": tail_filtered(p, limit=8)} for p in games],
               "kernel": command("journalctl", "-k", "-b", "--no-pager", "-g",
                                 "oom.kill|Out of memory|Killed process|segfault", "-n", "10", "-o", "short-iso")[-1600:]}
    script = r"""
import io, re, subprocess, sys
from PIL import ImageGrab
def run(*args):
    return subprocess.check_output(args, text=True, timeout=4).strip()
try:
    wid=run("xdotool","search","--onlyvisible","--name","^LimbusCompany$").splitlines()[-1]
    values=dict(re.findall(r"^(X|Y|WIDTH|HEIGHT)=(-?\d+)$",run("xdotool","getwindowgeometry","--shell",wid), re.M))
    x,y,w,h=(int(values[k]) for k in ("X","Y","WIDTH","HEIGHT"))
    if not 64 <= w <= 4096 or not 64 <= h <= 4096:
        raise ValueError("invalid window")
    im=ImageGrab.grab(bbox=(x,y,x+w,y+h),xdisplay=":88").convert("RGB")
    im.thumbnail((1280,720))
    im.save(sys.stdout.buffer, "JPEG", quality=75)
except Exception:
    sys.exit(1)
"""
    try:
        proc = subprocess.run(["/usr/sbin/runuser","-u","aalclab","--","/usr/bin/env",
                               "HOME=/home/aalclab","DISPLAY=:88","XAUTHORITY=/home/aalclab/.Xauthority",
                               str(ROOT / ".venv/bin/python"),"-B","-c",script],
                              capture_output=True, timeout=12, check=False)
        if proc.returncode == 0 and 0 < len(proc.stdout) <= 2_000_000:
            image = folder / (name + ".jpg")
            with image.open("xb") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(proc.stdout)
            summary["screenshot"] = str(image)
        else:
            summary["screenshot"] = "game window unavailable"
    except (OSError, subprocess.SubprocessError):
        summary["screenshot"] = "capture failed"
    report = folder / (name + ".json")
    with report.open("x", encoding="utf-8") as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(summary, out, ensure_ascii=False)
    for pattern in ("*.json", "*.jpg"):
        for old in sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)[6:]:
            old.unlink(missing_ok=True)
    print_json("AALC_INCIDENT", summary)


def main():
    print_json("release", command("/usr/sbin/runuser", "-u", "aalclab", "--", "git", "-C", str(ROOT), "rev-parse", "HEAD").strip())
    import hashlib
    for file in (Path("/opt/aalc-discord-progress/report_progress.py"),
                 Path("/opt/aalc-discord-progress/host_control.py"),
                 Path("/opt/aalc-discord-progress/manual_farm.py"),
                 Path("/opt/aalc-farm-watchdog/farm_watchdog.py"),
                 Path("/opt/aalc-farm-watchdog/diagnostics.py")):
        try:
            print_json("runtime_sha256", {"file": file.name, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()})
        except OSError:
            print_json("runtime_sha256", {"file": file.name, "sha256": None})
    for unit in UNITS:
        # Deliberately omit Environment/ExecStart (may contain private configuration).
        raw = command("systemctl", "show", unit, "--property=LoadState,ActiveState,SubState,Result,MainPID,NRestarts,ExecMainCode,ExecMainStatus,PartOf,BindsTo,Requires,After,ConsistsOf,BoundBy,ActiveEnterTimestamp,InactiveEnterTimestamp")
        fields = dict(x.split("=", 1) for x in raw.splitlines() if "=" in x)
        print_json("unit", {"name": unit, **fields})
    # Include only journal metadata for privileged restart commands, never full command lines.
    raw = "\n".join(command("journalctl", "-b", boot, "--no-pager", "-n", "300", "-t", "sudo", "-o", "json") for boot in ("-1", "0"))
    restart = []
    for line in raw.splitlines():
        try:
            item = json.loads(line)
            msg = item.get("MESSAGE", "")
            if not isinstance(msg, str) or "systemctl" not in msg or "aalc" not in msg:
                continue
            op = re.search(r"systemctl(?:\s+--[\w-]+)*\s+(start|stop|restart|try-restart)", msg)
            units = re.findall(r"aalc-[\w.-]+", msg)
            if op:
                restart.append({"timestamp": item.get("__REALTIME_TIMESTAMP"),
                                "action": op[1], "units": units[:8]})
        except (ValueError, TypeError):
            continue
    print_json("sudo_restart", restart[-12:])
    # Only relevant diagnostic lines. Avoid dumping config or credentials.
    kernel = "\n".join(command("journalctl", "-k", "-b", boot, "--no-pager", "-n", "350", "-o", "short-iso") for boot in ("-1", "0"))
    print_json("journal_boots", command("journalctl", "--list-boots", "--no-pager").splitlines()[-3:])
    print_json("kernel_errors", [line[:230] for line in kernel.splitlines()
                                 if re.search(r"oom.kill|out of memory|killed process|segfault|general protection", line, re.I)][-12:])
    state = Path("/var/lib/aalc-discord-progress/state.json")
    try:
        data = json.loads(state.read_text())
        run = data.get("run") or (data.get("farm_failure") or {}).get("run")
        print_json("progress", {k: run.get(k) for k in ("id","start","progress","count","floor","phase","paused","budget","settling")} if run else None)
    except (OSError, ValueError, TypeError, AttributeError):
        print_json("progress", "unavailable")
    home = Path("/home/aalclab")
    roots = [home / ".steam/root/steamapps/compatdata/1973530/pfx/drive_c/users/steamuser/AppData/LocalLow"]
    for root in roots:
        for path in sorted(root.glob("*/*/Player*.log"))[:12]:
            if "limbus" in str(path).lower():
                print_json("unity", {"file": path.name, "modified": dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(), "errors": tail_filtered(path)})
    print_json("incident_files", [p.name for p in sorted(Path("/var/lib/aalc-farm-watchdog/diagnostics").glob("*.json"))[-6:]])
    print_json("app_errors", tail_filtered(ROOT / "logs/debugLog.log", re.compile(r"^\[ERROR\]|Traceback|segmentation fault|截图失败|脚本线程执行失败"), 10))

if __name__ == "__main__":
    main()
