"""Points, lines, areas, and the step from the picture to metres on the ground. No model is needed here."""
import math

import cv2
import numpy as np

from shared.problem import Problem


def read_points(value, count: int | None = None, name: str = "area") -> list[list[float]]:
    """Check points that were drawn on the page: [[x, y], ...] in percent of the width and height."""
    good = isinstance(value, list) and all(
        isinstance(point, list) and len(point) == 2 and all(isinstance(number, (int, float)) and 0 <= number <= 100 for number in point) for point in value
    )
    if not good:
        raise Problem(f"The {name} must be a list of points, each with x and y from 0 to 100.")
    if (count and len(value) != count) or (not count and not 3 <= len(value) <= 20):
        raise Problem(f"The {name} needs {count or '3 to 20'} points.")
    return [[float(number) for number in point] for point in value]


def to_pixels(points, width: int, height: int) -> list[tuple[float, float]]:
    return [(x * width / 100, y * height / 100) for x, y in points]


def feet(box) -> tuple[float, float]:
    """Where a person or a vehicle touches the ground: the middle of the lower edge of its box."""
    return (box[0] + box[2]) / 2, box[3]


def inside(point, area) -> bool:
    """True if the point is inside the area. A line to the right crosses the border an odd number of times."""
    x, y = point
    answer = False
    for (x1, y1), (x2, y2) in zip(area, area[1:] + area[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) / (y2 - y1) * (x2 - x1):
            answer = not answer
    return answer


def paths_cross(a, b, c, d) -> bool:
    """True if the straight path a-b crosses the straight path c-d."""
    def turn(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return turn(a, b, c) * turn(a, b, d) <= 0 and turn(c, d, a) * turn(c, d, b) <= 0


class CountingLine:
    """Counts an object when it moves from one side of a line to the other.

    Standing at the first point and looking at the second one, side A is on the left and side B is on the right.
    Close to the line the side is not sure, so a shaking box is not counted twice.
    """

    def __init__(self, start, end, margin: float):
        self.start, self.end, self.margin = start, end, margin
        self.last_clear = {}         # object -> (side, place) from the last time the side was clear

    def side(self, place) -> str:
        """"A", "B" or "" for too close to the line."""
        (x, y), (x1, y1), (x2, y2) = place, self.start, self.end
        distance = ((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) / math.dist(self.start, self.end)
        return "" if abs(distance) <= self.margin else "B" if distance > 0 else "A"

    def update(self, thing: int, place) -> str:
        """Returns "A to B" or "B to A" when the object has just crossed the line, else an empty text."""
        side = self.side(place)
        if not side:
            return ""
        before = self.last_clear.get(thing)
        self.last_clear[thing] = (side, place)
        if before and before[0] != side and paths_cross(before[1], place, self.start, self.end):
            return f"{before[0]} to {side}"
        return ""


class GroundMap:
    """Turns a place in the picture into metres on the ground.

    It needs four points whose real places are known, for example the corners of a rectangle on the road.
    The mathematics is a homography: it works for everything that touches a flat ground, not for things above it.
    """

    def __init__(self, picture_points, ground_points):
        source, target = np.array(picture_points, float), np.array(ground_points, float)
        # Three corners on one line do not describe a flat surface.
        for points in (source, target):
            for left_out in range(4):
                a, b, c = np.delete(points, left_out, axis=0)[:3]
                if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < 1e-6:
                    raise Problem("The four ground points must be the corners of an area, not on one line.")
        self.matrix = cv2.getPerspectiveTransform(source.astype(np.float32), (target - target[0]).astype(np.float32)).astype(float)
        self.origin = target[0]      # taken off before the calculation, because map numbers can be very large
        self.sign = np.sign(self.matrix[2] @ [*source.mean(axis=0), 1])

    def metres(self, place) -> tuple[float, float] | None:
        """The place on the ground, or nothing for a point above the horizon."""
        x, y, scale = self.matrix @ [place[0], place[1], 1]
        if scale * self.sign <= 1e-9:
            return None
        return float(x / scale + self.origin[0]), float(y / scale + self.origin[1])


def read_ground(setup: dict, name: str, label: str) -> dict:
    """Check a rectangle on the ground: four points in the picture and their real places.

    A person enters width and length in metres. A program can also give the four places one by one as "metres".
    The answer always has all parts. Without a rectangle they are empty and nothing is measured in metres.
    """
    if not setup.get(name):
        return {name: [], "width": 0, "length": 0, "metres": []}
    points = read_points(setup[name], 4, label)
    width, length, metres = setup.get("width") or 0, setup.get("length") or 0, setup.get("metres")
    if isinstance(width, (int, float)) and isinstance(length, (int, float)) and 1 <= width <= 200 and 1 <= length <= 1000:
        # Order on the page: near left, near right, far right, far left.
        metres = [[0, 0], [width, 0], [width, length], [0, length]]
    else:
        good = isinstance(metres, list) and len(metres) == 4 and all(
            isinstance(point, list) and len(point) == 2 and all(isinstance(value, (int, float)) for value in point) for point in metres
        )
        if not good:
            raise Problem(f"Enter the real width (1 to 200) and length (1 to 1000) of the {label} in metres.")
        width = length = 0
    GroundMap(points, metres)                                  # says now if the points cannot work
    return {name: points, "width": width, "length": length, "metres": metres}


def make_ground(setup: dict, name: str, width: int, height: int) -> GroundMap | None:
    return GroundMap(to_pixels(setup[name], width, height), setup["metres"]) if setup[name] else None
