"""Choose the best pictures of a person. A person who is cut off or hidden would give a wrong description."""
import cv2

BEST = 8                             # pictures per walk
SMALLEST = 60                        # pixels. A smaller person has too few details
HIDDEN = 0.25                        # skip a picture when someone in front covers more than this share
TALLEST = 320                        # pixels. The model looks at 256, so larger copies only fill the memory


def covered(box, other) -> float:
    """The share of `box` that is behind `other`."""
    wide, high = min(box[2], other[2]) - max(box[0], other[0]), min(box[3], other[3]) - max(box[1], other[1])
    return max(0, wide) * max(0, high) / ((box[2] - box[0]) * (box[3] - box[1]))


def quality(person: dict, people: list[dict], width: int, height: int) -> float:
    """0 means: do not use this picture. Larger people with a high score are better."""
    x1, y1, x2, y2 = person["box"]
    edge = 0.005 * width
    cut_off = x1 < edge or x2 > width - edge or y1 < edge or y2 > height - edge
    # Someone whose feet are lower in the picture stands closer to the camera.
    hidden = any(other is not person and other["box"][3] > y2 and covered(person["box"], other["box"]) > HIDDEN for other in people)
    wrong_shape = not 1.3 <= (y2 - y1) / max(1, x2 - x1) <= 5        # a person who stands or walks is taller than wide
    if y2 - y1 < SMALLEST or cut_off or hidden or wrong_shape:
        return 0.0
    return person["score"] * min(1, (y2 - y1) / 300)                  # above 300 pixels more size does not help


def shrink(picture):
    scale = min(1, TALLEST / picture.shape[0])
    return cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else picture.copy()


class BestPictures:
    """Keeps at most one picture per second for every person, and of those the best ones."""

    def __init__(self):
        self.pictures = {}           # person -> {second: (quality, picture)}

    def add(self, seconds: float, frame, people: list[dict]):
        height, width = frame.shape[:2]
        for person in people:
            value = quality(person, people, width, height)
            mine = self.pictures.setdefault(person["id"], {})
            if value > mine.get(int(seconds), (0, None))[0]:
                x1, y1, x2, y2 = (max(0, round(number)) for number in person["box"])
                mine[int(seconds)] = value, shrink(frame[y1:y2, x1:x2])
                if len(mine) > BEST:
                    del mine[min(mine, key=lambda second: mine[second][0])]

    def best(self, person: int) -> list:
        """The pictures of a person, the best one first."""
        return [picture for _, picture in sorted(self.pictures.get(person, {}).values(), key=lambda item: -item[0])]
