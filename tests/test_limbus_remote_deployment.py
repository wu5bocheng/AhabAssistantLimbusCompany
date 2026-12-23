"""Exercise the deployment build and mocked Discord stack from normal CI."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

DEPLOYMENT = Path(__file__).resolve().parents[1] / "deploy" / "limbus-remote"


def test_deployment_python_contracts():
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                   cwd=DEPLOYMENT, check=True)


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
def test_discord_dashboard_contracts():
    subprocess.run(["node", "tests/test_dashboard.cjs"], cwd=DEPLOYMENT, check=True)
