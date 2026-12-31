import pytest

from shared.problem import Problem
from shop import FloorMap, Queue, read_setup

AREA = [(0, 0), (100, 0), (100, 100), (0, 100)]


def test_a_wait_has_the_right_length():
    queue = Queue(AREA)
    for second in range(11):
        assert queue.update(second, {7: (50, 50)}) == []
    assert queue.now(10) == {7: 10}
    assert [queue.update(second, {7: (500, 50)}) for second in (11, 12)] == [[], []]
    assert queue.update(13, {}) == [{"person": 7, "start": 0, "seconds": 10}]
    assert queue.now(13) == {}


def test_walking_through_is_not_waiting():
    queue = Queue(AREA)
    for look in range(5):
        queue.update(look / 2, {1: (10 + 20 * look, 50)})
    assert queue.now(2) == {} and queue.end() == []


def test_a_person_who_is_hidden_for_a_moment_keeps_the_place():
    queue = Queue(AREA)
    for second in (0, 1, 3, 4, 5):   # not seen at 2
        assert queue.update(second, {1: (50, 50)}) == []
    assert queue.end() == [{"person": 1, "start": 0, "seconds": 5}]


def test_people_have_their_own_times():
    queue = Queue(AREA)
    for second in range(9):
        queue.update(second, {1: (20, 20)} | ({2: (60, 60)} if second >= 4 else {}))
    assert queue.now(8) == {1: 8, 2: 4}


def test_without_an_area_nobody_waits():
    queue = Queue([])
    queue.update(0, {1: (5, 5)})
    queue.update(9, {1: (5, 5)})
    assert queue.end() == []


def test_heat_map_tells_walking_from_standing():
    floor = FloorMap(320, 180)       # every cell is 10 x 10 pixels
    for look in range(41):
        seconds = look / 10
        floor.update(seconds, {1: (55, 95), 2: (seconds * 50, 45)})
    assert floor.all.sum() == pytest.approx(8, abs=0.01)                   # two people, four seconds each
    assert floor.all[9, 5] == floor.all.max() == pytest.approx(4, abs=0.01)
    assert floor.still[9, 5] == pytest.approx(3.6, abs=0.11)               # the first half second is too short to know
    assert floor.still[4].sum() == 0 and floor.all[4].sum() == pytest.approx(4, abs=0.01)


def test_heat_map_does_not_guess_when_a_person_was_lost():
    floor = FloorMap(320, 180)
    floor.update(0, {1: (55, 95)})
    floor.update(30, {1: (55, 95)})
    assert floor.all.sum() == 0


def test_setup():
    setup = read_setup({"door": [[0, 50], [100, 50]], "inside": "A", "queue": [[0, 0], [50, 0], [50, 50]]})
    assert setup["inside"] == "A" and len(setup["queue"]) == 3 and read_setup(setup) == setup
    assert read_setup({}) == {"door": [[0, 60], [100, 60]], "inside": "B", "queue": []}


@pytest.mark.parametrize("setup", [{"door": [[0, 0], [1, 1]]}, {"door": [[0, 0]]}, {"queue": [[0, 0], [1, 1]]}, {"inside": "C"}, {"line": []}])
def test_bad_setups(setup):
    with pytest.raises(Problem):
        read_setup(setup)
