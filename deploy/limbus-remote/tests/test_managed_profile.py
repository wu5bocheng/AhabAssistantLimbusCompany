import json
import runpy
import tempfile
import unittest
from pathlib import Path

from ruamel.yaml import YAML

HOST = Path(__file__).resolve().parents[1] / "host"
apply_profile = runpy.run_path(str(HOST / "libexec/aalc-apply-task-defaults.py"))["apply_managed_profile"]
PROFILE = HOST / "task-profile.json"
EXAMPLE = HOST.parents[2] / "assets/config/config.example.yaml"


class ManagedProfileTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.config = Path(self.directory.name) / "config.yaml"
        self.marker = self.config.with_name("config.yaml.managed-profile.sha256")
        self.profile = Path(self.directory.name) / "profile.json"
        self.yaml = YAML()
        self.original = {
            "fight_to_last_man": False,
            "no_weekly_bonuses": 2,
            "set_lunacy_to_enkephalin": 3,
            "teams": {"1": {"ignore_shop": [1, 1, 0, 0, 1]}, "2": {"ignore_shop": [1] * 5}},
        }
        self.yaml.dump(self.original, self.config)
        self.config.chmod(0o640)

    def test_reviewed_profile_only_updates_selected_fields(self):
        self.assertTrue(apply_profile(self.config, PROFILE))
        self.original["fight_to_last_man"] = True
        self.original["teams"]["1"]["ignore_shop"][4] = 0
        self.assertEqual(self.yaml.load(self.config), self.original)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        self.assertTrue(self.marker.exists())

    def test_same_revision_does_not_overwrite_manual_changes(self):
        apply_profile(self.config, PROFILE)
        self.yaml.dump(self.original, self.config)
        before = self.config.read_bytes()
        self.assertFalse(apply_profile(self.config, PROFILE))
        self.assertEqual(self.config.read_bytes(), before)
        self.profile.write_text(json.dumps([{"path": ["fight_to_last_man"], "value": True}]))
        self.assertTrue(apply_profile(self.config, self.profile))
        self.assertTrue(self.yaml.load(self.config)["fight_to_last_man"])

    def test_invalid_path_or_type_leaves_file_and_marker_untouched(self):
        for bad in (
            {"path": ["teams", "1", "ignore_shop", 5], "value": 0},
            {"path": ["fight_to_last_man"], "value": 1},
            {"path": ["not_a_setting"], "value": True},
        ):
            with self.subTest(bad=bad):
                self.profile.write_text(json.dumps([{"path": ["no_weekly_bonuses"], "value": 1}, bad]))
                before = self.config.read_bytes()
                with self.assertRaises(ValueError):
                    apply_profile(self.config, self.profile)
                self.assertEqual(self.config.read_bytes(), before)
                self.assertFalse(self.marker.exists())

    def test_profile_matches_current_example_schema(self):
        self.config.write_bytes(EXAMPLE.read_bytes())
        self.assertTrue(apply_profile(self.config, PROFILE))
        config = self.yaml.load(self.config)
        self.assertTrue(config["fight_to_last_man"])
        self.assertEqual(config["teams"]["1"]["ignore_shop"][4], 0)


if __name__ == "__main__":
    unittest.main()
