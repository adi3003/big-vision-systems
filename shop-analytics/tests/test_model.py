"""Runs the real model on the sample. Skipped unless RUN_MODEL_TESTS=1."""
import json

import pytest
from fastapi.testclient import TestClient

import main
from shared.testing import empty

pytestmark = pytest.mark.model
client = TestClient(main.app)


def test_sample():
    path = main.HERE / "samples" / "shop.json"
    empty(main.system)
    number = client.post("/api/samples/shop").json()["videos"][0]
    main.system.jobs.wait()
    video = client.get(f"/api/videos/{number}").json()
    assert video["status"] == "done", video["message"]
    expected = json.loads(path.read_text(encoding="utf-8"))["expected"]
    counted = video["result"]["in"] + video["result"]["out"]
    assert abs(counted - expected["crossings"]) <= max(2, 0.25 * expected["crossings"]), (counted, expected)
    heat = client.get(f"/api/heat?camera={video['camera']}").json()
    assert sum(map(sum, heat["cells"]["all"])) > 0
