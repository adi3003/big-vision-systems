"""Helpers for the tests of all systems. No model is used: a stand-in tells the system what it "sees"."""
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient


def make_video(path: Path, frames: int = 50, fps: float = 10, size: tuple[int, int] = (320, 240)) -> Path:
    """A short grey video. What is in it does not matter, because the stand-in model does not look at it."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, size)
    for number in range(frames):
        writer.write(np.full((size[1], size[0], 3), 60 + number % 100, np.uint8))
    writer.release()
    return path


class FakeTracker:
    """Stands in for shared.models.Tracker. `script` gets the number of the look and returns the objects."""

    script = staticmethod(lambda look: [])

    def __init__(self, *args, **options):
        self.look = -1

    def next(self, frame) -> list[dict]:
        self.look += 1
        return type(self).script(self.look)


def thing(number: int, box, label: str = "person", score: float = 0.9) -> dict:
    return {"id": number, "label": label, "score": score, "box": [float(value) for value in box]}


def send_video(client: TestClient, system, path: Path, camera: str = "Test", recorded_at: str = "2026-12-01T10:00") -> dict:
    """Upload a video, wait until it is done and return it."""
    with open(path, "rb") as file:
        reply = client.post("/api/videos", files={"file": (path.name, file)}, data={"camera": camera, "recorded_at": recorded_at})
    assert reply.status_code == 200, reply.text
    system.jobs.wait()
    return client.get(f"/api/videos/{reply.json()['id']}").json()


def empty(system):
    """Start a test with an empty database and the default settings."""
    system.jobs.wait()
    for table in ("events", *system.jobs.tables[1:], "videos", "cameras", "settings"):
        system.db.run(f"DELETE FROM {table}")
    for name in ("videos", "files"):
        for path in (system.data / name).iterdir():
            path.unlink()
