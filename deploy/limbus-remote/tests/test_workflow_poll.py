import json
import unittest
from pathlib import Path


class WorkflowTest(unittest.TestCase):
    def test_command_poll_is_one_minute_and_readiness_is_fast(self):
        workflow = json.loads((Path(__file__).resolve().parents[1] / "stepfunctions/workflow.template.json").read_text())
        work, deadline = [branch["States"] for branch in workflow["States"]["Timed"]["Branches"]]
        self.assertEqual(work["WaitCommand"]["Seconds"], 60)
        self.assertEqual(work["WaitOnline"]["Seconds"], 10)
        self.assertEqual(deadline["WaitUntilDeadline"]["TimestampPath"], "$.job.deadline")

    def test_farm_has_long_independent_deadline_but_power_remains_exempt(self):
        workflow = json.loads((Path(__file__).resolve().parents[1] / "stepfunctions/workflow.template.json").read_text())
        deadline = workflow["States"]["Timed"]["Branches"][1]["States"]
        choices = {item["StringEquals"]: item["Next"] for item in deadline["CheckWatchMode"]["Choices"]}
        self.assertEqual(choices["farm"], "WaitFarmLimit")
        self.assertEqual(choices["power"], "FarmExempt")
        self.assertEqual(deadline["WaitFarmLimit"]["Seconds"], 43200)
        self.assertEqual(deadline["WaitFarmLimit"]["Next"], "StopOwnedBoot")
        self.assertEqual(deadline["StopOwnedBoot"]["Parameters"]["boot.$"], "$.boot")
