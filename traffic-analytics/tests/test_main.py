"""The whole system, with a stand-in for the models: three vehicles drive through a short video."""
import pytest
from fastapi.testclient import TestClient

import main
import model
import pipeline
from history import numbers, speed_of_85
from shared.testing import FakeTracker, empty, make_video, send_video, thing

client = TestClient(main.app)
# A flat view from above: 320 x 240 pixels are 16 x 12 metres, so one metre is 20 pixels.
SETUP = {"line": [[0, 50], [100, 50]], "road": [[0, 100], [100, 100], [100, 0], [0, 0]], "width": 16, "length": 12}


def car(number: int, look: int, start: float, metres_per_second: float, x: float = 100, label: str = "car"):
    """A car that drives up or down in the picture. There are 10 looks per second."""
    bottom = start + look / 10 * metres_per_second * 20
    return [thing(number, [x, bottom - 30, x + 40, bottom], label)] if 35 < bottom < 230 else []


class Road(FakeTracker):
    @staticmethod
    def script(look):
        # Car 1 drives down at 5 m/s = 18 km/h, car 2 up at 4 m/s, and a truck stands still and never crosses the line.
        return car(1, look, 40, 5) + car(2, look, 225, -4, x=200) + car(3, look, 60, 0, x=20, label="truck")


@pytest.fixture
def path(tmp_path, monkeypatch):
    empty(main.system)
    monkeypatch.setattr(pipeline, "Tracker", Road)
    monkeypatch.setattr(model, "plates_ready", lambda: False)
    main.system.save_camera("Test", SETUP)
    return make_video(tmp_path / "road.avi", 60)


def test_counts_directions_and_speeds(path):
    video = send_video(client, main.system, path)
    assert video["status"] == "done", video["message"]
    assert video["result"]["vehicles"] == 2 and video["result"]["speed_on"] is True
    rows = {row["direction"]: row for row in client.get(f"/api/vehicles?video={video['id']}").json()}
    assert rows["A to B"]["kmh"] == pytest.approx(18, abs=0.2) and rows["B to A"]["kmh"] == pytest.approx(14.4, abs=0.2)
    assert rows["A to B"]["at"] == "2026-12-01 10:00:00" and client.get(f"/files/{rows['A to B']['picture']}").status_code == 200


def test_without_a_road_rectangle_there_is_no_speed(path):
    client.put("/api/cameras/Test", json={"line": SETUP["line"]})
    video = send_video(client, main.system, path)
    assert video["result"]["vehicles"] == 2 and video["result"]["speed_on"] is False
    assert {row["kmh"] for row in client.get("/api/vehicles").json()} == {None}


def test_alerts_for_speed_and_wrong_way(path):
    client.put("/api/cameras/Test", json={**SETUP, "allowed": "A to B"})
    client.put("/api/settings", json={"limit_kmh": 10, "tolerance_kmh": 5})
    send_video(client, main.system, path)
    found = {event["kind"]: event["text"] for event in client.get("/api/events").json()["events"]}
    assert found == {"too fast": "car with 18 km/h, the limit is 10", "wrong way": "car drove the wrong way, from B to A"}


class Reader:
    """Reads the plate of car 1, with a mistake in every third picture."""
    count = 0

    def find(self, frame):
        return [[118, y, 122, y + 2] for y in range(40, 230, 20)]        # one of them is always on car 1

    def read(self, frame, box):
        Reader.count += 1
        return ("AB12C0" if Reader.count % 3 == 0 else "AB12CD"), 0.9


def test_plates_are_voted_masked_and_found_on_the_watch_list(path, monkeypatch):
    monkeypatch.setattr(model, "plates_ready", lambda: True)
    monkeypatch.setattr(model, "PlateReader", Reader)
    client.put("/api/settings", json={"watch_list": "AB 12 CD"})
    send_video(client, main.system, path)
    rows = {row["direction"]: row for row in client.get("/api/vehicles").json()}
    assert rows["A to B"]["plate"] == "***2CD" and rows["B to A"]["plate"] == ""
    assert [event["text"] for event in client.get("/api/events").json()["events"]] == ["Plate AB12CD is on the list"]
    client.put("/api/settings", json={"keep_plates": "full"})
    send_video(client, main.system, path, recorded_at="2026-12-02T10:00")
    assert len(client.get("/api/vehicles?plate=b12c").json()) == 1


def test_traffic_jam(path, monkeypatch):
    monkeypatch.setattr(Road, "script", staticmethod(lambda look: [thing(n, [20 + 60 * n, 60, 60 + 60 * n, 90]) for n in range(4)]))
    client.put("/api/settings", json={"jam_vehicles": 4, "jam_seconds": 2})
    send_video(client, main.system, path)
    events = client.get("/api/events").json()["events"]
    assert [event["kind"] for event in events] == ["traffic jam"] and events[0]["at"] == "2026-12-01 10:00:00"


def test_history_per_hour_and_per_day(path):
    for time in ("2026-12-01T10:00", "2026-12-01T10:30", "2026-12-01T11:00", "2026-12-02T10:00"):
        send_video(client, main.system, path, recorded_at=time)
    hours = client.get("/api/history").json()
    assert [(row["label"], row["vehicles"]) for row in hours["rows"]] == [("2026-12-01 10:00", 4), ("2026-12-01 11:00", 2), ("2026-12-02 10:00", 2)]
    assert [row["vehicles"] for row in client.get("/api/history?group=day").json()["rows"]] == [6, 2]
    part = client.get("/api/history?start=2026-12-01T10:30&end=2026-12-02T00:00&camera=Test").json()
    assert part["total"]["vehicles"] == 4 and part["types"] == [{"label": "car", "vehicles": 4}]
    assert client.get("/api/history?group=year").status_code == 400
    assert client.get("/api/vehicles.csv").text.count("\n") == 9


def test_numbers_of_a_group():
    assert speed_of_85(list(range(1, 101))) == 85 and speed_of_85([50]) == 50 and speed_of_85([]) is None
    group = [{"direction": "A to B", "kmh": kmh} for kmh in (40, 50, 60, None)]
    assert numbers(group, 50) == {"vehicles": 4, "a_to_b": 4, "b_to_a": 0, "measured": 3, "typical_kmh": 50, "v85": 60, "too_fast": 0.333}


def test_page():
    assert "Traffic analytics" in client.get("/").text
    for name in ("style.css", "system.css", "ui.js", "system.js", "charts.js"):
        assert client.get(f"/shared/{name}").status_code == 200
