"""Who was where: the way of every person, and how people move between the cameras."""
import statistics

TABLES = """
CREATE TABLE IF NOT EXISTS walks (                  -- one person followed in one video
    id INTEGER PRIMARY KEY, video INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    camera TEXT NOT NULL, at TEXT NOT NULL,          -- the start as text, to choose days and hours
    start REAL NOT NULL, end REAL NOT NULL,          -- seconds since 1970, to calculate
    person INTEGER,                                  -- walks of the same person have the same number
    picture TEXT NOT NULL DEFAULT '', path TEXT NOT NULL DEFAULT '{}',      -- path: second -> place on the floor plan
    vector BLOB                                      -- how the person looks. Deleted together with the picture
);
CREATE INDEX IF NOT EXISTS walks_by_time ON walks(at);
CREATE INDEX IF NOT EXISTS walks_by_person ON walks(person);
CREATE TABLE IF NOT EXISTS decisions (              -- what a person has corrected
    a INTEGER NOT NULL REFERENCES walks(id) ON DELETE CASCADE, b INTEGER NOT NULL REFERENCES walks(id) ON DELETE CASCADE,
    same INTEGER NOT NULL, PRIMARY KEY (a, b)        -- a is always the smaller number
);
"""


def forget(db, video: int):
    """The recordings of this video were deleted. Delete what describes the people too, and keep only the times."""
    db.run("UPDATE walks SET vector = NULL, picture = '', path = '{}' WHERE video = ?", (video,))


def ways(walks: list[dict]) -> list[dict]:
    """One entry per person with all their walks in the right order. The latest person comes first."""
    people: dict[int, list] = {}
    for walk in sorted(walks, key=lambda walk: (walk["start"], walk["id"])):
        if walk["person"] is not None:
            people.setdefault(walk["person"], []).append(walk)
    entries = [
        {
            "person": person, "first": mine[0]["at"], "minutes": round((max(walk["end"] for walk in mine) - mine[0]["start"]) / 60, 1),
            "cameras": len({walk["camera"] for walk in mine}), "picture": next((walk["picture"] for walk in mine if walk["picture"]), ""),
            "walks": [{"id": walk["id"], "video": walk["video"], "camera": walk["camera"], "at": walk["at"], "seconds": round(walk["end"] - walk["start"], 1), "picture": walk["picture"]} for walk in mine],
        }
        for person, mine in people.items()
    ]
    return sorted(entries, key=lambda entry: entry["first"], reverse=True)


def moves(walks: list[dict]) -> list[dict]:
    """How often people went from one camera to another one, and how long that usually took."""
    people, found = {}, {}
    for walk in sorted(walks, key=lambda walk: walk["start"]):
        before = people.get(walk["person"])
        if before and before["camera"] != walk["camera"]:
            found.setdefault((before["camera"], walk["camera"]), []).append(max(0, walk["start"] - before["end"]))
        people[walk["person"]] = walk
    rows = [{"from": start, "to": end, "people": len(times), "seconds": round(statistics.median(times), 1)} for (start, end), times in found.items()]
    return sorted(rows, key=lambda row: -row["people"])


def report(walks: list[dict], group: str) -> dict:
    """New people per hour or day. Everybody counts once, at the time when they were first seen."""
    known = [walk for walk in walks if walk["person"] is not None]
    length, slots, cameras = 10 if group == "day" else 13, {}, {}
    for entry in ways(known):
        slots[entry["first"][:length]] = slots.get(entry["first"][:length], 0) + 1
    for walk in known:
        cameras.setdefault(walk["camera"], set()).add(walk["person"])
    entries = ways(known)
    return {
        "people": len(entries), "more_cameras": sum(entry["cameras"] > 1 for entry in entries),
        "minutes": round(statistics.median(entry["minutes"] for entry in entries), 1) if entries else None,
        "rows": [{"label": start if group == "day" else f"{start}:00", "people": count} for start, count in sorted(slots.items())],
        "cameras": [{"camera": name, "people": len(people)} for name, people in sorted(cameras.items())], "moves": moves(known),
    }
