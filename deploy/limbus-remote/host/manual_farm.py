"""Request ten rounds on an already-running AALC desktop without queuing a job."""

import json
import os
import socket
import time
from pathlib import Path

from ruamel.yaml import YAML, YAMLError

REPO = Path("/opt/aalc-lab/source")
ROUNDS = 10
ADDRESS = ("127.0.0.1", 62333)


def compatible(profile):
    return (
        isinstance(profile, dict)
        and profile.get("mirror") is True
        and profile.get("simulator") is False
        and type(profile.get("skip_enkephalin")) is bool
        and type(profile.get("set_mirror_count")) is int
        and profile["set_mirror_count"] == ROUNDS
        and not any(profile.get(flag) for flag in (
            "daily_task", "get_reward", "buy_enkephalin", "re_claim_rewards", "infinite_dungeons",
        ))
        and not (profile.get("save_rewards") and profile.get("hard_mirror"))
    )


def request(repo=REPO, address=ADDRESS, wait_seconds=11):
    try:
        saved = YAML(typ="safe").load(repo / "config.yaml")
        if not compatible(saved):
            return "profile"
        path = repo / "logs" / "debugLog.log"
        initial = path.stat()
    except (OSError, ValueError, YAMLError):
        return "unready"

    try:
        # AALC rechecks the live profile and rejects busy or pending work. The
        # recovery entry point never turns this request into a queued run.
        with socket.create_connection(address, timeout=2) as connection:
            connection.sendall(f"resume-mirror|{ROUNDS}".encode("ascii"))
    except OSError:
        return "unready"

    deadline = time.monotonic() + wait_seconds
    identity, offset = (initial.st_dev, initial.st_ino), initial.st_size
    accepted = False
    while time.monotonic() < deadline:
        try:
            with path.open("rb") as stream:
                current = os.fstat(stream.fileno())
                current_identity = current.st_dev, current.st_ino
                if current_identity != identity or current.st_size < offset:
                    identity, offset = current_identity, 0
                stream.seek(offset)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    offset += len(line)
                    if line.endswith(f"AALC_MIRROR_RESUME_V1 {ROUNDS}\n".encode()):
                        accepted = True
                    if accepted and line.endswith(f"AALC_MIRROR_BUDGET_V1 0 {ROUNDS}\n".encode()):
                        return "accepted"
                    if "镜牢恢复启动已拒绝".encode() in line:
                        return "busy" if "已有任务".encode() in line else "profile"
                    if accepted and "脚本线程执行失败".encode() in line:
                        return "uncertain"
                    if time.monotonic() >= deadline:
                        return "uncertain"
        except FileNotFoundError:
            pass  # The current log can briefly be absent during rotation.
        time.sleep(0.25)
    return "uncertain"


if __name__ == "__main__":
    print(json.dumps({"result": request()}))
