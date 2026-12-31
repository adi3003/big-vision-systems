from datetime import datetime

import numpy as np
import pytest

from crops import BestPictures, quality
from floor import read_setup
from pipeline import is_closed
from shared.problem import Problem
from shared.testing import thing

ANNA = thing(1, [100, 100, 200, 400])


def test_a_good_picture():
    assert quality(ANNA, [ANNA], 1000, 800) == pytest.approx(0.9)
    assert quality(thing(1, [100, 100, 150, 250]), [], 1000, 800) == pytest.approx(0.45)      # half the size, half the value


@pytest.mark.parametrize("box", [[0, 100, 100, 400], [100, 500, 200, 800], [100, 100, 120, 150], [100, 100, 400, 400]])
def test_bad_pictures(box):
    """Cut off on the left, cut off at the bottom, too small, not the shape of a person."""
    assert quality(thing(1, box), [], 1000, 800) == 0


def test_a_hidden_person_is_not_used():
    in_front, behind = thing(2, [150, 120, 250, 450]), thing(3, [150, 80, 250, 380])
    assert quality(ANNA, [ANNA, in_front], 1000, 800) == 0
    assert quality(ANNA, [ANNA, behind], 1000, 800) > 0 and quality(in_front, [ANNA, in_front], 1000, 800) > 0


def test_the_best_pictures_of_different_seconds_are_kept():
    pictures = BestPictures()
    for look in range(40):                     # two looks per second for 20 seconds, the person comes closer
        pictures.add(look / 2, np.zeros((800, 1000, 3), np.uint8), [thing(1, [100, 100, 150, 200 + look])])
    best = pictures.best(1)
    assert len(best) == 8 and [picture.shape[0] for picture in best] == [139 - 2 * number for number in range(8)]
    assert pictures.best(99) == []


def test_place_on_the_plan():
    floor = [[0, 100], [100, 100], [80, 40], [20, 40]]
    straight = read_setup({"floor": floor, "width": 2, "length": 4, "x": 10, "y": 5})
    assert straight["metres"] == [[10, 5], [12, 5], [12, 9], [10, 9]] and read_setup(straight) == straight
    assert read_setup({"floor": floor, "width": 2, "length": 4, "x": 10, "y": 5, "turn": 90})["metres"] == [[10, 5], [10, 3], [14, 3], [14, 5]]
    given = read_setup({"floor": floor, "metres": [[1, 1], [2, 1], [2, 3], [1, 3]]})
    assert given["metres"][2] == [2, 3] and read_setup({})["floor"] == []


@pytest.mark.parametrize("setup", [{"door": []}, {"floor": [[0, 0]]}, {"x": "left"}, {"floor": [[0, 100], [100, 100], [80, 40], [20, 40]]}])
def test_bad_setups(setup):
    with pytest.raises(Problem):
        read_setup(setup)


@pytest.mark.parametrize("time, text, closed", [("22:00", "21:00-06:00", True), ("05:59", "21:00-06:00", True), ("06:00", "21:00-06:00", False), ("12:30", "12:00-13:00", True), ("14:00", "12:00-13:00", False), ("22:00", "", False), ("22:00", "at night", False)])
def test_closing_time(time, text, closed):
    assert is_closed(datetime.fromisoformat(f"2026-12-01T{time}"), text) is closed
