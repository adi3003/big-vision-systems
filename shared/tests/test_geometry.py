import pytest

from shared.geometry import CountingLine, GroundMap, feet, inside, paths_cross, read_points, to_pixels
from shared.problem import Problem

SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]


@pytest.mark.parametrize("point, answer", [((5, 5), True), ((11, 5), False), ((5, -1), False), ((9.9, 9.9), True)])
def test_inside_a_square(point, answer):
    assert inside(point, SQUARE) is answer


def test_inside_a_shape_with_a_dent():
    shape = [(0, 0), (10, 0), (10, 10), (5, 3), (0, 10)]
    assert inside((2, 4), shape) and inside((8, 4), shape)
    assert not inside((5, 8), shape)


def test_paths_cross():
    assert paths_cross((0, 0), (10, 10), (0, 10), (10, 0))
    assert not paths_cross((0, 0), (1, 1), (0, 10), (10, 0))


def test_feet_and_pixels():
    assert feet([10, 20, 30, 100]) == (20, 100)
    assert to_pixels([[50, 10]], 200, 100) == [(100, 10)]


def walk(line, places, thing=1):
    return [answer for answer in (line.update(thing, place) for place in places) if answer]


def test_counting_line_knows_the_direction():
    line = CountingLine((0, 100), (200, 100), margin=5)       # from left to right, so side A is above and B is below
    assert walk(line, [(50, 60), (50, 90), (50, 130)]) == ["A to B"]
    assert walk(line, [(50, 60)]) == ["B to A"]


def test_a_shaking_box_on_the_line_is_counted_once():
    line = CountingLine((0, 100), (200, 100), margin=5)
    assert walk(line, [(50, 60), (50, 99), (50, 102), (50, 98), (50, 101), (50, 120)]) == ["A to B"]


def test_going_around_the_line_does_not_count():
    line = CountingLine((0, 100), (200, 100), margin=5)
    assert walk(line, [(250, 60), (250, 140)]) == []


def test_ground_map_with_a_simple_scale():
    ground = GroundMap([(0, 0), (100, 0), (100, 200), (0, 200)], [(0, 0), (5, 0), (5, 10), (0, 10)])
    assert ground.metres((50, 100)) == pytest.approx((2.5, 5), abs=1e-4)


def test_ground_map_with_perspective_and_large_map_numbers():
    # A road that is 10 m wide and 40 m long. Far away it looks small.
    picture = [(100, 400), (500, 400), (350, 200), (250, 200)]
    ground = GroundMap(picture, [(458000, 4462000), (458010, 4462000), (458010, 4462040), (458000, 4462040)])
    for place, wanted in zip(picture, [(458000, 4462000), (458010, 4462000), (458010, 4462040), (458000, 4462040)]):
        assert ground.metres(place) == pytest.approx(wanted, abs=0.01)
    # The far half of the road fills less of the picture than the near half.
    assert ground.metres((300, 300))[1] - 4462000 < 20
    assert ground.metres((300, 100)) is None                  # above the horizon, which is at 133 pixels


def test_points_on_one_line_are_refused():
    with pytest.raises(Problem):
        GroundMap([(0, 0), (10, 0), (20, 0), (0, 10)], [(0, 0), (1, 0), (2, 0), (0, 1)])


@pytest.mark.parametrize("value, count", [("text", 2), ([[1, 2]], 2), ([[1, 2], [3, 400]], 2), ([[1, 2], [3]], 2), ([[1, 2], [3, 4]], None)])
def test_bad_points(value, count):
    with pytest.raises(Problem):
        read_points(value, count)


def test_good_points():
    assert read_points([[0, 100], [50, 2.5]], 2) == [[0.0, 100.0], [50.0, 2.5]]
