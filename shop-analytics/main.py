"""Shop analytics: count visitors, measure waiting times, show where people walk and stop, and warn about long queues."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))           # finds the folder "shared"

import pipeline
from history import TABLES, add_floors, report
from shared.database import where
from shared.problem import Problem
from shared.reports import csv_reply, read_time
from shared.web import VideoSystem
from shop import read_setup

system = VideoSystem("Shop analytics", HERE, lambda run: pipeline.process(run), read_setup, pipeline.SETTINGS, TABLES, ("visits", "waits", "floors"))
app = system.app


def find(table: str, camera: str, start: str, end: str, video: int | None = None) -> list[dict]:
    text, values = where(camera=camera, at_from=read_time(start), at_to=read_time(end), video=video)
    return system.db.rows(f"SELECT * FROM {table} {text} ORDER BY at, id", values)


def make_report(camera: str, start: str, end: str, group: str) -> dict:
    if group not in ("hour", "day"):
        raise Problem("Group by hour or by day.")
    return report(find("visits", camera, start, end), find("waits", camera, start, end), group)


@app.get("/api/history")
def history(camera: str = "", start: str = "", end: str = "", group: str = "hour"):
    return make_report(camera, start, end, group)


@app.get("/api/history.csv")
def download(camera: str = "", start: str = "", end: str = "", group: str = "hour"):
    rows = make_report(camera, start, end, group)["rows"]
    return csv_reply("shop.csv", rows, ["label", "in", "out", "waits", "average_wait", "longest_wait"])


@app.get("/api/heat")
def heat(camera: str, start: str = "", end: str = "", video: int | None = None):
    """The heat map of one camera for a time, or of one video. It is drawn on the picture of the camera."""
    known = system.camera(camera)
    if not known:
        raise Problem("There is no such camera.", 404)
    return {"cells": add_floors(find("floors", camera, start, end, video)), "picture": known["picture"]}


if __name__ == "__main__":
    system.run(9102, __doc__)
