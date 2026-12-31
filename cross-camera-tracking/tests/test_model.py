"""Runs the real models on the sample. Skipped unless RUN_MODEL_TESTS=1."""
import json

import pytest
from fastapi.testclient import TestClient

import main
from shared.testing import empty

pytestmark = pytest.mark.model
client = TestClient(main.app)


def test_sample():
    expected = json.loads((main.HERE / "samples" / "two-cameras.json").read_text(encoding="utf-8"))["expected"]
    empty(main.system)
    numbers = client.post("/api/samples/two-cameras").json()["videos"]
    main.system.jobs.wait()
    for number in numbers:
        video = client.get(f"/api/videos/{number}").json()
        assert video["status"] == "done", video["message"]
    people = client.get("/api/people").json()
    assert people and abs(len(people) - expected["people"]) <= max(3, expected["people"] // 2)
    assert any(person["cameras"] > 1 for person in people)
