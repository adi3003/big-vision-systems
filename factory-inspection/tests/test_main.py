"""The whole station, with a stand-in for the model: a photo has 4 x 4 patches, and the grey value of a patch is its direction."""
import io
import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import main
import model

client = TestClient(main.app)


def describe(photo: Image.Image) -> np.ndarray:
    grey = np.asarray(photo.convert("L").resize((4, 4), Image.Resampling.BOX), np.float32).ravel()
    return np.stack([np.cos(grey / 255 * math.pi / 2), np.sin(grey / 255 * math.pi / 2)], axis=1).astype(np.float32)


def part(grey: int, spot: int | None = None, size: int = 1) -> bytes:
    """A part in one grey value. `spot` paints the first patches in another one."""
    photo = Image.new("RGB", (40, 40), (grey, grey, grey))
    if spot is not None:
        photo.paste((spot, spot, spot), (0, 0, 10 * size, 10 * size))
    output = io.BytesIO()
    photo.save(output, "PNG")
    return output.getvalue()


GOOD = [part(grey) for grey in (60, 90, 120, 150, 180)]
SMALL_DEFECT = part(120, spot=237)             # one patch, a little too far from everything good
LARGE_DEFECT = part(120, spot=255, size=2)     # four patches


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(model, "GRID", (4, 4))
    monkeypatch.setattr(model, "describe", describe)
    for product in main.station.products():
        main.station.delete_product(product["id"])
    main.station.db.run("DELETE FROM settings")


def files(photos: list[bytes]) -> list[tuple]:
    return [("files", (f"{number}.png", photo)) for number, photo in enumerate(photos)]


def add(name: str = "Lid", photos: list[bytes] = GOOD) -> dict:
    reply = client.post("/api/products", data={"name": name}, files=files(photos))
    assert reply.status_code == 200, reply.text
    return reply.json()


def inspect(product: int, photo: bytes, at: str = "") -> dict:
    reply = client.post(f"/api/products/{product}/inspect", files={"file": ("part.png", photo)}, data={"taken_at": at})
    assert reply.status_code == 200, reply.text
    return reply.json()


def add_check(product: int, label: str, photos: list[bytes]) -> dict:
    return client.post(f"/api/products/{product}/check", data={"label": label}, files=files(photos)).json()


def test_a_new_product_finds_a_clear_defect():
    product = add()
    assert product["version"] == 1 and product["waiting"] == 0 and product["photos"] == {"first": 5, "line": 0, "check": 0}
    assert inspect(product["id"], part(105))["verdict"] == "good"
    bad = inspect(product["id"], LARGE_DEFECT)
    assert bad["verdict"] == "defect" and bad["now"]["verdict"] == "defect"
    cells = np.array(bad["cells"])
    assert (cells[:2, :2] > 1).all() and (cells[2:] < 0.2).all()
    assert client.get(f"/files/{bad['file']}").status_code == 200


def test_a_correction_makes_the_next_version_better():
    product = add()["id"]
    add_check(product, "good", [part(grey) for grey in (70, 100, 130)])
    result = add_check(product, "defect", [part(90, spot=237), part(150, spot=237), LARGE_DEFECT])["versions"][0]["result"]
    assert result == {"good": 3, "defect": 3, "missed": 2, "false_alarms": 0, "ranking": result["ranking"]}
    missed = inspect(product, SMALL_DEFECT)
    assert missed["verdict"] == "good"
    judged = client.patch(f"/api/photos/{missed['id']}", json={"label": "defect", "area": [0, 0, 25, 25]}).json()
    assert judged["label"] == "defect" and judged["area"] == [0, 0, 25, 25]
    after = client.post(f"/api/products/{product}/learn").json()
    assert after["version"] == 2 and after["waiting"] == 0 and after["versions"][1]["defect_patches"] == 1
    assert after["versions"][1]["result"]["missed"] == 0 and after["versions"][1]["result"]["false_alarms"] == 0
    assert after["versions"][0]["result"]["missed"] == 2                # the old version is still measured
    assert inspect(product, part(60, spot=237))["verdict"] == "defect"


def test_a_false_alarm_is_learned_and_can_be_taken_back():
    product = add()["id"]
    alarm = inspect(product, part(245))
    assert alarm["verdict"] == "defect"
    client.patch(f"/api/photos/{alarm['id']}", json={"label": "good"})
    assert client.post(f"/api/products/{product}/learn").json()["version"] == 2
    assert inspect(product, part(245))["verdict"] == "good"
    client.patch(f"/api/photos/{alarm['id']}", json={"label": ""})
    assert client.get(f"/api/products/{product}").json()["waiting"] == 1
    client.post(f"/api/products/{product}/learn")
    assert inspect(product, part(245))["verdict"] == "defect"           # nothing of the wrong correction is left


def test_go_back_to_an_older_version():
    product = add()["id"]
    alarm = inspect(product, part(245))["id"]
    client.patch(f"/api/photos/{alarm}", json={"label": "good"})
    client.post(f"/api/products/{product}/learn")
    reply = client.post(f"/api/products/{product}/versions/1/use").json()
    assert reply["version"] == 1 and reply["waiting"] == 1
    assert inspect(product, part(245))["verdict"] == "defect"
    assert client.post(f"/api/products/{product}/versions/9/use").status_code == 404


def test_nothing_to_learn():
    product = add()["id"]
    assert client.post(f"/api/products/{product}/learn").status_code == 409


def test_the_history_and_the_alarm():
    product = add()["id"]
    client.put("/api/settings", json={"alarm_parts": 4, "alarm_defects": 2})
    for minute, photo in enumerate([GOOD[0], LARGE_DEFECT, GOOD[1], LARGE_DEFECT, LARGE_DEFECT]):
        inspect(product, photo, f"2026-12-01T10:{minute:02}")
    inspect(product, GOOD[2], "2026-12-01T12:00")
    reply = client.get(f"/api/products/{product}/history").json()
    assert [(row["label"], row["good"], row["defects"]) for row in reply["rows"]] == [("2026-12-01 10:00", 2, 3), ("2026-12-01 12:00", 1, 0)]
    assert reply["total"]["share"] == 50 and reply["total"]["judged"] == 0
    assert client.get(f"/api/products/{product}/history?group=day&start=2026-12-01T11:00").json()["rows"][0]["parts"] == 1
    alarms = client.get(f"/api/products/{product}").json()["alarms"]
    assert alarms == [{"at": "2026-12-01 10:03:00", "text": "2 of the last 4 parts have a defect"}]      # one alarm, not one per part
    csv = client.get(f"/api/products/{product}/photos.csv").text
    assert csv.count("\n") == 7 and "part.png" in csv


def test_lists_can_be_filtered():
    product = add()["id"]
    inspect(product, GOOD[0])
    inspect(product, LARGE_DEFECT)
    assert len(client.get(f"/api/products/{product}/photos").json()) == 2
    assert [photo["verdict"] for photo in client.get(f"/api/products/{product}/photos?verdict=defect").json()] == ["defect"]


def test_the_sample(tmp_path, monkeypatch):
    (tmp_path / "samples").mkdir()
    names = {f"{number}.png": photo for number, photo in enumerate([*GOOD, part(70), LARGE_DEFECT, SMALL_DEFECT])}
    for name, photo in names.items():
        (tmp_path / "samples" / name).write_bytes(photo)
    sample = {"title": "Try it", "product": "Sample", "first": [f"{number}.png" for number in range(5)], "check": {"good": ["5.png"], "defect": ["6.png"]}, "line": ["7.png"]}
    (tmp_path / "samples/lid.json").write_text(json.dumps(sample), encoding="utf-8")
    monkeypatch.setattr(main, "HERE", tmp_path)
    assert client.get("/api/start").json()["samples"] == [{"name": "lid", "title": "Try it"}]
    product = client.post("/api/samples/lid").json()
    assert product["photos"] == {"first": 5, "line": 1, "check": 2} and product["versions"][0]["result"]["missed"] == 0
    assert client.post("/api/samples/lid").status_code == 409
    assert client.post("/api/samples/other").status_code == 404


@pytest.mark.parametrize("name, photos, status", [("Lid", GOOD[:4], 400), ("  ", GOOD, 400), ("Lid", [*GOOD[:4], b"text"], 400), ("Lid", [*GOOD[:4], b""], 400), ("Lid", [*GOOD, b"\0" * (15 * 1024 * 1024 + 1)], 413)])
def test_bad_new_products(name, photos, status):
    reply = client.post("/api/products", data={"name": name}, files=files(photos))
    assert reply.status_code == status and reply.json()["detail"]
    assert client.get("/api/start").json()["products"] == []


def test_a_broken_start_leaves_nothing_behind(monkeypatch):
    monkeypatch.setattr(main.station, "learn", lambda product: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        main.station.add_product("Lid", [("a.png", Image.open(io.BytesIO(photo)).convert("RGB")) for photo in GOOD])
    assert main.station.products() == [] and not list((main.station.folder / "patches").iterdir())


@pytest.mark.parametrize("change, status", [({"label": "maybe"}, 400), ({"label": "defect", "area": [50, 0, 10, 10]}, 400), ({"label": "defect", "area": "all"}, 400), ({"label": "good", "area": [0, 0, 10, 10]}, 400)])
def test_bad_corrections(change, status):
    number = inspect(add()["id"], GOOD[0])["id"]
    assert client.patch(f"/api/photos/{number}", json=change).status_code == status


def test_check_photos_cannot_be_learned():
    product = add()["id"]
    add_check(product, "good", [GOOD[0]])
    number = client.get(f"/api/products/{product}/photos?used_for=check").json()[0]["id"]
    assert client.patch(f"/api/photos/{number}", json={"label": "defect"}).status_code == 409


def test_unknown_numbers():
    for method, url in [("get", "/api/products/99"), ("post", "/api/products/99/learn"), ("delete", "/api/products/99"), ("get", "/api/photos/99"), ("get", "/api/products/99/history")]:
        assert getattr(client, method)(url).status_code == 404


def test_delete_a_product_with_all_its_files():
    product = add()["id"]
    inspect(product, GOOD[0])
    client.delete(f"/api/products/{product}")
    for name in ("files", "patches", "versions"):
        assert not list((main.station.folder / name).iterdir())


def test_page():
    assert "Factory inspection" in client.get("/").text


def test_old_photos_are_deleted_but_not_the_judged_ones():
    product = add()["id"]
    kept, old = inspect(product, GOOD[0])["id"], inspect(product, GOOD[1])["id"]
    client.patch(f"/api/photos/{kept}", json={"label": "good"})
    main.station.db.run("UPDATE photos SET added_at = '2020-01-01 00:00:00'")
    inspect(product, GOOD[2])
    assert client.get(f"/api/photos/{old}").status_code == 410 and client.get(f"/api/photos/{kept}").status_code == 200
    assert client.get(f"/api/products/{product}/history").json()["total"]["parts"] == 3      # the numbers stay
