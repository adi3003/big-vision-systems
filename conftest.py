"""Shared test setup: find the folder "shared", keep test data out of the real database, and skip the slow model tests."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="big-vision-test-")      # must be set before a system is imported
os.environ.pop("ALERT_WEBHOOK", None)


def pytest_collection_modifyitems(items):
    if os.getenv("RUN_MODEL_TESTS") != "1":
        for item in items:
            if item.get_closest_marker("model"):
                item.add_marker(pytest.mark.skip(reason="set RUN_MODEL_TESTS=1 to run"))
