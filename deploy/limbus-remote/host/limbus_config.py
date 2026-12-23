"""Read non-secret deployment settings shared by the reporter and guest control.

Provision /etc/limbus-remote/config.json as a root-owned regular file; never
store tokens, webhooks, passwords or AWS credentials here.
"""
import json
import os
import stat
from pathlib import Path

CONFIG = Path("/etc/limbus-remote/config.json")

def _read():
    try:
        fd = os.open(CONFIG, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > 16384:
            raise RuntimeError("Unsafe Limbus configuration file")
        data = json.load(stream)
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k,v in data.items()):
        raise RuntimeError("Invalid Limbus configuration file")
    return data

_SETTINGS = _read()

def setting(name, default=""):
    return os.environ.get(name, _SETTINGS.get(name, default))
