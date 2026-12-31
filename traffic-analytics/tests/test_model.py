"""Runs the real models on the samples. Skipped unless RUN_MODEL_TESTS=1."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import model
from shared.testing import empty

pytestmark = pytest.mark.model
client = TestClient(main.app)


@pytest.mark.parametrize("path", sorted((main.HERE / "samples").glob("*.json")), ids=lambda path: path.stem)
def test_sample(path):
    empty(main.system)
    client.put("/api/settings", json={"keep_plates": "full"})
    number = client.post(f"/api/samples/{path.stem}").json()["videos"][0]
    main.system.jobs.wait()
    video = client.get(f"/api/videos/{number}").json()
    assert video["status"] == "done", video["message"]
    expected = json.loads(path.read_text(encoding="utf-8"))["expected"]
    rows = client.get("/api/vehicles").json()
    assert abs(len(rows) - expected["vehicles"]) <= max(1, expected["vehicles"] // 8)
    if expected.get("plates") and model.plates_ready():
        assert {row["plate"] for row in rows} & set(expected["plates"])
