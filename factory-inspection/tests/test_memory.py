"""The memory with patches that are easy to calculate: every patch is a direction, and the distance is 1 minus the cosine."""
import math

import numpy as np
import pytest

from memory import Memory, area_to_patches, build, choose_limit, distances, measure


def patch(*degrees: float) -> np.ndarray:
    """Patches as unit vectors. Two directions with an angle of 60 degrees have the distance 0.5."""
    return np.array([[math.cos(math.radians(angle)), math.sin(math.radians(angle))] for angle in degrees], np.float32)


def photo(number: int, patches: np.ndarray, label: str = "good", first: bool = True, area=None) -> dict:
    return {"number": number, "patches": patches, "label": label, "first": first, "area": area}


FIRST = [photo(number, patch(*[angle] * 16)) for number, angle in enumerate((0, 10, 20, 30, 40), 1)]
SMALL = 1 - math.cos(math.radians(10))         # the distance between two neighbours: 0.0152


def with_defect(angle: float, patches: int = 1, rest: float = 20) -> np.ndarray:
    return patch(*[angle] * patches, *[rest] * (16 - patches))


def test_distances():
    known = patch(0, 90)
    assert distances(patch(0, 60, 45), known, block=1) == pytest.approx([0, 1 - math.cos(math.radians(30)), 1 - math.cos(math.radians(45))], abs=1e-6)
    assert distances(patch(0), patch()[:0].reshape(0, 2)) == pytest.approx([2])


def test_the_first_limit_is_a_little_above_the_most_unusual_good_photo():
    memory = build(FIRST)
    assert memory.limit == pytest.approx(1.1 * SMALL, rel=0.01)
    assert memory.score(patch(*[25] * 16)) < memory.limit < memory.score(with_defect(80, 4))


def test_a_small_defect_is_found_after_a_person_has_shown_one():
    small = with_defect(40 + 20)               # one patch of 16 is 20 degrees away from everything good: score 0.0603 / 5 = 0.0121
    before = build(FIRST)
    assert before.score(small) < before.limit
    after = build([*FIRST, photo(6, small, "defect", first=False)])
    assert after.score(with_defect(60, rest=10)) == pytest.approx(2 * before.score(small), rel=0.01) and after.score(with_defect(60, rest=10)) > after.limit
    assert after.score(patch(*[25] * 16)) < after.limit


def test_a_false_alarm_does_not_come_back():
    new_look = patch(*[70] * 16)
    before = build(FIRST)
    assert before.score(new_look) > before.limit
    after = build([*FIRST, photo(6, new_look, first=False)])
    assert after.score(patch(*[72] * 16)) < after.limit and after.limit == before.limit
    assert after.score(with_defect(120, 4)) > after.limit      # still not blind


def test_only_surprising_patches_are_added():
    after = build([*FIRST, photo(6, with_defect(70, 3), first=False)])
    assert len(after.patches["good"]) == 5 * 16 + 3


def test_only_the_marked_place_is_remembered():
    area = np.zeros(16, bool)
    area[[0, 1]] = True                        # the box holds the defect and one normal patch
    after = build([*FIRST, photo(6, with_defect(80), "defect", first=False, area=area)])
    assert after.patches["defect"] == pytest.approx(patch(80), abs=1e-6)


def test_a_photo_does_not_judge_itself():
    memory = build([*FIRST, photo(6, patch(*[70] * 16), first=False)])
    assert memory.score(patch(*[70] * 16)) == pytest.approx(0, abs=1e-6)
    assert memory.score(patch(*[70] * 16), without=6) == pytest.approx(1 - math.cos(math.radians(30)), rel=0.01)


def test_choose_limit():
    assert choose_limit([1, 2, 3], [], old=9) == 9
    assert choose_limit([1, 2, 3], [5, 6], old=9) == 4         # between good and bad
    assert choose_limit([1, 2, 3], [5, 6], old=3.5) == 3.5     # the old limit is already perfect
    assert choose_limit([1, 2, 3, 10], [5, 6, 7], old=2) == 4  # one strange good photo does not hide three defects


def test_measure():
    result = measure([1, 2, 6], [5, 9], limit=5.5)
    assert result == {"good": 3, "defect": 2, "missed": 1, "false_alarms": 1, "ranking": round(5 / 6, 4)}
    assert measure([], [], 1)["ranking"] is None


def test_the_marked_box_covers_the_right_patches():
    chosen = area_to_patches([0, 0, 50, 25], (4, 4)).reshape(4, 4)
    assert chosen.tolist() == [[True, True, False, False], *[[False] * 4] * 3]
    assert area_to_patches([80, 80, 81, 81], (4, 4)).reshape(4, 4)[3, 3] and area_to_patches([80, 80, 81, 81], (4, 4)).sum() == 1
    assert area_to_patches(None, (4, 4)) is None


def test_save_and_load(tmp_path):
    memory = build([*FIRST, photo(6, with_defect(80), "defect", first=False)])
    memory.save(tmp_path / "one.npz")
    again = Memory.load(tmp_path / "one.npz")
    assert again.limit == pytest.approx(memory.limit) and (again.photos["defect"] == 6).all()
    assert again.score(with_defect(80)) == pytest.approx(memory.score(with_defect(80)), abs=0.002)
