"""Worksite safety monitor: helmets, vests, danger zones and people near machines, with an alert list that a person checks."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))           # finds the folder "shared"

import pipeline
from history import report
from rules import read_setup
from shared.problem import Problem
from shared.reports import read_time
from shared.web import VideoSystem

system = VideoSystem("Worksite safety monitor", HERE, lambda run: pipeline.process(run), read_setup, pipeline.SETTINGS, "", ())
app = system.app


@app.get("/api/history")
def history(camera: str = "", start: str = "", end: str = "", group: str = "hour"):
    """The safety report. It is built from the alert list, so a corrected alert changes it at once."""
    if group not in ("hour", "day"):
        raise Problem("Group by hour or by day.")
    return report(system.events(limit=100_000, camera=camera, at_from=read_time(start), at_to=read_time(end)), group)


if __name__ == "__main__":
    system.run(9103, __doc__)
