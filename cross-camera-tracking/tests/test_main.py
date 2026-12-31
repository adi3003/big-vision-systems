"""The whole system, with a stand-in for the models. The width of a box says who it is: 20 and 24 pixels are two people."""
import io
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import main
import model
import pipeline
from shared.testing import FakeTracker, empty, make_video, send_video, thing

client = TestClient(main.app)
LOOKS = {20: 0, 24: 70, 30: 25}                # width -> direction. The similarity is the cosine of the angle between two people
WHOLE_PICTURE = [[0, 100], [100, 100], [100, 0], [0, 0]]


def person(number: int, width: int, x: float):
    return thing(number, [x - width / 2, 70, x + width / 2, 150])


def door(look: int) -> list[dict]:
    """10 looks per second. Two people for 3 seconds, and somebody for half a second."""
    return ([person(1, 20, 100), person(2, 24, 200)] if look < 30 else []) + ([person(3, 30, 260)] if look < 5 else [])


def shop(look: int) -> list[dict]:
    return [person(1, 20, 150)] if look < 20 else []


class Cameras(FakeTracker):
    scripts = []

    def next(self, frame):
        self.look += 1
        return self.now(self.look)

    def __init__(self, *args, **options):
        super().__init__()
        self.now = type(self).scripts.pop(0)


def describe(pictures) -> np.ndarray:
    angle = math.radians(LOOKS[pictures[0].shape[1]])
    return np.array([math.cos(angle), math.sin(angle)], np.float32)


@pytest.fixture
def watch(tmp_path, monkeypatch):
    empty(main.system)
    monkeypatch.setattr(pipeline, "Tracker", Cameras)
    monkeypatch.setattr(model, "describe", describe)
    client.put("/api/settings", json={"looks": 10, "limit": 0.95})
    path = make_video(tmp_path / "video.avi", 40)

    def send(script, camera: str, time: str) -> dict:
        Cameras.scripts = [script]
        video = send_video(client, main.system, path, camera, time)
        assert video["status"] == "done", video["message"]
        return video

    return send


def people(query: str = "") -> list[list[str]]:
    """The cameras of every person."""
    return [[walk["camera"] for walk in entry["walks"]] for entry in client.get(f"/api/people?{query}").json()]


def test_the_same_person_in_two_cameras(watch):
    first = watch(door, "Door", "2026-12-01T10:00")["result"]
    assert (first["people"], first["seen_elsewhere"], first["walks"], first["not_used"]) == (2, 0, 2, 1)
    second = watch(shop, "Shop", "2026-12-01T10:05")["result"]
    assert (second["people"], second["seen_elsewhere"]) == (1, 1)
    assert people("only_moved=true") == [["Door", "Shop"]] and sorted(people()) == [["Door"], ["Door", "Shop"]]
    entry = client.get("/api/people?only_moved=true").json()[0]
    assert entry["minutes"] == 5 and client.get(f"/files/{entry['picture']}").status_code == 200


def test_the_order_of_the_videos_does_not_matter(watch):
    watch(shop, "Shop", "2026-12-01T10:05")
    watch(door, "Door", "2026-12-01T10:00")
    assert people("only_moved=true") == [["Door", "Shop"]]


def test_another_day_is_another_person(watch):
    watch(door, "Door", "2026-12-01T10:00")
    assert watch(shop, "Shop", "2026-12-02T10:00")["result"]["seen_elsewhere"] == 0


@pytest.mark.parametrize("metres, seen_elsewhere", [(100, 1), (5000, 0)])
def test_nobody_walks_5_kilometres_in_5_minutes(watch, metres, seen_elsewhere):
    for name, x in (("Door", 0), ("Shop", metres)):
        main.system.save_camera(name, {"floor": WHOLE_PICTURE, "width": 16, "length": 12, "x": x})
    watch(door, "Door", "2026-12-01T10:00")
    video = watch(shop, "Shop", "2026-12-01T10:05")
    assert video["result"]["seen_elsewhere"] == seen_elsewhere and video["result"]["plan_on"] is True
    entry = next(entry for entry in client.get("/api/people").json() if any(walk["video"] == video["id"] for walk in entry["walks"]))
    path = client.get(f"/api/people/{entry['person']}/path").json()
    assert path[-1]["camera"] == "Shop" and path[-1]["points"][0] == pytest.approx([metres + 7.5, 4.5], abs=0.02)


def test_a_person_corrects_the_result(watch):
    watch(door, "Door", "2026-12-01T10:00")
    watch(shop, "Shop", "2026-12-01T10:05")
    entry = client.get("/api/people?only_moved=true").json()[0]
    alone = client.post(f"/api/walks/{entry['walks'][1]['id']}/split").json()
    assert alone["person"] != entry["person"] and people("only_moved=true") == []
    other = next(one for one in client.get("/api/people").json() if one["person"] not in (entry["person"], alone["person"]))
    joined = client.post(f"/api/people/{alone['person']}/join", json={"with": other["person"]}).json()
    assert [walk["camera"] for walk in joined["walks"]] == ["Door", "Shop"] and {walk["id"] for walk in joined["walks"]} == {alone["walks"][0]["id"], other["walks"][0]["id"]}
    main.link_again("2026-12-01")
    assert len(people("only_moved=true")) == 1                                                  # the decision stays


def test_bad_corrections(watch):
    watch(door, "Door", "2026-12-01T10:00")
    watch(shop, "Shop", "2026-12-02T10:00")
    numbers = [entry["person"] for entry in client.get("/api/people").json()]
    assert client.post(f"/api/people/{numbers[0]}/join", json={"with": numbers[0]}).status_code == 400
    assert client.post(f"/api/people/{numbers[0]}/join", json={"with": 999}).status_code == 404
    assert client.post(f"/api/people/{numbers[0]}/join", json={"with": numbers[1]}).status_code == 409      # another day
    walk = client.get(f"/api/people/{numbers[0]}").json()["walks"][0]["id"]
    assert client.post(f"/api/walks/{walk}/split").status_code == 409 and client.post("/api/walks/999/split").status_code == 404


def test_alerts(watch):
    client.put("/api/settings", json={"stay_minutes": 4, "closed": "09:00-11:00"})
    watch(door, "Door", "2026-12-01T10:00")
    watch(shop, "Shop", "2026-12-01T10:05")
    events = client.get("/api/events").json()["events"]
    assert sorted(event["kind"] for event in events) == ["building is closed", "building is closed", "long stay"]      # once per person
    long = next(event for event in events if event["kind"] == "long stay")
    assert long["text"].endswith("has been here for 5 minutes") and long["camera"] == "Shop" and long["picture"]


def test_search_and_similar(watch, monkeypatch):
    watch(door, "Door", "2026-12-01T10:00")
    watch(shop, "Shop", "2026-12-01T10:05")
    monkeypatch.setattr(model, "cut_person", lambda photo: photo)
    output = io.BytesIO()
    Image.new("RGB", (24, 80)).save(output, "PNG")
    found = client.post("/api/search", files={"file": ("photo.png", output.getvalue())}).json()
    assert len(found) == 3 and found[0]["similar"] == 1 and found[1]["similar"] == pytest.approx(math.cos(math.radians(70)), abs=0.001)
    walk = client.get(f"/api/people/{found[0]['person']}").json()["walks"][0]["id"]
    assert [other["similar"] < 0.5 for other in client.get(f"/api/walks/{walk}/similar").json()] == [True, True]
    assert client.post("/api/search", files={"file": ("photo.png", b"text")}).status_code == 400


def test_report(watch):
    watch(door, "Door", "2026-12-01T10:00")
    watch(shop, "Shop", "2026-12-01T10:05")
    reply = client.get("/api/history").json()
    assert (reply["people"], reply["more_cameras"]) == (2, 1) and reply["rows"] == [{"label": "2026-12-01 10:00", "people": 2}]
    assert reply["moves"] == [{"from": "Door", "to": "Shop", "people": 1, "seconds": pytest.approx(297.1, abs=0.15)}]
    assert reply["cameras"] == [{"camera": "Door", "people": 2}, {"camera": "Shop", "people": 1}]
    assert client.get("/api/history.csv").text.count("\n") == 4
    assert client.get("/api/history?group=week").status_code == 400


def test_old_descriptions_are_deleted_and_the_times_stay(watch):
    video = watch(shop, "Shop", "2026-12-01T10:05")
    main.system.db.run("UPDATE videos SET added_at = '2020-01-01 00:00:00'")
    main.system.jobs.forget_old()
    entry = client.get("/api/people").json()[0]
    assert entry["picture"] == "" and entry["walks"][0]["seconds"] == pytest.approx(1.9)
    assert client.get(f"/api/walks/{entry['walks'][0]['id']}/similar").status_code == 410
    assert not list((main.system.data / "files").glob(f"{video['id']}-*"))


def test_delete_a_person(watch):
    watch(shop, "Shop", "2026-12-01T10:05")
    entry = client.get("/api/people").json()[0]
    assert client.delete(f"/api/people/{entry['person']}").status_code == 200
    assert client.get("/api/people").json() == [] and client.get(f"/files/{entry['picture']}").status_code == 404
    assert client.delete(f"/api/people/{entry['person']}").status_code == 404


def test_page():
    assert "Cross-camera tracking" in client.get("/").text
