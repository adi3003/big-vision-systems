import numpy as np
import pytest

from plates import clean, cut_plate, is_enough, look_up, owner, to_keep, vote


def test_vote_repairs_single_mistakes():
    assert vote([("AB12", 1), ("A812", 1), ("AB72", 1)]) == ("AB12", 0.67)


def test_vote_ignores_readings_with_another_length():
    text, agree = vote([("DL3CAF1234", 0.9), ("DL3CAF1234", 0.9), ("3CAF1234", 0.6)])
    assert text == "DL3CAF1234" and agree == pytest.approx(0.75)


def test_vote_without_a_useful_reading():
    assert vote([]) == ("", 0.0) and vote([("A", 0.9), ("", 0.0)]) == ("", 0.0)


def test_reading_stops_when_enough_pictures_agree():
    assert is_enough([("AB12", 1)] * 6)
    assert not is_enough([("AB12", 1)] * 5) and not is_enough([("AB12", 1), ("CD34", 1)] * 3)


def test_watch_list():
    text = "ab-12 cd\nXY 99 ZZ"
    assert look_up("AB12CD", text) == "Plate AB12CD is on the list"
    assert "please check" in look_up("A812CD", text) and "please check" in look_up("XY99Z", text)
    assert look_up("MN55PQ", text) == "" and look_up("", text) == "" and look_up("AB12CD", "") == ""


def test_what_is_kept():
    assert [to_keep("AB12CD", choice) for choice in ("full", "masked", "no")] == ["AB12CD", "***2CD", ""]
    assert to_keep("", "masked") == ""


def test_owner_is_the_smallest_vehicle_around_the_plate():
    truck, car = {"box": [0, 0, 500, 500]}, {"box": [100, 100, 300, 300]}
    assert owner([truck, car], [180, 260, 220, 280]) is car
    assert owner([truck, car], [400, 400, 440, 420]) is truck
    assert owner([car], [400, 400, 440, 420]) is None


def test_cut_plate():
    frame = np.zeros((200, 400, 3), np.uint8)
    assert [part.shape[:2] for part in cut_plate(frame, [100, 50, 200, 70])] == [(22, 110)]
    top, bottom = cut_plate(frame, [100, 50, 160, 90])        # nearly square: two lines
    assert top.shape[1] == bottom.shape[1] == 66 and top.shape[0] + bottom.shape[0] > 44
    assert cut_plate(frame, [390, 190, 420, 205])[0].size     # partly outside the picture


def test_clean():
    assert clean(" dl-3c af·1234 ") == "DL3CAF1234"
