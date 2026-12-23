import base64
import gzip
import json
import re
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
            self.assertTrue((output / "limbus-discord-log-router.zip").is_file())

if __name__ == "__main__":
    unittest.main()
