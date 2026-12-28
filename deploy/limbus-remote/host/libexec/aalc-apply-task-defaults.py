import os
import stat
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from ruamel.yaml import YAML

desired = {"no_weekly_bonuses": 2, "set_lunacy_to_enkephalin": 2}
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
        if all(type(cfg[key]) is int and cfg[key] == value for key, value in desired.items()):
            return
        cfg.update(desired)
    with NamedTemporaryFile(
        "w", encoding="utf-8", prefix=".task-defaults-", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), stat.S_IMODE(original.st_mode))
            yaml.dump(cfg, stream)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    if mirror_retry:
        print("AALC mirror defaults: fight to last man; Team 1 floor 5 shop enabled", flush=True)
    else:
        print("AALC defaults: weekly bonus disabled permanently; at most 2 Lunacy refills", flush=True)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != "--mirror-retry"):
        raise SystemExit("Usage: aalc-apply-task-defaults.py CONFIG [--mirror-retry]")
    apply_defaults(Path(sys.argv[1]), mirror_retry="--mirror-retry" in sys.argv[2:])
