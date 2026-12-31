"""The rules of the shop: who comes in, who waits how long, and where people walk and stop. No model is needed here."""
import math
from collections import deque

import numpy as np

from shared.geometry import inside, read_points
from shared.problem import Problem

COLUMNS, ROWS = 32, 18               # the heat map divides the picture into this many cells
STILL_SPEED = 0.08                   # slower than 8% of the picture height per second counts as standing still
SPEED_WINDOW = 1.0                   # seconds. Boxes shake, so speed is measured over a whole second
SHORTEST_WAIT = 3.0                  # who is in the queue area for less time only walked through it
LEFT_AFTER = 2.0                     # who was not seen in the area for this long has left the queue
DEFAULT_DOOR = [[0, 60], [100, 60]]


def read_setup(setup: dict) -> dict:
    """Check what was drawn for a camera: the door line, the side that is inside, and the queue area (optional)."""
    unknown = set(setup) - {"door", "inside", "queue"}
    if unknown:
        raise Problem(f"Unknown part of the camera set-up: {', '.join(sorted(unknown))}.")
    door = read_points(setup.get("door") or DEFAULT_DOOR, 2, "door line")
    if math.dist(*door) < 5:
        raise Problem("The door line is too short. Move its two ends apart.")
    side = setup.get("inside", "B")
    if side not in ("A", "B"):
        raise Problem("Choose A or B as the side that is inside the shop.")
    return {"door": door, "inside": side, "queue": read_points(setup["queue"], name="queue area") if setup.get("queue") else []}


class Queue:
    """Measures how long every person waits in the queue area."""

    def __init__(self, area):
        self.area = area
        self.waiting = {}            # person -> [first time, last time] in the area

    def update(self, seconds: float, places: dict) -> list[dict]:
        """`places` has the feet of every person in the picture. Returns the waits that have just ended."""
        ended = self.end(before=seconds - LEFT_AFTER)
        for person, place in places.items():
            if inside(place, self.area):
                self.waiting.setdefault(person, [seconds, seconds])[1] = seconds
        return ended

    def now(self, seconds: float) -> dict:
        """Who is waiting at this moment, and for how long. People who only walk through do not count yet."""
        return {person: last - first for person, (first, last) in self.waiting.items() if seconds - last <= LEFT_AFTER and last - first >= SHORTEST_WAIT}

    def end(self, before: float = float("inf")) -> list[dict]:
        ended = []
        for person in [person for person, (_, last) in self.waiting.items() if last < before]:
            first, last = self.waiting.pop(person)
            if last - first >= SHORTEST_WAIT:
                ended.append({"person": person, "start": first, "seconds": round(last - first, 1)})
        return ended


class FloorMap:
    """Adds up the seconds that people spend in every part of the picture: all of them, and only those standing still."""

    def __init__(self, width: int, height: int):
        self.width, self.height = width, height
        self.all, self.still = np.zeros((ROWS, COLUMNS)), np.zeros((ROWS, COLUMNS))
        self.trails = {}             # person -> places during the last second

    def update(self, seconds: float, places: dict):
        for person, place in places.items():
            trail = self.trails.setdefault(person, deque())
            passed = seconds - trail[-1][0] if trail else 0
            if passed > SPEED_WINDOW:          # the person was lost for a while: do not guess where they were
                trail.clear()
                passed = 0
            trail.append((seconds, place))
            while seconds - trail[0][0] > SPEED_WINDOW:
                trail.popleft()
            if not passed:
                continue
            cell = min(ROWS - 1, max(0, int(place[1] / self.height * ROWS))), min(COLUMNS - 1, max(0, int(place[0] / self.width * COLUMNS)))
            self.all[cell] += passed
            time_on_trail = seconds - trail[0][0]
            if time_on_trail >= SPEED_WINDOW / 2 and math.dist(trail[0][1], place) / self.height / time_on_trail < STILL_SPEED:
                self.still[cell] += passed

    def cells(self) -> dict:
        return {"all": self.all.round(2).tolist(), "still": self.still.round(2).tolist()}
