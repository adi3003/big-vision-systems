"""The common web routes and the video queue, tried with a very small system that only counts pictures."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from shared.jobs import TIME
from shared.problem import Problem
from shared.settings import Setting
from shared.testing import empty, make_video, send_video
from shared.video import read_frames, video_info
from shared.web import VideoSystem

TABLES = "CREATE TABLE IF NOT EXISTS counts (video INTEGER REFERENCES videos(id) ON DELETE CASCADE, pictures INTEGER);"


def read_setup(setup: dict) -> dict:
    if set(setup) - {"level"}:
        raise Problem("This camera only knows a level.")
    return {"level": setup.get("level", 1)}


def process(run) -> dict:
    if run.settings["break"]:
        raise ZeroDivisionError
    info, pictures = video_info(run.path, 10), 0
    with run.marked_video(info["looks_per_second"]) as video:
        for seconds, frame in read_frames(run.path, info):
            pictures += 1
            video.write(frame)
            run.progress(pictures / info["looks"])
    run.event("end", seconds, "The video is over", picture=frame, pictures=pictures)
    run.db.insert("counts", video=run.video, pictures=pictures)
    return {"pictures": pictures, "level": read_setup(run.setup)["level"], "video": video.name}


@pytest.fixture(scope="module")
def system(tmp_path_factory):
    folder = tmp_path_factory.mktemp("system")
    (folder / "static").mkdir()
    (folder / "static/index.html").write_text("<h1>Tiny system</h1>", encoding="utf-8")
    (folder / "samples").mkdir()
    make_video(folder / "samples/short.avi", 20)
    sample = {"title": "Try it", "videos": [{"camera": "Sample", "video": "short.avi", "recorded_at": "2026-12-01T09:00", "setup": {"level": 7}}]}
    (folder / "samples/short.json").write_text(json.dumps(sample), encoding="utf-8")
    return VideoSystem("Tiny", folder, process, read_setup, [Setting("break", "Break", False)], TABLES, ("counts",))


@pytest.fixture
def client(system):
    empty(system)
    return TestClient(system.app)


@pytest.fixture
def path(tmp_path) -> Path:
    return make_video(tmp_path / "video.avi", 30)


def test_a_video_goes_through_the_queue(client, system, path):
    video = send_video(client, system, path)
    assert (video["status"], video["result"]["pictures"], video["result"]["level"]) == ("done", 30, 1)
    event = client.get("/api/events").json()["events"][0]
    assert (event["at"], event["text"], event["details"]) == ("2026-12-01 10:00:02", "The video is over", {"pictures": 30})
    assert client.get(f"/files/{event['picture']}").content[:2] == b"\xff\xd8"           # a JPEG
    assert client.get(f"/files/{video['result']['video']}").content[:4] == b"\x1aE\xdf\xa3"        # a WebM video


def test_processing_again_counts_nothing_twice(client, system, path):
    number = send_video(client, system, path)["id"]
    assert client.put("/api/cameras/Test", json={"level": 3}).json()["setup"] == {"level": 3}
    assert client.post(f"/api/videos/{number}/again").status_code == 200
    system.jobs.wait()
    assert client.get(f"/api/videos/{number}").json()["result"]["level"] == 3
    assert len(client.get("/api/events").json()["events"]) == 1
    assert system.db.rows("SELECT pictures FROM counts") == [{"pictures": 30}]


def test_deleting_a_video_deletes_everything_about_it(client, system, path):
    number = send_video(client, system, path)["id"]
    client.delete(f"/api/videos/{number}")
    assert client.get("/api/events").json()["events"] == [] and system.db.rows("SELECT * FROM counts") == []
    assert client.get(f"/api/videos/{number}").status_code == 404
    assert not list((system.data / "files").glob(f"{number}-*"))


def test_a_failure_is_shown_and_the_queue_goes_on(client, system, path):
    client.put("/api/settings", json={"break": True})
    video = send_video(client, system, path)
    assert video["status"] == "failed" and "went wrong" in video["message"] and "ZeroDivision" not in video["message"]
    client.put("/api/settings", json={"break": False})
    assert send_video(client, system, path)["status"] == "done"


def test_a_video_that_was_half_done_before_a_power_cut_starts_again(client, system, path):
    number = send_video(client, system, path)["id"]
    system.db.run("UPDATE videos SET status = 'running', result = '{}' WHERE id = ?", (number,))
    system.jobs.thread = None        # as after a new start of the program
    system.jobs.start()
    system.jobs.wait()
    assert client.get(f"/api/videos/{number}").json()["status"] == "done"
    assert len(client.get("/api/events").json()["events"]) == 1


def test_a_stopped_video_is_not_processed(client, system, path, monkeypatch):
    monkeypatch.setattr(system.jobs, "add", lambda number: None)
    with open(path, "rb") as file:
        number = client.post("/api/videos", files={"file": file}, data={"camera": "Test"}).json()["id"]
    assert client.post(f"/api/videos/{number}/stop").json()["status"] == "stopped"
    system.jobs.handle(number)
    assert client.get(f"/api/videos/{number}").json()["status"] == "stopped"


def test_old_recordings_are_deleted_but_numbers_stay(client, system, path):
    number = send_video(client, system, path)["id"]
    system.db.run("UPDATE videos SET added_at = ?", ((datetime.now() - timedelta(days=31)).strftime(TIME),))
    system.jobs.forget_old()
    video = client.get(f"/api/videos/{number}").json()
    assert video["result"]["pictures"] == 30 and "video" not in video["result"]
    assert client.get("/api/events").json()["events"][0]["picture"] == ""
    assert not list((system.data / "files").glob(f"{number}-*"))
    assert client.post(f"/api/videos/{number}/again").status_code == 410


def test_the_sample_brings_its_own_camera(client, system):
    assert client.get("/api/start").json()["samples"] == [{"name": "short", "title": "Try it"}]
    number = client.post("/api/samples/short").json()["videos"][0]
    system.jobs.wait()
    video = client.get(f"/api/videos/{number}").json()
    assert (video["camera"], video["recorded_at"], video["result"]["level"]) == ("Sample", "2026-12-01 09:00:00", 7)
    assert client.post("/api/samples/other").status_code == 404


def test_a_person_checks_an_alert(client, system, path):
    send_video(client, system, path)
    number = client.get("/api/events").json()["events"][0]["id"]
    assert client.patch(f"/api/events/{number}", json={"state": "false alarm", "note": "=a cat"}).json()["state"] == "false alarm"
    assert client.get("/api/events?state=new").json()["events"] == []
    assert client.get("/api/events").json()["counts"] == [{"kind": "end", "state": "false alarm", "count": 1}]
    assert "'=a cat" in client.get("/api/events.csv").text
    assert client.patch(f"/api/events/{number}", json={"state": "maybe"}).status_code == 400
    assert client.patch("/api/events/999999", json={"state": "new"}).status_code == 404


@pytest.mark.parametrize("data, camera, code", [(b"", "Test", 400), (b"this is not a video", "Test", 400), (b"\x1aE\xdf\xa3 broken", "Test", 400), (b"\x1aE\xdf\xa3", "../x", 400)],
                         ids=["empty", "no video", "broken video", "bad camera name"])
def test_bad_uploads(client, system, data, camera, code):
    reply = client.post("/api/videos", files={"file": ("a.mp4", data)}, data={"camera": camera})
    assert reply.status_code == code and isinstance(reply.json()["detail"], str)
    assert client.get("/api/videos").json() == [] and not list((system.data / "videos").glob("*.mp4"))


def test_a_too_large_video(client, system, path, monkeypatch):
    monkeypatch.setattr("shared.uploads.MAX_VIDEO_MB", 0)
    with open(path, "rb") as file:
        assert client.post("/api/videos", files={"file": file}, data={"camera": "Test"}).status_code == 413


def test_wrong_setup_and_wrong_setting(client):
    assert client.put("/api/cameras/Test", json={"shoe": 1}).status_code == 400
    assert client.put("/api/settings", json={"keep_days": -1}).status_code == 400


def test_other_websites_cannot_change_anything(client):
    assert client.put("/api/settings", json={}, headers={"Origin": "https://example.com"}).status_code == 403
    assert client.put("/api/settings", json={}, headers={"Origin": "http://testserver"}).status_code == 200
    assert client.get("/api/health", headers={"Host": "example.com"}).status_code == 400


def test_page_and_health(client):
    assert "Tiny system" in client.get("/").text
    assert client.get("/api/health").json() == {"status": "ok"}
