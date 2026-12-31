"""Turn saved passages into numbers per hour or per day."""
import statistics
from collections import Counter

TABLES = """
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY,
    video INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    camera TEXT NOT NULL, at TEXT NOT NULL, seconds REAL NOT NULL,
    type TEXT NOT NULL, direction TEXT NOT NULL,
    kmh REAL,                                -- empty when it could not be measured
    plate TEXT NOT NULL DEFAULT '', plate_agree REAL NOT NULL DEFAULT 0,
    picture TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS vehicles_by_time ON vehicles(at);
"""
COLUMNS = ["id", "at", "camera", "type", "direction", "kmh", "plate", "plate_agree"]


def speed_of_85(speeds: list[float]) -> float | None:
    """85 of 100 vehicles drive this speed or slower. Traffic planners use this number (v85) to judge a road."""
    if not speeds:
        return None
    ordered = sorted(speeds)
    return ordered[max(0, -(-85 * len(ordered) // 100) - 1)]        # rounded up, so it is a speed that was really measured


def numbers(vehicles: list[dict], limit: float) -> dict:
    """The main numbers of a group of vehicles."""
    speeds = [vehicle["kmh"] for vehicle in vehicles if vehicle["kmh"] is not None]
    directions = Counter(vehicle["direction"] for vehicle in vehicles)
    return {
        "vehicles": len(vehicles), "a_to_b": directions["A to B"], "b_to_a": directions["B to A"], "measured": len(speeds),
        "typical_kmh": round(statistics.median(speeds), 1) if speeds else None, "v85": speed_of_85(speeds),
        "too_fast": round(sum(speed > limit for speed in speeds) / len(speeds), 3) if speeds else None,
    }


def report(vehicles: list[dict], group: str, limit: float) -> dict:
    """Totals, numbers per hour or day, and vehicles per type. Times look like 2026-12-01 10:15:00."""
    length = 10 if group == "day" else 13
    slots: dict[str, list] = {}
    for vehicle in vehicles:
        slots.setdefault(vehicle["at"][:length], []).append(vehicle)
    rows = [{"label": start if group == "day" else f"{start}:00", **numbers(found, limit)} for start, found in sorted(slots.items())]
    types = Counter(vehicle["type"] for vehicle in vehicles)
    return {"total": numbers(vehicles, limit), "rows": rows, "types": [{"label": name, "vehicles": count} for name, count in types.most_common()]}


def forget(db, video: int):
    """The recordings of this video are deleted because they are old. Plates go too; the count stays."""
    db.run("UPDATE vehicles SET plate = '', picture = '' WHERE video = ?", (video,))
