"""The safety rules: who wears what, who is in the danger zone, and who is too close to a moving machine. No model is needed here."""
import math

import cv2

from shared.geometry import GroundMap, feet, inside, read_ground, read_points
from shared.problem import Problem

GEAR = ("helmet", "vest")
# Where each item should be on the body, as a share of the person's box: top and bottom.
BODY_PART = {"helmet": (-0.05, 0.30), "vest": (0.10, 0.80)}
MOVED = 0.5                          # metres. A machine that moved less than this in MOVE_TIME is standing still
MOVE_TIME = 2.0                      # seconds
SAME_PLACE = 0.6                     # a "machine" that covers this much of a person's box is the person


def read_setup(setup: dict) -> dict:
    """Check what was drawn for a camera: the danger zone and the ground rectangle. Both are optional."""
    unknown = set(setup) - {"zone", "ground", "width", "length", "metres"}
    if unknown:
        raise Problem(f"Unknown part of the camera set-up: {', '.join(sorted(unknown))}.")
    zone = read_points(setup["zone"], name="danger zone") if setup.get("zone") else []
    return {"zone": zone, **read_ground(setup, "ground", "ground rectangle")}


def owner(people: list[dict], box, gear: str) -> int | None:
    """The person this item belongs to: its middle is in the right part of their box. The closest person wins."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    top, bottom = BODY_PART[gear]
    choices = []
    for person in people:
        x1, y1, x2, y2 = person["box"]
        high, low = y1 + top * (y2 - y1), y1 + bottom * (y2 - y1)
        if x1 <= x <= x2 and high <= y <= low:
            choices.append((math.dist((x, y), ((x1 + x2) / 2, (high + low) / 2)), person["id"]))
    return min(choices)[1] if choices else None


def missing_gear(people: list[dict], items: list[dict]) -> dict[str, list[int]]:
    """Who clearly wears no helmet or no vest. If the model sees neither "helmet" nor "no helmet", nobody is blamed."""
    best = {}                        # (person, gear) -> (score, missing)
    for item in items:
        gear = item["label"].removeprefix("no ")
        if gear not in GEAR:
            continue
        person = owner(people, item["box"], gear)
        if person is not None and item["score"] > best.get((person, gear), (0, False))[0]:
            best[person, gear] = item["score"], item["label"].startswith("no ")
    return {gear: sorted(person for (person, kind), (_, missing) in best.items() if kind == gear and missing) for gear in GEAR}


def in_zone(people: list[dict], zone) -> list[int]:
    """Whose feet are in the danger zone."""
    return [person["id"] for person in people if zone and inside(feet(person["box"]), zone)]


def area(box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def is_same(machine: dict, person: dict) -> bool:
    """A driver or a walking person is sometimes also found as a machine. Then both boxes are nearly the same."""
    a, b = machine["box"], person["box"]
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return wide > 0 and high > 0 and wide * high / (area(a) + area(b) - wide * high) > SAME_PLACE


class Distances:
    """Measures the distance in metres between people and machines on the ground."""

    def __init__(self, ground: GroundMap):
        self.ground = ground
        self.paths = {}              # machine -> its places in the last seconds

    def update(self, seconds: float, people: list[dict], machines: list[dict]) -> list[dict]:
        """Every pair of person and machine: distance, and whether the machine moves."""
        pairs = []
        spots = {person["id"]: self.ground.metres(feet(person["box"])) for person in people}
        for machine in machines:
            place = self.ground.metres(feet(machine["box"]))
            if not place or any(is_same(machine, person) for person in people):
                continue
            path = self.paths.setdefault(machine["id"], [])
            path.append((seconds, place))
            path[:] = [step for step in path if seconds - step[0] <= MOVE_TIME]
            moves = max(math.dist(place, old) for _, old in path) >= MOVED
            pairs += [{"person": person, "machine": machine["id"], "metres": math.dist(spot, place), "moves": moves} for person, spot in spots.items() if spot]
        return pairs


def too_close(pairs: list[dict], metres: float, only_moving: bool) -> list[int]:
    return sorted({pair["person"] for pair in pairs if pair["metres"] < metres and (pair["moves"] or not only_moving)})


def hide_heads(frame, people: list[dict]):
    """Turn the head of every person into large squares, so nobody can be recognised. The colour of a helmet stays visible."""
    height, width = frame.shape[:2]
    for person in people:
        x1, y1, x2, y2 = person["box"]
        left, right = max(0, round(x1)), min(width, round(x2))
        top, bottom = max(0, round(y1 - 0.02 * (y2 - y1))), min(height, round(y1 + 0.20 * (y2 - y1)))
        if right - left < 4 or bottom - top < 4:
            continue
        head = frame[top:bottom, left:right]
        small = cv2.resize(head, (6, 4), interpolation=cv2.INTER_AREA)
        frame[top:bottom, left:right] = cv2.resize(small, (right - left, bottom - top), interpolation=cv2.INTER_NEAREST)
    return frame
