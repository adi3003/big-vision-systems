"""The rules of the road: camera set-up, speed in km/h and what counts as a traffic jam. No model is needed here."""
import math
import statistics

from shared.geometry import GroundMap, read_ground, read_points
from shared.problem import Problem

DIRECTIONS = ("both", "A to B", "B to A")
DEFAULT_LINE = [[0, 60], [100, 60]]
WINDOW = 1.0                         # seconds. Boxes shake, so the speed is measured over a whole second
SHORTEST = 0.6                       # with less time than this the speed is only a guess
MAX_METRES_PER_PIXEL = 0.25          # further away a shaking box alone would look like speed


def read_setup(setup: dict) -> dict:
    """Check what was drawn for a camera. The road rectangle is optional: without it vehicles are only counted."""
    unknown = set(setup) - {"line", "road", "width", "length", "metres", "allowed"}
    if unknown:
        raise Problem(f"Unknown part of the camera set-up: {', '.join(sorted(unknown))}.")
    line = read_points(setup.get("line") or DEFAULT_LINE, 2, "counting line")
    if math.dist(*line) < 5:
        raise Problem("The counting line is too short. Move its two ends apart.")
    allowed = setup.get("allowed", "both")
    if allowed not in DIRECTIONS:
        raise Problem(f"The allowed direction must be one of: {', '.join(DIRECTIONS)}.")
    return {"line": line, "allowed": allowed, **read_ground(setup, "road", "road rectangle")}


def slope(times: list[float], values: list[float]) -> float:
    """How fast the values grow per second: the straight line that fits all points best (least squares)."""
    middle_time, middle_value = statistics.fmean(times), statistics.fmean(values)
    spread = sum((time - middle_time) ** 2 for time in times)
    return sum((time - middle_time) * (value - middle_value) for time, value in zip(times, values)) / spread


class SpeedMeter:
    """Measures the speed of one vehicle from its places on the ground."""

    def __init__(self):
        self.places = []             # (seconds, x, y) of the last second
        self.speeds = []             # km/h, one per look

    def update(self, seconds: float, place: tuple[float, float]) -> float | None:
        """Add a place in metres. Returns the speed over the last second, or nothing while that is too short."""
        self.places = [old for old in self.places if seconds - old[0] <= WINDOW] + [(seconds, *place)]
        times, xs, ys = zip(*self.places)
        if times[-1] - times[0] < SHORTEST or len(times) < 4:
            return None
        speed = 3.6 * math.hypot(slope(times, xs), slope(times, ys))
        self.speeds.append(speed)
        return speed

    def typical(self) -> float | None:
        """The middle one of all measured speeds, so a few bad moments change nothing."""
        return round(statistics.median(self.speeds), 1) if self.speeds else None


def place_on_road(ground: GroundMap, box, width: int, height: int) -> tuple[float, float] | None:
    """Where the vehicle stands, in metres. Nothing if its lower edge is cut off or if it is too far away to measure."""
    left, _, right, bottom = box
    if bottom >= height - 3 or left <= 2 or right >= width - 3:
        return None
    x = (left + right) / 2
    place, above = ground.metres((x, bottom)), ground.metres((x, bottom - 1))
    if not place or not above or math.dist(place, above) > MAX_METRES_PER_PIXEL:
        return None
    return place


def is_jam(speeds: list[float], vehicles: int, kmh: float) -> bool:
    """Many vehicles at once, and most of them hardly move."""
    return len(speeds) >= vehicles and statistics.median(speeds) <= kmh
