"""The whole system, with a stand-in for the model: people walk through a short video."""
import pytest
from fastapi.testclient import TestClient

import main
import pipeline
from shared.testing import FakeTracker, empty, make_video, send_video, thing

client = TestClient(main.app)
SETUP = {"door": [[0, 50], [100, 50]], "queue": [[60, 0], [100, 0], [100, 40], [60, 40]]}      # 320 x 240 pixels: the door is at 120


def person(number: int, x: float, y: float):
    """A person whose feet are at x, y."""
    return thing(number, [x - 10, y - 40, x + 10, y])


class Shop(FakeTracker):
    @staticmethod
    def script(look):
        """10 looks per second, for 8 seconds. Below the door line is inside."""
        people = [person(1, 60, 60 + 3 * look)] if look < 50 else []                       # walks in
        people += [person(2, 100, 215 - 3 * look)] if look < 45 else []                    # walks out, last
        people += [person(3, 140, 50 + 4 * (look - 10))] if 10 <= look < 50 else []        # walks in
        return people + [person(4, 260, 60)] + ([person(5, 230, 70)] if look >= 20 else [])      # two people wait


@pytest.fixture
def path(tmp_path, monkeypatch):
    empty(main.system)
    monkeypatch.setattr(pipeline, "Tracker", Shop)
    main.system.save_camera("Test", SETUP)
    return make_video(tmp_path / "shop.avi", 80)


def test_door_and_queue(path):
    video = send_video(client, main.system, path)
    assert video["status"] == "done", video["message"]
    result = video["result"]
    assert (result["in"], result["out"], result["waits"], result["longest_queue"]) == (2, 1, 2, 2)
    assert result["average_wait"] == pytest.approx((7.9 + 5.9) / 2, abs=0.11)


def test_the_other_side_of_the_door(path):
    client.put("/api/cameras/Test", json={**SETUP, "inside": "A"})
    result = send_video(client, main.system, path)["result"]
    assert (result["in"], result["out"]) == (1, 2)


def test_alerts(path):
    client.put("/api/settings", json={"queue_people": 2, "queue_seconds": 1, "wait_seconds": 6, "most_inside": 1})
    send_video(client, main.system, path)
    events = {event["kind"]: event["text"] for event in client.get("/api/events").json()["events"]}
    assert events == {"long queue": "2 people are waiting", "long wait": "A person has waited for 6 seconds", "shop is full": "2 people are inside, the limit is 1"}
    assert len(client.get("/api/events").json()["events"]) == 3


def test_people_who_came_in_earlier_on_the_day_are_still_inside(path):
    client.put("/api/settings", json={"most_inside": 2})
    send_video(client, main.system, path, recorded_at="2026-12-01T09:00")
    assert client.get("/api/events").json()["events"] == []                    # one stays inside
    send_video(client, main.system, path, recorded_at="2026-12-02T09:00")
    assert client.get("/api/events").json()["events"] == []                    # a new day starts with an empty shop
    send_video(client, main.system, path, recorded_at="2026-12-01T10:00")
    assert [event["kind"] for event in client.get("/api/events").json()["events"]] == ["shop is full"]


def test_history(path):
    for time in ("2026-12-01T09:00", "2026-12-01T09:30", "2026-12-01T11:00"):
        send_video(client, main.system, path, recorded_at=time)
    reply = client.get("/api/history").json()
    assert [(row["label"], row["in"], row["out"], row["waits"]) for row in reply["rows"]] == [("2026-12-01 09:00", 4, 2, 4), ("2026-12-01 11:00", 2, 1, 2)]
    assert reply["busiest"] == "2026-12-01 09:00" and reply["total"]["in"] == 6
    assert client.get("/api/history?group=day").json()["rows"][0]["in"] == 6
    assert client.get("/api/history.csv").text.count("\n") == 3
    assert client.get("/api/history?camera=Other").json()["busiest"] is None


def test_heat_map_of_a_video_and_of_a_day(path):
    number = send_video(client, main.system, path)["id"]
    send_video(client, main.system, path)

    def seconds(query):
        return sum(map(sum, client.get(f"/api/heat?camera=Test{query}").json()["cells"]["all"]))

    one = seconds(f"&video={number}")
    assert one == pytest.approx(4.9 + 4.4 + 3.9 + 7.9 + 5.9, abs=0.3)
    assert seconds("") == pytest.approx(2 * one)
    assert client.get("/api/heat?camera=Test&start=2027-01-01T00:00").json()["cells"] is None
    assert client.get("/api/heat?camera=Other").status_code == 404


def test_page():
    assert "Shop analytics" in client.get("/").text
