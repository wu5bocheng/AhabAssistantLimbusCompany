#!/usr/bin/env python3
"""Build the deployment assets from canonical source. No credentials or AWS calls."""
import argparse
import base64
import gzip
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GZIP = re.compile(r"@@GZIP:([a-zA-Z0-9_/.-]+)@@")

def build(output, controller_arn=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    guest = json.loads((ROOT / "ssm/automation-guest.template.json").read_text())
    def embed(match):
        source = (ROOT / match[1]).resolve()
        if not source.is_relative_to(ROOT) or not source.is_file():
            raise ValueError("Invalid embedded source")
        return base64.b64encode(gzip.compress(source.read_bytes(), mtime=0)).decode("ascii")
    script = guest["mainSteps"][0]["inputs"]["runCommand"][0]
    guest["mainSteps"][0]["inputs"]["runCommand"][0] = GZIP.sub(embed, script)
    if "@@GZIP:" in guest["mainSteps"][0]["inputs"]["runCommand"][0]:
        raise ValueError("Unresolved source marker")
    (output / "automation-guest.json").write_text(json.dumps(guest, indent=2) + "\n")
    (output / "discord-guest.json").write_bytes((ROOT / "ssm/discord-guest.json").read_bytes())
    if controller_arn:
        if not re.fullmatch(r"arn:[a-z0-9-]+:lambda:[a-z0-9-]+:[0-9]{12}:function:[A-Za-z0-9_-]+", controller_arn):
            raise ValueError("Invalid controller Lambda ARN")
        workflow = (ROOT / "stepfunctions/workflow.template.json").read_text()
        (output / "workflow.json").write_text(workflow.replace("@@CONTROLLER_ARN@@", controller_arn))
    for folder in sorted((ROOT / "lambda").iterdir()):
        if folder.is_dir():
            with zipfile.ZipFile(output / (folder.name + ".zip"), "w", zipfile.ZIP_DEFLATED) as archive:
                for source in sorted(folder.glob("index.*")):
                    info = zipfile.ZipInfo(source.name, (1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, source.read_bytes())

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", required=True)
    ap.add_argument("--controller-arn")
    args = ap.parse_args()
    build(args.output, args.controller_arn)
