import pytest

from road import SpeedMeter, is_jam, place_on_road, read_setup
from shared.geometry import make_ground
from shared.problem import Problem

ROAD = [[20, 90], [80, 90], [60, 40], [40, 40]]


@pytest.mark.parametrize("kmh, looks", [(30, 10), (50, 12), (120, 25)])
def test_speed_of_a_steady_car(kmh, looks):
    meter = SpeedMeter()
    for look in range(3 * looks):
        meter.update(look / looks, (2.0, look / looks * kmh / 3.6))
    assert meter.typical() == pytest.approx(kmh, abs=0.1)


def test_speed_with_a_shaking_box_and_one_wild_place():
    meter = SpeedMeter()
    for look in range(40):
        shake = 0.15 if look % 2 else -0.15
        meter.update(look / 10, (0, look / 10 * 10 + shake + (5 if look == 20 else 0)))
    assert meter.typical() == pytest.approx(36, abs=1.5)      # 10 metres per second


def test_too_short_to_measure():
    meter = SpeedMeter()
    assert [meter.update(look / 10, (0, look)) for look in range(6)] == [None] * 6
    assert meter.typical() is None
    assert meter.update(0.6, (0, 6)) == pytest.approx(36)


def test_speed_does_not_depend_on_the_direction():
    meter = SpeedMeter()
    for look in range(20):
        meter.update(look / 10, (-3 * look / 10, 4 * look / 10))
    assert meter.typical() == pytest.approx(18)               # 3 and 4 metres per second make 5


def test_setup_with_width_and_length():
    setup = read_setup({"road": ROAD, "width": 7, "length": 30, "allowed": "A to B"})
    assert setup["metres"] == [[0, 0], [7, 0], [7, 30], [0, 30]] and setup["line"] == [[0, 60], [100, 60]]
    assert read_setup(setup) == setup                         # a saved set-up can be read again


def test_setup_with_known_places():
    places = [[458000, 100], [458007, 100], [458007, 130], [458000, 130]]
    assert read_setup(read_setup({"road": ROAD, "metres": places}))["metres"] == places


@pytest.mark.parametrize("setup", [
    {"line": [[0, 50]]}, {"line": [[50, 50], [51, 50]]}, {"road": ROAD}, {"road": ROAD, "width": 0, "length": 9}, {"road": ROAD[:3], "width": 7, "length": 9},
    {"road": [[10, 10], [20, 10], [30, 10], [40, 10]], "width": 7, "length": 9}, {"allowed": "up"}, {"zone": []}, {"road": ROAD, "metres": [[0, 0]] * 3},
], ids=["one point", "short line", "no size", "no width", "three corners", "corners on one line", "direction", "unknown part", "three places"])
def test_bad_setups(setup):
    with pytest.raises(Problem):
        read_setup(setup)


def test_places_are_only_used_where_they_are_exact():
    ground = make_ground(read_setup({"road": ROAD, "width": 7, "length": 30}), "road", 1000, 1000)
    assert place_on_road(ground, [450, 700, 550, 900], 1000, 1000) == pytest.approx((3.5, 0), abs=0.01)
    assert place_on_road(ground, [450, 700, 550, 999], 1000, 1000) is None       # its lower edge is cut off
    assert place_on_road(ground, [490, 150, 510, 170], 1000, 1000) is None       # too far away
    assert make_ground(read_setup({}), "road", 1000, 1000) is None


def test_traffic_jam():
    assert is_jam([3, 5, 2, 40], 4, 10)
    assert not is_jam([3, 5, 2], 4, 10) and not is_jam([3, 40, 50, 60], 4, 10)
