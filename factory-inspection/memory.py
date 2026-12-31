"""The memory of one product: what good parts look like, and what known defects look like.

A photo is cut into a grid of small patches, and a model describes every patch with a list of numbers.
A patch is suspicious when nothing similar is in the memory of good patches. No training is needed:
to learn something new, patches are added to the memory. The idea comes from PatchCore (Roth et al., 2022).
"""
from pathlib import Path

import numpy as np

KEEP = 0.5                           # of a corrected good photo, only patches above this share of the limit are added
MOST_PATCHES = 40_000                # keeps the memory small and the search fast
TOP = 5                              # the score of a photo is the average of its most suspicious patches
FIRST_PHOTOS = 5                     # with fewer good photos the system would only guess
LOWEST_LIMIT = 0.001                 # a limit of nothing would call every part a defect


def distances(patches: np.ndarray, known: np.ndarray, block: int = 4096) -> np.ndarray:
    """For every patch the distance to the most similar known one: 0 is equal, 1 has nothing in common."""
    best = np.full(len(patches), 2.0, np.float32)
    for start in range(0, len(known), block):           # in blocks, so a large memory does not need much space
        best = np.minimum(best, 1 - (patches @ known[start:start + block].T).max(axis=1))
    return np.maximum(best, 0)


def photo_score(scores: np.ndarray) -> float:
    return float(np.sort(scores)[-TOP:].mean())


class Memory:
    def __init__(self, numbers: int):
        """`numbers` is how many numbers describe one patch."""
        self.patches = {"good": np.zeros((0, numbers), np.float32), "defect": np.zeros((0, numbers), np.float32)}
        self.photos = {"good": np.zeros(0, np.int64), "defect": np.zeros(0, np.int64)}      # the photo that each patch came from
        self.limit = 0.0

    def add(self, label: str, patches: np.ndarray, photo: int):
        together = np.concatenate([self.patches[label], patches])
        photos = np.concatenate([self.photos[label], np.full(len(patches), photo)])
        if len(together) > MOST_PATCHES:                 # leave out patches at equal steps
            keep = np.linspace(0, len(together) - 1, MOST_PATCHES).astype(int)
            together, photos = together[keep], photos[keep]
        self.patches[label], self.photos[label] = together, photos

    def suspicion(self, patches: np.ndarray, without: int | None = None) -> np.ndarray:
        """How suspicious every patch is.

        First: how far is it from everything good? Then: if it is closer to a known defect than to anything good, add the difference.
        So a small scratch that looks nearly normal is found once a person has shown one like it.
        `without` leaves out what came from this photo, because a photo always fits to itself.
        """
        known = {label: self.patches[label] if without is None else self.patches[label][self.photos[label] != without] for label in self.patches}
        far_from_good = distances(patches, known["good"])
        if not len(known["defect"]):
            return far_from_good
        return far_from_good + np.maximum(0, far_from_good - distances(patches, known["defect"]))

    def score(self, patches: np.ndarray, without: int | None = None) -> float:
        return photo_score(self.suspicion(patches, without))

    def learn(self, label: str, patches: np.ndarray, photo: int, area: np.ndarray | None = None):
        """A person has judged this photo. Remember only the part that matters."""
        scores = self.suspicion(patches)
        if label == "good":
            chosen = scores > KEEP * self.limit          # what surprised the system
        elif area is not None and area.any():
            chosen = area & (scores >= scores[area].mean())      # a marked box also holds some normal surface: leave that out
        else:
            chosen = np.argsort(scores)[-TOP:]           # no mark: the most suspicious patches
        self.add(label, patches[chosen], photo)

    def save(self, path: Path):
        half = {f"{label}_patches": self.patches[label].astype(np.float16) for label in self.patches}      # half the size, nearly the same numbers
        np.savez(path, limit=self.limit, good_photos=self.photos["good"], defect_photos=self.photos["defect"], **half)

    @classmethod
    def load(cls, path: Path) -> "Memory":
        with np.load(path, allow_pickle=False) as saved:
            memory = cls(saved["good_patches"].shape[1])
            for label in memory.patches:
                memory.patches[label], memory.photos[label] = saved[f"{label}_patches"].astype(np.float32), saved[f"{label}_photos"]
            memory.limit = float(saved["limit"])
        return memory


def build(photos: list[dict]) -> Memory:
    """Make the memory from all judged photos: number, patches, label, first (yes or no) and area.

    It is always built from the beginning. So a judgement that a person took back leaves no trace.
    """
    first, corrected = [photo for photo in photos if photo["first"]], [photo for photo in photos if not photo["first"]]
    memory = Memory(first[0]["patches"].shape[1])
    for photo in first:
        memory.add("good", photo["patches"], photo["number"])
    memory.limit = max(LOWEST_LIMIT, 1.1 * max(memory.score(photo["patches"], without=photo["number"]) for photo in first))
    for photo in corrected:
        memory.learn(photo["label"], photo["patches"], photo["number"], photo["area"])
    scores = {"good": [], "defect": []}
    for photo in photos:
        scores[photo["label"]].append(memory.score(photo["patches"], without=photo["number"]))
    memory.limit = max(LOWEST_LIMIT, choose_limit(scores["good"], scores["defect"], memory.limit))
    return memory


def choose_limit(good: list[float], defect: list[float], old: float) -> float:
    """The limit that makes the fewest mistakes on all photos that a person has judged.

    The share of missed defects counts as much as the share of false alarms. Between two equal choices
    the one closest to the old limit wins, so a single photo cannot move the limit far.
    """
    if not defect:
        return old                   # good photos alone cannot say where defects begin
    ordered = sorted({*good, *defect})
    choices = [old, ordered[0] * 0.95, *((a + b) / 2 for a, b in zip(ordered, ordered[1:])), ordered[-1] * 1.05]

    def mistakes(limit: float) -> float:
        return sum(score > limit for score in good) / max(1, len(good)) + sum(score <= limit for score in defect) / len(defect)

    return min(choices, key=lambda limit: (round(mistakes(limit), 6), abs(limit - old)))


def measure(good: list[float], defect: list[float], limit: float) -> dict:
    """How well a version works on photos that it never learned from."""
    pairs = [(bad > fine) + 0.5 * (bad == fine) for bad in defect for fine in good]
    return {
        "good": len(good), "defect": len(defect),
        "missed": sum(score <= limit for score in defect), "false_alarms": sum(score > limit for score in good),
        # The chance that a photo with a defect gets a higher score than a good one (AUROC). It does not depend on the limit.
        "ranking": round(sum(pairs) / len(pairs), 4) if pairs else None,
    }


def area_to_patches(box: list[float] | None, grid: tuple[int, int]) -> np.ndarray | None:
    """Turn a marked box (left, top, right, bottom in percent) into yes or no for every patch."""
    if box is None:
        return None
    rows, columns = grid
    left, top, right, bottom = box
    x, y = (np.arange(columns) + 0.5) * 100 / columns, (np.arange(rows) + 0.5) * 100 / rows
    inside = ((y >= top) & (y <= bottom))[:, None] & ((x >= left) & (x <= right))[None, :]
    if not inside.any():             # smaller than one patch: take the patch in its middle
        inside[min(rows - 1, int((top + bottom) / 200 * rows)), min(columns - 1, int((left + right) / 200 * columns))] = True
    return inside.ravel()
