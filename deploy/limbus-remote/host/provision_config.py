"""Fill missing non-secret settings on legacy hosts without replacing existing ones."""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile

from limbus_config import CONFIG, _read

REQUIRED = {
    "AALC_AWS_ACCOUNT_ID": r"[0-9]{12}",
    "AALC_INSTANCE_ID": r"i-[0-9a-f]{8,17}",
    "AWS_REGION": r"[a-z0-9-]+",
    "AALC_LOG_CHANNEL_ID": r"[1-9][0-9]{16,19}",
}


def merge(current, defaults, peer):
    result = dict(current)
    for key, value in defaults.items():
        if value and not result.get(key):
            result[key] = value
        elif key in REQUIRED and value and result.get(key) != value:
            raise RuntimeError(f"Conflicting host setting: {key}")
    name = peer.get("DNSName", "").rstrip(".")
    ips = peer.get("TailscaleIPs", [])
    if name and not result.get("AALC_TAILNET_NAME"):
        result["AALC_TAILNET_NAME"] = name
    if ips and not result.get("AALC_TAILNET_IP"):
        result["AALC_TAILNET_IP"] = ips[0]
    for key, pattern in REQUIRED.items():
        if not re.fullmatch(pattern, os.environ.get(key, result.get(key, ""))):
            raise RuntimeError(f"Missing or invalid host setting: {key}")
    return result


def main():
    defaults = json.loads(base64.b64decode(sys.argv[1], validate=True))
    current = _read()
    peer = {}
    if not current.get("AALC_TAILNET_NAME") or not current.get("AALC_TAILNET_IP"):
        try:
            status = subprocess.run(["/usr/bin/tailscale", "status", "--json"],
                                    capture_output=True, text=True, timeout=8, check=True)
            peer = json.loads(status.stdout).get("Self") or {}
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    merged = merge(current, defaults, peer)
    if merged == current:
        print("unchanged")
        return
    CONFIG.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=CONFIG.parent, delete=False) as stream:
        try:
            os.fchmod(stream.fileno(), 0o644)
            json.dump(merged, stream, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(stream.name, CONFIG)
        finally:
            if os.path.exists(stream.name):
                os.unlink(stream.name)
    print("changed")


if __name__ == "__main__":
    main()
