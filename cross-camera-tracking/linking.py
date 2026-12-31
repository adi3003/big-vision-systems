"""Decide which walks belong to the same person.

A "walk" is one person followed in one video: camera, start, end, the vector that describes the looks, and (if the camera
is on the floor plan) the place in every second. No model is needed here, so everything can be tested with small numbers.
"""
import math
import statistics

import numpy as np

SPEED = 2.5                          # metres per second. Nobody walks faster in a shop or an office
NEAR = 2.5                           # metres. Places from two cameras never agree perfectly
SIDE_BY_SIDE = 1.0                   # two cameras that see someone at the same place at the same time see the same person
BONUS = 0.15                         # so much more similar are two walks at the same place
COMMON = 3                           # seconds that two walks must share before their places are compared


def places_agree(a: dict, b: dict) -> bool | None:
    """Can this be one person, judging by place and time? None means: no plan, so we cannot say."""
    if not a["path"] or not b["path"]:
        return None
    gap = distance_at_same_time(a, b)
    if gap is not None:
        return gap <= NEAR
    first, second = sorted((a, b), key=lambda walk: walk["start"])
    last, begin = max(first["path"]), min(second["path"])
    return math.dist(first["path"][last], second["path"][begin]) <= SPEED * max(0, begin - last) + NEAR


def distance_at_same_time(a: dict, b: dict) -> float | None:
    """`path` is {second: (x, y)}, with the same clock for all cameras. The median forgives a few wrong places."""
    common = a["path"].keys() & b["path"].keys()
    return statistics.median(math.dist(a["path"][second], b["path"][second]) for second in common) if len(common) >= COMMON else None


def compare(walks: list[dict], decisions: dict[tuple[int, int], bool]) -> tuple[np.ndarray, np.ndarray]:
    """For every pair of walks: how similar they are (cosine, -1 to 1), and whether they can be the same person at all."""
    vectors = np.array([walk["vector"] for walk in walks], np.float32)
    similar, possible = (vectors @ vectors.T).astype(np.float64), np.ones((len(walks), len(walks)), bool)
    for i, a in enumerate(walks):
        for j in range(i + 1, len(walks)):
            b = walks[j]
            answer = decisions.get((min(a["id"], b["id"]), max(a["id"], b["id"])))
            if answer is not None:                                                        # a person has decided
                possible[i, j], similar[i, j] = answer, 2 if answer else -1
            elif a["camera"] == b["camera"] and a["start"] < b["end"] and b["start"] < a["end"]:
                possible[i, j] = False                                                    # nobody is twice in one picture
            else:
                possible[i, j] = places_agree(a, b) is not False
                gap = distance_at_same_time(a, b) if a["path"] and b["path"] else None
                similar[i, j] += BONUS if gap is not None and gap <= SIDE_BY_SIDE else 0
            possible[j, i], similar[j, i] = possible[i, j], similar[i, j]
    return similar, possible


def group(walks: list[dict], limit: float, decisions: dict[tuple[int, int], bool] | None = None) -> list[list[int]]:
    """Join the two most similar groups again and again, until no two groups are similar enough.

    The similarity of two groups is the average over all their pairs. So one lucky pair cannot join two strangers.
    Returns lists of positions in `walks`.
    """
    if not walks:
        return []
    similar, possible = compare(walks, decisions or {})
    groups = {number: [number] for number in range(len(walks))}
    score = np.where(possible, similar, -np.inf)
    np.fill_diagonal(score, -np.inf)
    while len(groups) > 1:
        a, b = np.unravel_index(np.argmax(score), score.shape)
        if score[a, b] < limit:
            break
        size_a, size_b = len(groups[a]), len(groups[b])
        # The new average follows from the two old ones. A pair that is not possible (-inf) stays not possible.
        joined = (score[a] * size_a + score[b] * size_b) / (size_a + size_b)
        score[a], score[:, a] = joined, joined
        score[b], score[:, b], score[a, a] = -np.inf, -np.inf, -np.inf
        groups[a] += groups.pop(b)
    return sorted((sorted(members) for members in groups.values()), key=lambda members: members[0])


def keep_numbers(groups: list[list[int]], old: list[int | None], next_number: int) -> list[int]:
    """Give every group a person number. A group keeps the number that most of its walks had before."""
    votes = []
    for place, members in enumerate(groups):
        numbers = [old[member] for member in members if old[member] is not None]
        votes += [(numbers.count(number), place, number) for number in set(numbers)]
    chosen, used = {}, set()
    for _, place, number in sorted(votes, key=lambda vote: (-vote[0], vote[2])):
        if place not in chosen and number not in used:
            chosen[place] = number
            used.add(number)
    for place in range(len(groups)):
        if place not in chosen:
            chosen[place] = next_number
            next_number += 1
    return [chosen[place] for place in range(len(groups))]


def nearest(vector: np.ndarray, walks: list[dict], count: int = 12) -> list[tuple[float, dict]]:
    """The walks that look most like this vector."""
    ranked = sorted(((float(np.dot(vector, walk["vector"])), walk) for walk in walks), key=lambda item: -item[0])
    return ranked[:count]
