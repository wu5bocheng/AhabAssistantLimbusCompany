import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from provision_config import merge  # noqa: E402

DEFAULTS = {
    "AALC_AWS_ACCOUNT_ID": "123456789012",
    "AALC_INSTANCE_ID": "i-0123456789abcdef0",
    "AWS_REGION": "us-west-2",
    "AALC_LOG_CHANNEL_ID": "123456789012345678",
}


class ProvisionConfigTest(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    def test_legacy_host_fills_missing_settings(self):
        settings = merge({"AALC_HOST_LABEL": "existing"}, DEFAULTS, {
            "DNSName": "example.tailnet.ts.net.", "TailscaleIPs": ["100.64.0.1"],
        })
        self.assertEqual(settings["AALC_HOST_LABEL"], "existing")
        self.assertEqual(settings["AALC_TAILNET_NAME"], "example.tailnet.ts.net")
        self.assertEqual(settings["AALC_TAILNET_IP"], "100.64.0.1")
        self.assertEqual(merge(settings, DEFAULTS, {}), settings)

    @patch.dict("os.environ", {}, clear=True)
    def test_conflicting_identity_rejected(self):
        with self.assertRaises(RuntimeError):
            merge({"AALC_INSTANCE_ID": "i-12345678"}, DEFAULTS, {})
        with self.assertRaises(RuntimeError):
            merge({}, {}, {})
