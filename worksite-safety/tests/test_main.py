"""The whole system, with a stand-in for the models: one worker and one forklift in a short video."""
import pytest
from fastapi.testclient import TestClient

import main
import model
import pipeline
from shared.testing import FakeTracker, empty, make_video, send_video, thing

client = TestClient(main.app)
# A flat view from above: 320 x 240 pixels are 16 x 12 metres, so one metre is 20 pixels. The zone is on the right.
SETUP = {"zone": [[70, 0], [100, 0], [100, 100], [70, 100]], "ground": [[0, 100], [100, 100], [100, 0], [0, 0]], "width": 16, "length": 12}


class Site(FakeTracker):
    @staticmethod
    def script(look):
        """10 looks per second, for 10 seconds. The worker enters the zone at 5 s, the forklift passes them at about 2 s."""
        x = 100 if look < 50 else 260
        worker = thing(1, [x - 15, 60, x + 15, 120])
        fork = 300 - 10 * look
        return [worker] + ([thing(2, [fork - 25, 70, fork + 25, 130], "forklift")] if fork > 30 else [])


class Gear:
    """Sees no helmet all the time, and a vest."""

    def find(self, frame):
        return [{"label": "no helmet", "score": 0.9, "box": [x - 5, 60, x + 5, 70]} for x in (100, 260)] + [{"label": "vest", "score": 0.9, "box": [90, 75, 110, 95]}]


@pytest.fixture
def path(tmp_path, monkeypatch):
    empty(main.system)
    monkeypatch.setattr(pipeline, "Tracker", Site)
    monkeypatch.setattr(model, "gear_ready", lambda: False)
    main.system.save_camera("Test", SETUP)
    client.put("/api/settings", json={"looks": 10})
    return make_video(tmp_path / "site.avi", 100)


def test_zone_and_machine(path):
    video = send_video(client, main.system, path)
    assert video["status"] == "done", video["message"]
    result = video["result"]
    assert result["alerts"] == {"danger zone": 1, "close to a machine": 1, "no helmet": 0, "no vest": 0} and result["gear_on"] is False
    events = {event["kind"]: event for event in client.get("/api/events").json()["events"]}
    assert events["danger zone"]["at"] == "2026-12-01 10:00:05" and events["danger zone"]["details"]["lasted"] == pytest.approx(4.9, abs=0.2)
    assert events["close to a machine"]["seconds"] == pytest.approx(1.6, abs=0.21)
    assert client.get(f"/files/{events['danger zone']['picture']}").status_code == 200


def test_gear(path, monkeypatch):
    monkeypatch.setattr(model, "gear_ready", lambda: True)
    monkeypatch.setattr(model, "GearFinder", Gear)
    assert send_video(client, main.system, path)["result"]["alerts"]["no helmet"] == 1                 # one long case, not one per picture
    client.put("/api/settings", json={"need_helmet": False})
    assert send_video(client, main.system, path)["result"]["alerts"]["no helmet"] == 0


def test_the_limits_come_from_the_settings(path):
    client.put("/api/settings", json={"zone_seconds": 8, "machine_metres": 0.5})
    result = send_video(client, main.system, path)["result"]
    assert result["alerts"]["danger zone"] == 0


def test_without_a_ground_rectangle_nothing_is_measured_in_metres(path):
    client.put("/api/cameras/Test", json={"zone": SETUP["zone"]})
    result = send_video(client, main.system, path)["result"]
    assert result["alerts"]["close to a machine"] == 0 and result["metres_on"] is False and result["alerts"]["danger zone"] == 1


def test_the_report_uses_the_answers_of_a_person(path):
    for time in ("2026-12-01T10:00", "2026-12-01T10:20", "2026-12-02T14:00"):
        send_video(client, main.system, path, recorded_at=time)
    zone = client.get("/api/events?kind=danger zone").json()["events"]
    client.patch(f"/api/events/{zone[0]['id']}", json={"state": "confirmed"})
    client.patch(f"/api/events/{zone[1]['id']}", json={"state": "false alarm"})
    reply = client.get("/api/history").json()
    assert (reply["total"], reply["open"], reply["worst_hour"]) == (6, 4, "10:00")
    assert reply["rules"][0] == {"rule": "danger zone", "alerts": 3, "checked": 2, "right": 0.5} and reply["rules"][1]["right"] is None
    assert [row["alerts"] for row in client.get("/api/history?group=day").json()["rows"]] == [4, 2]
    assert reply["cameras"] == [{"camera": "Test", "alerts": 6}]


def test_machine_words():
    assert pipeline.machine_words(" Forklift , crane,, ") == ["forklift", "crane"] and pipeline.machine_words(" , ") == ["forklift"]


def test_page():
    assert "Worksite safety monitor" in client.get("/").text
