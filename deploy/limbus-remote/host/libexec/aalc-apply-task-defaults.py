import os
import stat
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from ruamel.yaml import YAML

desired = {"no_weekly_bonuses": 2, "set_lunacy_to_enkephalin": 2}
yaml = YAML()
yaml.preserve_quotes = True


def apply_defaults(path: Path) -> None:
    original = path.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise RuntimeError("Expected a regular AALC config file")
    with path.open(encoding="utf-8") as stream:
        cfg = yaml.load(stream)
    if not isinstance(cfg, dict) or not desired.keys() <= cfg.keys():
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
    print("AALC defaults: weekly bonus disabled permanently; at most 2 Lunacy refills", flush=True)


if __name__ == "__main__":
    apply_defaults(Path(sys.argv[1]))
