"""Turn saved visits, waits and heat maps into numbers per hour or per day."""
import json

import numpy as np

TABLES = """
CREATE TABLE IF NOT EXISTS visits (
    id INTEGER PRIMARY KEY, video INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    camera TEXT NOT NULL, at TEXT NOT NULL, direction TEXT NOT NULL              -- in or out
);
CREATE INDEX IF NOT EXISTS visits_by_time ON visits(at);
CREATE TABLE IF NOT EXISTS waits (
    id INTEGER PRIMARY KEY, video INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    camera TEXT NOT NULL, at TEXT NOT NULL, seconds REAL NOT NULL                -- at is the start of the wait
);
CREATE INDEX IF NOT EXISTS waits_by_time ON waits(at);
CREATE TABLE IF NOT EXISTS floors (
    id INTEGER PRIMARY KEY, video INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    camera TEXT NOT NULL, at TEXT NOT NULL, cells TEXT NOT NULL                  -- one heat map per video
);
"""


def numbers(visits: list[dict], waits: list[dict]) -> dict:
    seconds = [wait["seconds"] for wait in waits]
    came = sum(visit["direction"] == "in" for visit in visits)
    return {
        "in": came, "out": len(visits) - came, "waits": len(waits),
        "average_wait": round(sum(seconds) / len(seconds), 1) if seconds else None, "longest_wait": max(seconds, default=None),
    }


def report(visits: list[dict], waits: list[dict], group: str) -> dict:
    """Totals, numbers per hour or day, and the busiest hour. Times look like 2026-12-01 10:15:00."""
    length = 10 if group == "day" else 13
    slots: dict[str, tuple[list, list]] = {}
    for kind, rows in enumerate((visits, waits)):
        for row in rows:
            slots.setdefault(row["at"][:length], ([], []))[kind].append(row)
    rows = [{"label": start if group == "day" else f"{start}:00", **numbers(*found)} for start, found in sorted(slots.items())]
    busiest = max(rows, key=lambda row: row["in"], default=None)
    return {"total": numbers(visits, waits), "rows": rows, "busiest": busiest["label"] if busiest and busiest["in"] else None}


def add_floors(floors: list[dict]) -> dict | None:
    """One heat map from many: the seconds in every cell are added."""
    cells = [json.loads(floor["cells"]) for floor in floors]
    return {kind: np.sum([one[kind] for one in cells], axis=0).round(2).tolist() for kind in ("all", "still")} if cells else None
