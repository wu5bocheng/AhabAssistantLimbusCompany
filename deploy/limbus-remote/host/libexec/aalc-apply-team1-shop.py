import json
import os
import stat
import sys
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile

config, pending = map(Path, sys.argv[1:])
if not pending.is_file():
    raise SystemExit(0)
assert not pending.is_symlink() and config.is_file() and not config.is_symlink()
request = json.loads(pending.read_text(encoding="utf-8"))
assert request == {"team": "1", "ignore_floors": [1, 2, 5]}

from ruamel.yaml import YAML  # noqa: E402 - no dependency needed for an absent request

original = config.read_bytes()
yaml = YAML()
yaml.preserve_quotes = True
data = yaml.load(original.decode("utf-8"))
team = data["teams"]["1"]
old = list(team["ignore_shop"])
assert len(old) == 5 and all(isinstance(v, int) and v in (0, 1) for v in old)
for floor in request["ignore_floors"]:
    team["ignore_shop"][floor - 1] = 1
expected = list(team["ignore_shop"])
assert expected[2:4] == old[2:4]
buffer = StringIO()
yaml.dump(data, buffer)
reader = YAML(typ="safe")
baseline = reader.load(original.decode("utf-8"))
baseline["teams"]["1"]["ignore_shop"] = expected
assert reader.load(buffer.getvalue()) == baseline, "Unrelated profile change"

when = datetime.now(timezone.utc)
backup = pending.parent / ("config-before-shop-" + when.strftime("%Y%m%dT%H%M%S.%fZ") + ".yaml")
with backup.open("xb") as f:
    f.write(original)
temp = None
try:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=config.parent, delete=False) as f:
        temp = Path(f.name)
        os.chmod(temp, stat.S_IMODE(config.stat().st_mode))
        f.write(buffer.getvalue())
        f.flush()
        os.fsync(f.fileno())
    assert config.read_bytes() == original, "Config changed while preparing"
    temp.replace(config)
    assert reader.load(config.read_text(encoding="utf-8"))["teams"]["1"]["ignore_shop"] == expected
    receipt = pending.parent / "applied.json"
    receipt.write_text(json.dumps({"when":when.isoformat(),"team":"1","ignore_shop":expected})+"\n",encoding="utf-8")
    pending.unlink()
    print("Applied Team 1 ignore_shop:", expected, flush=True)
finally:
    if temp is not None:
        temp.unlink(missing_ok=True)
