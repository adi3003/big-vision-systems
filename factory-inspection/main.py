"""Factory inspection: finds defects after seeing some good parts, and gets better from the corrections of a person."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))           # finds the folder "shared"

from fastapi import Body, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from history import report
from shared.database import where
from shared.problem import Problem
from shared.reports import csv_reply, read_time
from shared.uploads import open_photo, read_photo
from shared.web import add_page, data_folder, make_app, serve
from station import Station

MOST_FILES = 100
station = Station(data_folder(HERE))
app = make_app("Factory inspection")


async def read_photos(files: list[UploadFile]) -> list[tuple]:
    if len(files) > MOST_FILES:
        raise Problem(f"Add at most {MOST_FILES} photos at once.", 413)
    return [(file.filename or "photo", await read_photo(file)) for file in files]


def describe(product: int) -> dict:
    """A product with its versions and what is waiting to be learned."""
    counts = {row["used_for"]: row["count"] for row in station.db.rows("SELECT used_for, COUNT(*) AS count FROM photos WHERE product = ? GROUP BY used_for", (product,))}
    versions = [{key: value for key, value in version.items() if key != "learned"} | {"photos": len(version["learned"])} for version in station.versions(product)]
    alarms = station.db.rows("SELECT at, text FROM alarms WHERE product = ? ORDER BY id DESC LIMIT 20", (product,))
    return {**station.product(product), "versions": versions, "waiting": station.waiting(product), "alarms": alarms, "photos": {name: counts.get(name, 0) for name in ("first", "line", "check")}}


@app.get("/api/start")
def start():
    samples = [{"name": path.stem, "title": json.loads(path.read_text(encoding="utf-8"))["title"]} for path in sorted((HERE / "samples").glob("*.json"))]
    return {"products": station.products(), "samples": samples}


# ---------- Products and versions ----------

@app.post("/api/products")
async def add_product(name: str = Form(...), files: list[UploadFile] = File(...)):
    photos = await read_photos(files)
    return describe(await run_in_threadpool(station.add_product, name, photos))


@app.post("/api/samples/{name}")
def use_sample(name: str):
    """Load a sample: the first good photos, check photos, and photos from the line that a person can correct."""
    path = next((path for path in (HERE / "samples").glob("*.json") if path.stem == name), None)
    if not path:
        raise Problem("There is no such sample.", 404)
    sample = json.loads(path.read_text(encoding="utf-8"))

    def load(names: list[str]) -> list[tuple]:
        return [(file, open_photo((HERE / "samples" / file).read_bytes())) for file in names]

    product = station.add_product(sample["product"], load(sample["first"]))
    for label, names in sample["check"].items():
        station.add_check(product, label, load(names))
    for file, photo in load(sample["line"]):
        station.inspect(product, file, photo)
    return describe(product)


@app.get("/api/products/{product}")
def show_product(product: int):
    return describe(product)


@app.delete("/api/products/{product}")
def delete_product(product: int):
    station.product(product)
    station.delete_product(product)
    return {"deleted": product}


@app.post("/api/products/{product}/learn")
def learn(product: int):
    station.product(product)
    station.learn(product)
    return describe(product)


@app.post("/api/products/{product}/versions/{number}/use")
def use_version(product: int, number: int):
    station.use_version(product, number)
    return describe(product)


@app.post("/api/products/{product}/check")
async def add_check(product: int, label: str = Form(...), files: list[UploadFile] = File(...)):
    photos = await read_photos(files)
    await run_in_threadpool(station.add_check, product, label, photos)
    return describe(product)


# ---------- Photos ----------

@app.post("/api/products/{product}/inspect")
async def inspect(product: int, file: UploadFile = File(...), taken_at: str = Form("")):
    """One part from the line. A camera program can call this too."""
    at, photo = read_time(taken_at), await read_photo(file)
    return station.look(await run_in_threadpool(station.inspect, product, file.filename or "photo", photo, at))


@app.get("/api/products/{product}/photos")
def list_photos(product: int, used_for: str = "line", verdict: str = "", label: str = "", limit: int = 60):
    text, values = where(product=station.product(product)["id"], used_for=used_for, verdict=verdict, label=label)
    return station.db.rows(f"SELECT * FROM photos {text} ORDER BY at DESC, id DESC LIMIT ?", [*values, min(max(limit, 1), 1000)])


@app.get("/api/photos/{number}")
def show_photo(number: int):
    return station.look(number)


@app.patch("/api/photos/{number}")
def judge(number: int, change: dict = Body()):
    """A person corrects or confirms what the system said. {"label": "defect", "area": [10, 20, 30, 40]}"""
    station.judge(number, change.get("label", ""), change.get("area"))
    return station.look(number)


@app.delete("/api/photos/{number}")
def delete_photo(number: int):
    station.delete_photo(number)
    return {"deleted": number}


# ---------- History and settings ----------

def find(product: int, start: str, end: str) -> list[dict]:
    text, values = where(product=station.product(product)["id"], used_for="line", at_from=read_time(start), at_to=read_time(end))
    return station.db.rows(f"SELECT * FROM photos {text} ORDER BY at, id", values)


@app.get("/api/products/{product}/history")
def history(product: int, start: str = "", end: str = "", group: str = "hour"):
    if group not in ("hour", "day"):
        raise Problem("Group by hour or by day.")
    return report(find(product, start, end), group)


@app.get("/api/products/{product}/photos.csv")
def download(product: int, start: str = "", end: str = ""):
    return csv_reply("parts.csv", find(product, start, end), ["id", "at", "name", "verdict", "score", "score_limit", "version", "label"])


@app.get("/api/settings")
def show_settings():
    return station.settings.describe()


@app.put("/api/settings")
def change_settings(changes: dict = Body()):
    station.settings.save(changes)
    return station.settings.describe()


add_page(app, HERE)
app.mount("/files", StaticFiles(directory=station.folder / "files"), name="files")

if __name__ == "__main__":
    serve(app, 9104, __doc__)
