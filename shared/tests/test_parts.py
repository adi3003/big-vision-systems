"""Alerts, settings, database, reports and uploads."""
import io

import pytest
from PIL import Image

from shared.alerts import Watch
from shared.database import Database, where
from shared.problem import Problem
from shared.reports import csv_reply, read_time
from shared.settings import Setting, Settings
from shared.uploads import open_photo


def test_watch_reports_once_and_only_after_the_hold_time():
    watch = Watch(hold=2, gap=1)
    reported = [second for second in range(6) if watch.update(second, ["zone"])]
    assert reported == [2]
    watch.end()
    assert [(case["start"], case["last"]) for case in watch.finished] == [(0, 5)]


@pytest.mark.parametrize("gap, reported", [(1, []), (2, [2])])
def test_watch_forgives_only_a_short_gap(gap, reported):
    # It is missing for one second at 1, and for two seconds at 3 and 4.
    seen = {0: ["a"], 1: [], 2: ["a"], 3: [], 4: [], 5: ["a"], 6: ["a"]}
    watch = Watch(hold=2, gap=gap)
    assert [second for second, keys in seen.items() if watch.update(second, keys)] == reported


def test_watch_keeps_people_apart():
    watch = Watch(hold=1, gap=1)
    watch.update(0, [1])
    watch.update(1, [1, 2])
    assert [case["key"] for case in watch.update(2, [1, 2])] == [2]


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.db", "CREATE TABLE IF NOT EXISTS fruit (name TEXT, price REAL);")


def test_database_saves_all_changes_or_none(db):
    with pytest.raises(ValueError):
        with db.together():
            db.insert("fruit", name="apple", price=1)
            raise ValueError
    assert db.rows("SELECT * FROM fruit") == []
    with db.together():
        db.insert("fruit", name="apple", price=1)
    assert db.row("SELECT * FROM fruit") == {"name": "apple", "price": 1}


def test_where():
    assert where(camera="Door", kind="", at_from="2026-12-01", at_to=None) == ("WHERE camera = ? AND at >= ?", ["Door", "2026-12-01"])
    assert where(camera=None) == ("", [])


FIELDS = [Setting("limit", "Limit", 50, 5, 200), Setting("size", "Size", "small", choices=("small", "large")), Setting("on", "On", True)]


def test_settings_are_saved_and_have_defaults(db):
    settings = Settings(db, FIELDS)
    assert settings.values() == {"limit": 50, "size": "small", "on": True}
    settings.save({"limit": 80.0, "on": False})
    assert Settings(db, FIELDS).values() == {"limit": 80, "size": "small", "on": False}
    assert [field["kind"] for field in settings.describe()] == ["number", "text", "yes/no"]


@pytest.mark.parametrize("change", [{"limit": 4}, {"limit": "80"}, {"limit": True}, {"limit": float("nan")}, {"size": "huge"}, {"on": 1}, {"other": 1}])
def test_a_wrong_setting_changes_nothing(db, change):
    settings = Settings(db, FIELDS)
    with pytest.raises(Problem):
        settings.save({"on": False, **change} if "on" not in change else change)
    assert settings.values()["on"] is True


def test_times():
    assert read_time("2026-12-29T10:00") == "2026-12-29 10:00:00" and read_time("") == ""
    with pytest.raises(Problem):
        read_time("yesterday")


def test_csv_cannot_carry_formulas():
    text = csv_reply("a.csv", [{"text": "=1+1", "price": -5, "hidden": 1}], ["text", "price"]).body.decode("utf-8-sig")
    assert text == "text,price\n'=1+1,-5\n"


def test_photos():
    file = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6                 # "turn me by 90 degrees"
    Image.new("RGB", (40, 20)).save(file, "JPEG", exif=exif)
    assert open_photo(file.getvalue()).size == (20, 40)
    with pytest.raises(Problem):
        open_photo(b"this is not a photo")
