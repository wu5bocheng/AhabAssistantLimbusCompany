import hashlib
import json
import os
import stat
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from ruamel.yaml import YAML

desired = {"no_weekly_bonuses": 2, "set_lunacy_to_enkephalin": 3, "skip_enkephalin": False}
yaml = YAML()
yaml.preserve_quotes = True


def apply_defaults(path: Path, *, mirror_retry: bool = False) -> None:
    original = path.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise RuntimeError("Expected a regular AALC config file")
    with path.open(encoding="utf-8") as stream:
        cfg = yaml.load(stream)
    if not isinstance(cfg, dict):
        raise RuntimeError("Expected the saved AALC task settings")
    if mirror_retry:
        # Only update the two approved settings in the personal host profile.
        # Do not rewrite weekly bonuses, Lunacy refills or other floors.
        team = cfg.get("teams", {}).get("1", {})
        shop = team.get("ignore_shop")
        if type(cfg.get("fight_to_last_man")) is not bool or not isinstance(shop, list) or len(shop) != 5:
            raise RuntimeError("Expected AALC Team 1 mirror settings")
        if cfg["fight_to_last_man"] is True and shop[4] == 0:
            return
        cfg["fight_to_last_man"] = True
        shop[4] = 0
    else:
        if not desired.keys() <= cfg.keys():
            raise RuntimeError("Expected the saved AALC task settings")
        if all(type(cfg[key]) is type(value) and cfg[key] == value for key, value in desired.items()):
            return
        cfg.update(desired)
    atomic_write(path, stat.S_IMODE(original.st_mode), lambda stream: yaml.dump(cfg, stream))
    if mirror_retry:
        print("AALC mirror defaults: fight to last man; Team 1 floor 5 shop enabled", flush=True)
    else:
        print("AALC defaults: weekly bonus disabled permanently; at most 3 Lunacy refills", flush=True)


def atomic_write(path, mode, write):
    with NamedTemporaryFile(
        "w", encoding="utf-8", prefix=".task-defaults-", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), mode)
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def apply_managed_profile(path: Path, profile: Path) -> bool:
    """Apply a reviewed set of scalar changes once per profile revision.

    The local marker is intentionally ignored by Git. Never copy or replace the
    saved configuration as a whole with a repository template.
    """
    payload = profile.read_bytes()
    revision = hashlib.sha256(payload).hexdigest()
    marker = path.with_name(path.name + ".managed-profile.sha256")
    if not path.exists():
        print("AALC managed profile: config not created yet; deferred", flush=True)  # noqa: T201
        return False
    original = path.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise RuntimeError("Expected a regular AALC config file")
    if marker.exists() and marker.read_text(encoding="ascii").strip() == revision:
        return False
    changes = json.loads(payload)
    if not isinstance(changes, list) or not changes:
        raise ValueError("Expected a nonempty managed profile change list")
    with path.open(encoding="utf-8") as stream:
        cfg = yaml.load(stream)
    if not isinstance(cfg, dict):
        raise RuntimeError("Expected the saved AALC task settings")
    seen = set()
    changed = False
    for entry in changes:
        if not isinstance(entry, dict) or set(entry) != {"path", "value"}:
            raise ValueError("Expected path and value in each managed profile change")
        keys, value = entry["path"], entry["value"]
        if (not isinstance(keys, list) or not keys
                or any(type(key) not in (str, int) for key in keys)
                or type(value) not in (bool, int, float, str)):
            raise ValueError("Expected a nonempty path and scalar value")
        if tuple(keys) in seen:
            raise ValueError("Duplicate managed profile path")
        seen.add(tuple(keys))
        current = cfg
        for key in keys[:-1]:
            current = profile_child(current, key)
        previous = profile_child(current, keys[-1])
        if not isinstance(previous, type(value)) or (type(value) is int and isinstance(previous, bool)):
            raise ValueError(f"Managed profile type mismatch at {keys!r}")
        if previous != value:
            current[keys[-1]] = value
            changed = True
    if changed:
        atomic_write(path, stat.S_IMODE(original.st_mode), lambda stream: yaml.dump(cfg, stream))
    atomic_write(marker, 0o600, lambda stream: stream.write(revision + "\n"))
    print(f"AALC managed profile applied: {revision[:12]} ({len(changes)} fields)", flush=True)  # noqa: T201
    return True


def profile_child(parent, key):
    if isinstance(parent, dict) and type(key) is str and key in parent:
        return parent[key]
    if isinstance(parent, list) and type(key) is int and 0 <= key < len(parent):
        return parent[key]
    raise ValueError(f"Managed profile path is missing or invalid at {key!r}")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != "--mirror-retry"):
        raise SystemExit("Usage: aalc-apply-task-defaults.py CONFIG [--mirror-retry]")
    apply_defaults(Path(sys.argv[1]), mirror_retry="--mirror-retry" in sys.argv[2:])
