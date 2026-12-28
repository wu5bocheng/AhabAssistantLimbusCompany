import runpy
import tempfile
import unittest
from pathlib import Path

from ruamel.yaml import YAML

SCRIPT = Path(__file__).resolve().parents[1] / "host/libexec/aalc-apply-task-defaults.py"
apply_defaults = runpy.run_path(str(SCRIPT))["apply_defaults"]


class MirrorRetryDefaultsTest(unittest.TestCase):
    def test_only_two_requested_settings_change(self):
        original = {
            "fight_to_last_man": False,
            "no_weekly_bonuses": 2,
            "set_lunacy_to_enkephalin": 3,
            "teams": {"1": {"ignore_shop": [1, 1, 0, 0, 1]}, "2": {"ignore_shop": [1] * 5}},
        }
        yaml = YAML()
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.yaml"
            yaml.dump(original, config)
            apply_defaults(config, mirror_retry=True)
            original["fight_to_last_man"] = True
            original["teams"]["1"]["ignore_shop"][4] = 0
            self.assertEqual(yaml.load(config), original)
            before = config.read_bytes()
            apply_defaults(config, mirror_retry=True)
            self.assertEqual(config.read_bytes(), before)

    def test_missing_profile_rejected_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.yaml"
            config.write_text("fight_to_last_man: false\n")
            before = config.read_bytes()
            with self.assertRaises(RuntimeError):
                apply_defaults(config, mirror_retry=True)
            self.assertEqual(config.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
