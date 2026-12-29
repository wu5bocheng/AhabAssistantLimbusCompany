import base64
import gzip
import json
import lzma
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import GZIP, build  # noqa: E402 - standalone deployment test


class DeploymentBuildTest(unittest.TestCase):
    def test_embedded_wallet_is_canonical(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            build(output)
            template = json.loads((ROOT / "ssm/automation-guest.template.json").read_text())
            generated = json.loads((output / "automation-guest.json").read_text())
            old = template["mainSteps"][0]["inputs"]["runCommand"][0]
            new = generated["mainSteps"][0]["inputs"]["runCommand"][0]
            paths = GZIP.findall(old)
            compressed = re.findall(r"'(H4sI[A-Za-z0-9+/=]+)'", new)
            self.assertEqual(len(paths), len(compressed))
            for path, payload in zip(paths, compressed):
                self.assertEqual(gzip.decompress(base64.b64decode(payload)), (ROOT / path).read_bytes())
            self.assertNotIn("discord-wallet.patch", new)
            self.assertNotIn("WEEKLY_HARD_PATCH", new)
            self.assertNotIn("MIRROR_LOBBY_PATCH", new)
            self.assertNotIn("git apply", new)
            self.assertIn('as_lab configure "$mode"', new)
            self.assertIn("/run/limbus-managed-launch", new)
            self.assertTrue((output / "limbus-discord-log-router.zip").is_file())

    def test_compact_guest_is_same_launch_script(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            build(output)
            plain = json.loads((output / "automation-guest.json").read_text())
            compact = json.loads((output / "automation-guest.compact.json").read_text())
            expected = plain["mainSteps"][0]["inputs"]["runCommand"][0]
            expected = expected.replace("mode='{{ Mode }}'", 'mode="$1"', 1)
            expected = expected.replace("lifecycle='{{ HostLifecycle }}'", 'lifecycle="$2"', 1)
            commands = compact["mainSteps"][0]["inputs"]["runCommand"]
            payload = re.search(r"'([A-Za-z0-9+/=]+)'", commands[3]).group(1)
            decoded = lzma.decompress(base64.b64decode(payload)).decode()
            self.assertEqual(decoded, expected)
            self.assertEqual(compact["parameters"], plain["parameters"])
            self.assertEqual(compact["mainSteps"][0]["inputs"]["timeoutSeconds"],
                             plain["mainSteps"][0]["inputs"]["timeoutSeconds"])
            subprocess.run(["bash", "-n"], input="\n".join(commands), text=True, check=True)
            subprocess.run(["bash", "-n"], input=decoded, text=True, check=True)


if __name__ == "__main__":
    unittest.main()
