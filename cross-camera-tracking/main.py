"""Cross-camera tracking: finds the same person again in the videos of several cameras and shows the way they took."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))           # finds the folder "shared"

import cv2
import numpy as np
from fastapi import Body, File, UploadFile
from fastapi.concurrency import run_in_threadpool

import linking
import model
import pipeline
from floor import read_setup
from history import TABLES, forget, report, ways
from shared.database import where
from shared.jobs import remove
from shared.problem import Problem
from shared.reports import csv_reply, read_time
from shared.uploads import read_photo
from shared.web import VideoSystem

system = VideoSystem("Cross-camera tracking", HERE, lambda run: pipeline.process(run), read_setup, pipeline.SETTINGS, TABLES, ("walks",), forget)
app = system.app
COLUMNS = "id, video, camera, at, start, end, person, picture"


def find(camera: str = "", start: str = "", end: str = "", person: int | None = None) -> list[dict]:
    text, values = where(camera=camera, at_from=read_time(start), at_to=read_time(end), person=person)
    return system.db.rows(f"SELECT {COLUMNS} FROM walks {text} ORDER BY start, id", values)


def link_again(day: str):
    pipeline.link_day(system.db, day, system.settings.values()["limit"])


def get_person(number: int) -> list[dict]:
    walks = find(person=number)
    if not walks:
        raise Problem("There is no such person.", 404)
    return walks


def decide(pairs: list[tuple[int, int]], same: bool):
    """Remember what a person decided. The computer never changes it."""
    with system.db.together():
        for a, b in pairs:
            system.db.run("INSERT OR REPLACE INTO decisions VALUES (?, ?, ?)", (min(a, b), max(a, b), same))


# ---------- People ----------

@app.get("/api/people")
def list_people(camera: str = "", start: str = "", end: str = "", only_moved: bool = False):
    """Everybody with their way through the cameras. `only_moved` leaves out people who were seen by one camera only."""
    entries = ways(find(start=start, end=end))
    if camera:
        entries = [entry for entry in entries if any(walk["camera"] == camera for walk in entry["walks"])]
    return [entry for entry in entries if entry["cameras"] > 1 or not only_moved][:200]


@app.get("/api/people/{number}")
def show_person(number: int):
    return ways(get_person(number))[0]


@app.get("/api/people/{number}/path")
def show_path(number: int):
    """The places on the floor plan in metres, one list per walk. Empty when the cameras are not on a plan."""
    get_person(number)
    rows = system.db.rows("SELECT camera, path FROM walks WHERE person = ? ORDER BY start, id", (number,))
    return [{"camera": row["camera"], "points": list(json.loads(row["path"]).values())} for row in rows if row["path"] != "{}"]


@app.post("/api/people/{number}/join")
def join(number: int, body: dict = Body()):
    """A person says: these two numbers are the same person."""
    other = body.get("with")
    if not isinstance(other, int) or other == number:
        raise Problem("Enter the number of the other person.")
    mine, theirs = get_person(number), get_person(other)
    if mine[0]["at"][:10] != theirs[0]["at"][:10]:
        raise Problem("People can only be joined within one day.", 409)
    decide([(a["id"], b["id"]) for a in mine for b in theirs], True)
    link_again(mine[0]["at"][:10])
    return ways(find(person=find_walk(mine[0]["id"])["person"]))[0]


@app.delete("/api/people/{number}")
def delete_person(number: int):
    """Delete everything that was saved about a person: walks, pictures and descriptions. The recordings are not changed."""
    for walk in get_person(number):
        if walk["picture"]:
            remove(system.data / "files" / walk["picture"])
        system.db.run("DELETE FROM walks WHERE id = ?", (walk["id"],))
    return {"deleted": number}


def find_walk(number: int) -> dict:
    walk = system.db.row("SELECT * FROM walks WHERE id = ?", (number,))
    if not walk:
        raise Problem("There is no such walk.", 404)
    return walk


@app.post("/api/walks/{number}/split")
def split(number: int):
    """A person says: this walk was somebody else."""
    walk = find_walk(number)
    others = [other["id"] for other in find(person=walk["person"]) if other["id"] != number]
    if not others:
        raise Problem("This person has only one walk.", 409)
    decide([(number, other) for other in others], False)
    link_again(walk["at"][:10])
    return ways(find(person=find_walk(number)["person"]))[0]


# ---------- Search ----------

def look_for(vector: np.ndarray, day: str = "", without: int | None = None) -> list[dict]:
    """The walks that look most like this one. Numbers near 1 mean very similar."""
    text, values = where(at_from=day, at_to=day and f"{day} 24")
    rows = system.db.rows(f"SELECT {COLUMNS}, vector FROM walks {text}", values)
    walks = [{**row, "vector": np.frombuffer(row["vector"], np.float32)} for row in rows if row["vector"] and row["id"] != without]
    return [{key: value for key, value in walk.items() if key != "vector"} | {"similar": round(score, 3)} for score, walk in linking.nearest(vector, walks)]


@app.post("/api/search")
async def search(file: UploadFile = File(...)):
    """Upload a photo and get the walks that look most like it, for example to find a lost child in a shopping centre."""
    photo = cv2.cvtColor(np.asarray(await read_photo(file)), cv2.COLOR_RGB2BGR)
    return look_for(await run_in_threadpool(lambda: model.describe([model.cut_person(photo)])))


@app.get("/api/walks/{number}/similar")
def similar(number: int):
    """Other walks of the same day that look like this one. Useful to find a person who got two numbers."""
    walk = find_walk(number)
    if not walk["vector"]:
        raise Problem("The description of this walk was deleted because it was old.", 410)
    return look_for(np.frombuffer(walk["vector"], np.float32), walk["at"][:10], number)


# ---------- Report ----------

def make_report(camera: str, start: str, end: str, group: str) -> dict:
    if group not in ("hour", "day"):
        raise Problem("Group by hour or by day.")
    return report(find(camera, start, end), group)


@app.get("/api/history")
def history(camera: str = "", start: str = "", end: str = "", group: str = "hour"):
    return make_report(camera, start, end, group)


@app.get("/api/history.csv")
def download(camera: str = "", start: str = "", end: str = ""):
    """Every walk with the number of the person."""
    return csv_reply("walks.csv", find(camera, start, end), ["person", "camera", "at", "start", "end", "video"])


if __name__ == "__main__":
    system.run(9105, __doc__)
