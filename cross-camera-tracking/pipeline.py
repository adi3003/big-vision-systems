"""Follow the people in one video, describe how they look, and join them with the walks from all other videos of that day."""
import json
import threading
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

import linking
import model
from crops import BestPictures
from floor import read_setup
from shared.geometry import feet, make_ground
from shared.jobs import Run
from shared.models import PEOPLE, Tracker
from shared.settings import CONFIDENCE, MODEL, Setting
from shared.video import draw_box, draw_title, read_frames, save_picture, video_info

EPOCH = datetime(1970, 1, 1)
CHOSEN = Path(__file__).parent / "limit.json"        # the limit that was best on a public test scene, see the README
LIMIT = json.loads(CHOSEN.read_text(encoding="utf-8"))["limit"] if CHOSEN.exists() else 0.6
SETTINGS = [
    Setting("limit", "How similar two walks must look (0 to 1)", LIMIT, 0.1, 1.0, help="Higher: fewer strangers are joined, but one person gets more numbers."),
    Setting("shortest", "Ignore people who were seen for less than seconds", 1.0, 0.2, 60),
    Setting("stay_minutes", "Alert: a person stays longer than minutes", 0, 0, 1440, help="0 switches this alert off."),
    Setting("closed", "Alert: people while the building is closed", "", help="For example 21:00-06:00. Empty switches this alert off."),
    Setting("keep_days", "Delete recordings, pictures and descriptions after days", 7, 0, 365, help="Pictures of people are personal data, so they are kept for a short time. 0 keeps everything."),
    Setting("looks", "Pictures per second", 6, 2, 30),
    Setting("size", "Picture size for the model", 960, 320, 1920),
    MODEL, CONFIDENCE,
]
COLOURS = [(79, 158, 34), (200, 120, 20), (60, 60, 220), (180, 60, 160), (30, 140, 230), (150, 130, 0), (110, 80, 220), (90, 90, 90)]      # blue, green, red
linking_now = threading.Lock()


def seconds_of(time: datetime) -> float:
    """One clock for all cameras: the seconds since 1970."""
    return (time - EPOCH).total_seconds()


def is_closed(time: datetime, text: str) -> bool:
    """"21:00-06:00" also works over midnight. A text that cannot be read switches the alert off."""
    try:
        start, end = (datetime.strptime(part.strip(), "%H:%M").time() for part in text.split("-"))
    except ValueError:
        return False
    return start <= time.time() < end if start <= end else time.time() >= start or time.time() < end


def follow(run: Run, info: dict, tracker, ground) -> tuple[dict, list, BestPictures]:
    """The first pass: where is who, and which pictures of them are good."""
    clock, walks, looks, pictures = seconds_of(run.start), {}, [], BestPictures()
    for seconds, frame in read_frames(run.path, info):
        people = tracker.next(frame)
        pictures.add(seconds, frame, people)
        for person in people:
            walk = walks.setdefault(person["id"], {"start": clock + seconds, "path": {}})
            walk["end"] = clock + seconds
            place = ground.metres(feet(person["box"])) if ground else None
            if place:
                walk["path"][int(clock + seconds)] = [round(value, 2) for value in place]
        looks.append(people)
        run.progress(0.7 * len(looks) / max(1, info["looks"]))
    return walks, looks, pictures


def save_walks(run: Run, walks: dict, pictures: BestPictures) -> dict:
    """Describe every person and save the walk. Returns the number of the walk for every person of the tracker."""
    saved = {}
    for person, walk in walks.items():
        best = pictures.best(person)
        if not best or walk["end"] - walk["start"] < run.settings["shortest"]:
            continue
        path = run.new_file(".jpg")
        save_picture(path, best[0])
        saved[person] = run.db.insert(
            "walks", video=run.video, camera=run.camera, at=run.time_at(walk["start"] - seconds_of(run.start)), start=walk["start"], end=walk["end"],
            picture=path.name, vector=model.describe(best).tobytes(), path=json.dumps(walk["path"]),
        )
        run.progress(0.75)
    return saved


def load_walks(db, day: str) -> list[dict]:
    """The walks of one day that can still be compared. People change their clothes, so days are never mixed."""
    end = (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    rows = db.rows("SELECT * FROM walks WHERE vector IS NOT NULL AND at >= ? AND at < ? ORDER BY start, id", (day, end))
    return [{**row, "vector": np.frombuffer(row["vector"], np.float32), "path": {int(second): place for second, place in json.loads(row["path"]).items()}} for row in rows]


def link_day(db, day: str, limit: float):
    """Decide again who is who on this day. The answer does not depend on the order in which the videos came in."""
    with linking_now:
        walks = load_walks(db, day)
        decisions = {(row["a"], row["b"]): bool(row["same"]) for row in db.rows("SELECT * FROM decisions")}
        groups = linking.group(walks, limit, decisions)
        next_number = (db.row("SELECT MAX(person) AS last FROM walks")["last"] or 0) + 1
        numbers = linking.keep_numbers(groups, [walk["person"] for walk in walks], next_number)
        with db.together():
            for number, members in zip(numbers, groups):
                for member in members:
                    if walks[member]["person"] != number:
                        db.run("UPDATE walks SET person = ? WHERE id = ?", (number, walks[member]["id"]))


def raise_alerts(run: Run):
    """Alerts about the people in this video. Each person is reported once per day."""
    day, settings = run.start.strftime("%Y-%m-%d"), run.settings
    rows = run.db.rows("SELECT person, MIN(start) AS first, MAX(end) AS last FROM walks WHERE person IN (SELECT person FROM walks WHERE video = ?) GROUP BY person", (run.video,))
    for row in rows:
        mine = run.db.row("SELECT start, end, picture FROM walks WHERE video = ? AND person = ? ORDER BY start DESC", (run.video, row["person"]))
        cases = []
        if settings["stay_minutes"] and row["last"] - row["first"] > 60 * settings["stay_minutes"]:
            cases.append(("long stay", mine["end"], f"Person {row['person']} has been here for {(row['last'] - row['first']) / 60:.0f} minutes"))
        if is_closed(EPOCH + timedelta(seconds=mine["start"]), settings["closed"]):
            cases.append(("building is closed", mine["start"], f"Person {row['person']} is here while the building is closed"))
        for kind, second, text in cases:
            known = run.db.row("SELECT id FROM events WHERE kind = ? AND at >= ? AND json_extract(details, '$.person') = ?", (kind, day, row["person"]))
            if not known:
                number = run.event(kind, second - seconds_of(run.start), text, person=row["person"])
                run.db.run("UPDATE events SET picture = ? WHERE id = ?", (mine["picture"], number))


def draw_video(run: Run, info: dict, looks: list, saved: dict) -> str:
    """The second pass: now we know who is who, so the same person has the same number and colour in every video."""
    people = {row["id"]: row["person"] for row in run.db.rows("SELECT id, person FROM walks WHERE video = ?", (run.video,))}
    with run.marked_video(info["looks_per_second"]) as video:
        if not video.path:
            return ""
        for place, ((_, frame), found) in enumerate(zip(read_frames(run.path, info), looks)):
            for person in found:
                number = people.get(saved.get(person["id"]))
                draw_box(frame, person["box"], f"Person {number}" if number else "", COLOURS[number % len(COLOURS)] if number else (160, 160, 160))
            draw_title(frame, run.camera if run.camera.isascii() else "Camera")
            video.write(frame)
            run.progress(0.8 + 0.2 * place / len(looks))
    return video.name


def process(run: Run) -> dict:
    """The work for one video. The queue calls this."""
    settings, setup = run.settings, read_setup(run.setup)
    info = video_info(run.path, settings["looks"])
    tracker = Tracker(settings["model"], PEOPLE, confidence=settings["confidence"], size=settings["size"])
    walks, looks, pictures = follow(run, info, tracker, make_ground(setup, "floor", info["width"], info["height"]))
    saved = save_walks(run, walks, pictures)
    for day in sorted({row["at"][:10] for row in run.db.rows("SELECT at FROM walks WHERE video = ?", (run.video,))}):      # a video can go past midnight
        link_day(run.db, day, settings["limit"])
    raise_alerts(run)
    cameras = Counter(row["person"] for row in run.db.rows("SELECT DISTINCT person, camera FROM walks WHERE person IN (SELECT person FROM walks WHERE video = ?)", (run.video,)))
    return {
        "people": len(cameras), "seen_elsewhere": sum(count > 1 for count in cameras.values()), "walks": len(saved), "not_used": len(walks) - len(saved),
        "plan_on": bool(setup["floor"]), "video": draw_video(run, info, looks, saved),
    }
