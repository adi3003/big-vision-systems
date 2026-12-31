"""Traffic analytics: count vehicles, measure their speed, read number plates, and keep the history of every camera."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))           # finds the folder "shared"

import pipeline
from history import COLUMNS, TABLES, forget, report
from model import plates_ready
from plates import clean
from road import read_setup
from shared.database import where
from shared.problem import Problem
from shared.reports import csv_reply, read_time
from shared.web import VideoSystem

system = VideoSystem("Traffic analytics", HERE, lambda run: pipeline.process(run), read_setup, pipeline.SETTINGS, TABLES, ("vehicles",), forget)
app = system.app


def find(camera: str, start: str, end: str, limit: int = 100_000, **more) -> list[dict]:
    text, values = where(camera=camera, at_from=read_time(start), at_to=read_time(end), **more)
    return system.db.rows(f"SELECT * FROM vehicles {text} ORDER BY at DESC, id DESC LIMIT ?", [*values, limit])


@app.get("/api/history")
def history(camera: str = "", start: str = "", end: str = "", group: str = "hour"):
    if group not in ("hour", "day"):
        raise Problem("Group by hour or by day.")
    return {**report(find(camera, start, end), group, system.settings.values()["limit_kmh"]), "plates_ready": plates_ready()}


@app.get("/api/vehicles")
def vehicles(camera: str = "", start: str = "", end: str = "", type: str = "", video: int | None = None, plate: str = ""):
    """The last 200 passages that fit. A part of the plate is enough to find a vehicle."""
    rows = find(camera, start, end, type=type, video=video)
    return [row for row in rows if clean(plate) in row["plate"]][:200]


@app.get("/api/vehicles.csv")
def download(camera: str = "", start: str = "", end: str = ""):
    return csv_reply("vehicles.csv", find(camera, start, end), COLUMNS)


if __name__ == "__main__":
    system.run(9101, __doc__)
