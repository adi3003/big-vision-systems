"""One floor plan for all cameras. It is optional: without it, people are compared by their looks only."""
import math

from shared.geometry import read_ground
from shared.problem import Problem


def read_setup(setup: dict) -> dict:
    """Check what was drawn for a camera: a rectangle on the floor, and where it is on the plan.

    `x` and `y` are the place of its near left corner on the plan in metres. `turn` is its direction in degrees:
    0 means that "far" in the picture is up on the plan, 90 means that it is to the right.
    """
    unknown = set(setup) - {"floor", "width", "length", "metres", "x", "y", "turn"}
    if unknown:
        raise Problem(f"Unknown part of the camera set-up: {', '.join(sorted(unknown))}.")
    place = {name: setup.get(name) or 0 for name in ("x", "y", "turn")}
    if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and -10_000 <= value <= 10_000 for value in place.values()):
        raise Problem("Enter the place on the floor plan in metres and the direction in degrees.")
    ground = read_ground({name: value for name, value in setup.items() if name not in place}, "floor", "floor rectangle")
    if ground["width"]:
        ground["metres"] = [on_plan(point, **place) for point in ground["metres"]]
    return {**ground, **place}


def on_plan(point, x: float, y: float, turn: float) -> list[float]:
    """Turn a place inside the rectangle of one camera into a place on the common plan."""
    right, far, angle = point[0], point[1], math.radians(turn)
    return [round(x + right * math.cos(angle) + far * math.sin(angle), 3), round(y - right * math.sin(angle) + far * math.cos(angle), 3)]
