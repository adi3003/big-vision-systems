"""Runs the real models on the sample. Skipped unless RUN_MODEL_TESTS=1."""
import json

import pytest
from fastapi.testclient import TestClient

import main
from shared.testing import empty

pytestmark = pytest.mark.model
client = TestClient(main.app)


def test_sample():
    expected = json.loads((main.HERE / "samples" / "warehouse.json").read_text(encoding="utf-8"))["expected"]
    empty(main.system)
    number = client.post("/api/samples/warehouse").json()["videos"][0]
    main.system.jobs.wait()
    video = client.get(f"/api/videos/{number}").json()
    assert video["status"] == "done", video["message"]
    assert video["result"]["most_people"] >= 1 and video["result"]["zone_on"] and video["result"]["metres_on"]
    if expected["in_zone_seconds"] > 3:
        assert video["result"]["alerts"]["danger zone"] >= 1
