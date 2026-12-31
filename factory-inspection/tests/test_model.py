"""Runs the real model on the sample. Skipped unless RUN_MODEL_TESTS=1."""
import pytest
from fastapi.testclient import TestClient

import main

pytestmark = pytest.mark.model
client = TestClient(main.app)


def test_sample():
    for product in main.station.products():
        main.station.delete_product(product["id"])
    name = client.get("/api/start").json()["samples"][0]["name"]
    product = client.post(f"/api/samples/{name}").json()
    before = product["versions"][0]["result"]
    assert before["ranking"] > 0.8
    # Correct every part from the line. The names of the sample files say what they really show.
    for photo in client.get(f"/api/products/{product['id']}/photos").json():
        client.patch(f"/api/photos/{photo['id']}", json={"label": "defect" if "defect" in photo["name"] else "good"})
    after = client.post(f"/api/products/{product['id']}/learn").json()["versions"][1]["result"]
    assert after["ranking"] >= before["ranking"] - 0.03
