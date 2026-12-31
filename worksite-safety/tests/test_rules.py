import numpy as np
import pytest

from rules import Distances, hide_heads, in_zone, missing_gear, read_setup, too_close
from shared.geometry import GroundMap
from shared.problem import Problem
from shared.testing import thing

ANNA, BEN = thing(1, [100, 100, 200, 400]), thing(2, [400, 100, 500, 400])
FLAT = GroundMap([(0, 0), (1000, 0), (1000, 1000), (0, 1000)], [(0, 0), (10, 0), (10, 10), (0, 10)])        # one metre is 100 pixels


def item(label: str, box, score: float = 0.8) -> dict:
    return {"label": label, "box": box, "score": score}


def test_gear_goes_to_the_right_person():
    items = [item("no helmet", [130, 95, 170, 140]), item("vest", [110, 160, 190, 270]), item("helmet", [430, 95, 470, 140]), item("no vest", [410, 160, 490, 270])]
    assert missing_gear([ANNA, BEN], items) == {"helmet": [1], "vest": [2]}


def test_the_higher_score_wins_when_both_are_found():
    both = [item("helmet", [130, 95, 170, 140], 0.6), item("no helmet", [130, 95, 170, 140], 0.7)]
    assert missing_gear([ANNA], both)["helmet"] == [1]
    assert missing_gear([ANNA], [both[1], item("helmet", [130, 95, 170, 140], 0.9)])["helmet"] == []


def test_nobody_is_blamed_without_proof():
    assert missing_gear([ANNA], []) == {"helmet": [], "vest": []}
    assert missing_gear([ANNA], [item("no helmet", [130, 350, 170, 390])]) == {"helmet": [], "vest": []}      # at the feet
    assert missing_gear([ANNA], [item("no gloves", [130, 95, 170, 140])]) == {"helmet": [], "vest": []}


def test_the_feet_decide_about_the_zone():
    zone = [(0, 300), (300, 300), (300, 500), (0, 500)]
    assert in_zone([ANNA, BEN], zone) == [1]
    assert in_zone([ANNA], [(0, 0), (300, 0), (300, 200), (0, 200)]) == []             # only the head is in front of it
    assert in_zone([ANNA], []) == []


def run(places):
    """A machine at these places, one per second. Returns the last answer for a person whose feet are at 1.5 m, 4 m."""
    distances = Distances(FLAT)
    for second, x in enumerate(places):
        pairs = distances.update(second, [ANNA], [thing(9, [x - 50, 300, x + 50, 400], "forklift")])
    return pairs


def test_distance_to_a_moving_machine():
    pairs = run([700, 500, 350])
    assert pairs[0]["metres"] == pytest.approx(2.0, abs=0.01) and pairs[0]["moves"] is True
    assert too_close(pairs, 2.5, only_moving=True) == [1] and too_close(pairs, 1.5, only_moving=True) == []


def test_a_parked_machine_is_no_danger():
    pairs = run([350, 352, 349, 351])                                                  # the box only shakes
    assert too_close(pairs, 2.5, only_moving=True) == [] and too_close(pairs, 2.5, only_moving=False) == [1]


def test_a_person_is_not_their_own_machine():
    pairs = Distances(FLAT).update(0, [ANNA], [thing(9, [102, 100, 200, 398], "forklift")])
    assert pairs == []


def test_heads_are_hidden_and_the_colour_stays():
    frame = np.zeros((500, 600, 3), np.uint8)
    frame[94:160, 100:200] = np.random.default_rng(0).integers(0, 60, (66, 100, 3)) + np.array([0, 190, 190], np.uint8)       # a yellow helmet with fine detail
    before = frame.copy()
    hide_heads(frame, [ANNA])
    head = frame[94:160, 100:200]
    assert len(np.unique(head.reshape(-1, 3), axis=0)) <= 24                           # 6 x 4 squares
    assert np.abs(head.mean(axis=(0, 1)) - before[94:160, 100:200].mean(axis=(0, 1))).max() < 3
    assert (frame[160:] == before[160:]).all()


def test_setup():
    setup = read_setup({"zone": [[0, 0], [10, 0], [10, 10]], "ground": [[0, 100], [100, 100], [80, 40], [20, 40]], "width": 5, "length": 8})
    assert setup["metres"][2] == [5, 8] and read_setup(setup) == setup
    assert read_setup({}) == {"zone": [], "ground": [], "width": 0, "length": 0, "metres": []}


@pytest.mark.parametrize("setup", [{"zone": [[0, 0], [1, 1]]}, {"ground": [[0, 100], [100, 100], [80, 40], [20, 40]]}, {"door": []}])
def test_bad_setups(setup):
    with pytest.raises(Problem):
        read_setup(setup)
