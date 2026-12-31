"""Joining walks, with looks that are easy to calculate: a look is a direction, and the similarity is the cosine of the angle."""
import math

import numpy as np
import pytest

from linking import group, keep_numbers, nearest, places_agree


def walk(number: int, camera: str, start: float, end: float, angle: float, path: dict | None = None) -> dict:
    vector = np.array([math.cos(math.radians(angle)), math.sin(math.radians(angle))], np.float32)
    return {"id": number, "camera": camera, "start": start, "end": end, "vector": vector, "path": path or {}}


def straight(start: int, seconds: int, x: float, y: float = 0, speed: float = 1) -> dict:
    return {start + second: (x + speed * second, y) for second in range(seconds)}


def test_the_same_looks_are_the_same_person():
    walks = [walk(1, "Door", 0, 10, 0), walk(2, "Shop", 60, 70, 5), walk(3, "Shop", 80, 90, 80)]
    assert group(walks, 0.9) == [[0, 1], [2]]
    assert group(walks, 0.999) == [[0], [1], [2]] and group([], 0.9) == []


def test_nobody_is_twice_in_one_picture():
    assert group([walk(1, "Door", 0, 10, 0), walk(2, "Door", 5, 15, 0)], 0.9) == [[0], [1]]
    assert group([walk(1, "Door", 0, 10, 0), walk(2, "Door", 20, 30, 0)], 0.9) == [[0, 1]]


def test_a_stranger_cannot_join_through_a_third_walk():
    walks = [walk(1, "Door", 0, 10, 0), walk(2, "Door", 5, 15, 3), walk(3, "Shop", 60, 70, 1)]
    assert group(walks, 0.9) == [[0, 2], [1]]


def test_the_average_of_a_group_counts_and_not_one_lucky_pair():
    walks = [walk(1, "A", 0, 1, 0), walk(2, "B", 5, 6, 24), walk(3, "C", 9, 10, 50)]      # 1-2: 0.91, 2-3: 0.90, 1-3: 0.64
    assert group(walks, 0.87) == [[0, 1], [2]]


def test_nobody_walks_100_metres_in_4_seconds():
    here, there = walk(1, "Door", 0, 2, 0, straight(0, 3, 0)), walk(2, "Shop", 6, 8, 0, straight(6, 3, 100))
    assert places_agree(here, there) is False and group([here, there], 0.9) == [[0], [1]]
    later = walk(3, "Shop", 60, 62, 0, straight(60, 3, 100))
    assert places_agree(here, later) is True and group([here, later], 0.9) == [[0, 1]]
    assert places_agree(here, walk(4, "Shop", 6, 8, 0)) is None


def test_two_cameras_that_see_the_same_place():
    here = walk(1, "Left", 0, 5, 0, straight(0, 6, 0))
    same, other = walk(2, "Right", 0, 5, 35, straight(0, 6, 0.5)), walk(3, "Right", 0, 5, 0, straight(0, 6, 10))
    assert group([here, walk(2, "Right", 0, 5, 35)], 0.9) == [[0], [1]]                   # 0.82 without a plan
    assert group([here, same], 0.9) == [[0, 1]]                                           # 0.82 + 0.15
    assert group([here, other], 0.9) == [[0], [1]]                                        # 10 metres away at the same time


def test_what_a_person_decided_wins():
    walks = [walk(1, "Door", 0, 10, 0), walk(2, "Shop", 60, 70, 90), walk(3, "Shop", 80, 90, 0)]
    assert group(walks, 0.9) == [[0, 2], [1]]
    assert group(walks, 0.9, {(1, 2): True, (1, 3): False}) == [[0, 1], [2]]


def test_people_keep_their_numbers():
    assert keep_numbers([[0, 1], [2], [3]], [7, 7, 7, None], 9) == [7, 9, 10]
    assert keep_numbers([[0, 1, 2]], [4, 5, 5], 9) == [5]
    assert keep_numbers([[0], [1]], [None, None], 1) == [1, 2]


def test_nearest():
    walks = [walk(1, "A", 0, 1, 60), walk(2, "A", 0, 1, 10), walk(3, "A", 0, 1, 90)]
    found = nearest(np.array([1, 0], np.float32), walks, count=2)
    assert [item["id"] for _, item in found] == [2, 1] and found[1][0] == pytest.approx(0.5, abs=1e-6)
